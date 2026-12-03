# 001: Client IP behind reverse proxies

## Context
The login rate limit is keyed by client IP. On Render the app sits behind a proxy that appends the
caller's address to `X-Forwarded-For`. The client can also send its own `X-Forwarded-For`.

## Decision
- Uvicorn runs with `--no-proxy-headers` and never rewrites the client address.
- The app picks the client IP itself: with `TRUSTED_PROXY_HOPS=N` it takes the Nth entry from the right.
  If the header is shorter than N, it falls back to the socket address.
- Render sets `TRUSTED_PROXY_HOPS=1` (verify after deploy). Locally it is 0 (use the socket address).

## Why
Each trusted proxy appends the address it saw, so entries on the left are client-supplied. Trusting the
leftmost entry (what `--forwarded-allow-ips='*'` does) lets an attacker dodge the rate limit.
