import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from .config import settings
from .db import init_db

# Import routers after app initialization to avoid circular imports
from .routers.auth import router as auth_router
from .routers.clients import router as clients_router
from .routers.dashboard import router as dashboard_router
from .routers.invoices import router as invoices_router
from .routers.profile import router as profile_router
from .routers.reminders import router as reminders_router
from .services.demo_service import ensure_demo_user
from .services.scheduler import start_scheduler, stop_scheduler

# Configure logging
logging.basicConfig(level=logging.INFO)

# Parse CORS origins from comma-separated string
origins = (
    [origin.strip() for origin in settings.cors_origins.split(",")] if settings.cors_origins else []
)

# Security CORS filtering
if not settings.debug:
    origins = [o for o in origins if o not in ("null", "*")]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Production secret key validation
    if not settings.debug and (
        settings.secret_key == "dev-secret-change-in-production"  # noqa: S105 - rejects the dev placeholder
        or len(settings.secret_key) < 32
    ):
        raise RuntimeError("SECRET_KEY must be set to a strong value in production")

    # Create logos directory
    logos_dir = Path(settings.logos_dir)
    logos_dir.mkdir(parents=True, exist_ok=True)

    init_db()
    if settings.demo_enabled:
        try:
            ensure_demo_user()
        except Exception:
            # Non-essential: POST /api/auth/demo retries on first use
            logging.exception("Demo seeding failed")
    if settings.scheduler_enabled:
        start_scheduler()
    yield
    if settings.scheduler_enabled:
        stop_scheduler()


app = FastAPI(
    lifespan=lifespan,
    title="Invoice App API",
    version="1.0.0",
    description="API for managing invoices, clients, and reminders",
    docs_url="/docs" if settings.debug else None,
    redoc_url="/redoc" if settings.debug else None,
    openapi_url="/openapi.json" if settings.debug else None,
)

# Configure CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Security headers and rate limiting middleware
rate_limit_data: dict[tuple[str, str], list[float]] = {}


def get_client_ip(request: Request) -> str:
    """Client IP for rate limiting that a caller cannot spoof.

    Uvicorn's proxy-header handling is disabled (see Dockerfile), so request.client is the
    direct peer. Behind N trusted proxies each proxy appends the address it saw, so the real
    client is the Nth entry from the right; anything further left was supplied by the client
    and is ignored.
    """
    peer = request.client.host if request.client else "unknown"
    hops = settings.trusted_proxy_hops
    if hops <= 0:
        return peer
    parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    return parts[-hops] if len(parts) >= hops else peer  # shorter than expected: do not trust it


def rate_limit_bucket(request: Request) -> str | None:
    """Which limited action a request is, or None. Each action has its own budget per client IP, so
    e.g. wrong-password guesses on login never eat into someone's demo resets."""
    path = request.url.path
    if path in ("/api/auth/login", "/api/auth/register"):
        return "auth"
    if path == "/api/auth/demo/reset":
        return "demo-reset"
    if path == "/api/profile" and request.method == "DELETE":
        # takes a password: without a limit a stolen token could be used to guess it
        return "delete-account"
    return None


class SecurityAndRateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Rate limiting for auth-sensitive endpoints (disabled in debug mode)
        bucket = rate_limit_bucket(request)
        if not settings.debug and bucket:
            client_ip = (bucket, get_client_ip(request))
            now = time.time()

            # Drop expired keys so the dict cannot grow without bound
            for key in [
                key
                for key, stamps in rate_limit_data.items()
                if not stamps or now - stamps[-1] >= settings.auth_rate_window
            ]:
                del rate_limit_data[key]

            # Clean old timestamps (outside the window) for this key
            rate_limit_data[client_ip] = [
                ts
                for ts in rate_limit_data.get(client_ip, [])
                if now - ts < settings.auth_rate_window
            ]

            if len(rate_limit_data[client_ip]) >= settings.auth_rate_limit:
                # Calculate retry-after: seconds until oldest request expires
                oldest_ts = min(rate_limit_data[client_ip])
                retry_after = int(oldest_ts + settings.auth_rate_window - now)
                retry_after = max(1, retry_after)

                return JSONResponse(
                    status_code=429,
                    content={"detail": "Too many requests"},
                    headers={"Retry-After": str(retry_after)},
                )

            rate_limit_data[client_ip].append(now)

        response = await call_next(request)

        # Add security headers
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob:; "
            "connect-src 'self'; frame-ancestors 'none'"
        )

        # Behind a TLS-terminating proxy the app itself sees plain http (proxy headers are
        # deliberately not
        # trusted), so outside debug always send HSTS; browsers ignore it on plain-http connections.
        if request.url.scheme == "https" or not settings.debug:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

        return response


app.add_middleware(SecurityAndRateLimitMiddleware)


# Global exception handler
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logging.exception("Unhandled exception occurred")
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


# Include routers with specified prefixes
app.include_router(auth_router, prefix="/api/auth", tags=["auth"])
app.include_router(clients_router, prefix="/api/clients", tags=["clients"])
app.include_router(invoices_router, prefix="/api/invoices", tags=["invoices"])
app.include_router(reminders_router, prefix="/api", tags=["reminders"])
app.include_router(dashboard_router, prefix="/api/dashboard", tags=["dashboard"])
app.include_router(profile_router, prefix="/api/profile", tags=["profile"])


# Health endpoint
@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "healthy", "service": "Invoice App API"}


# Serve frontend as static files
FRONTEND_DIR = Path(__file__).resolve().parent.parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)  # noqa: S104 - local dev server
