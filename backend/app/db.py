import contextlib
from collections.abc import Generator
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


def utcnow() -> datetime:
    """Naive UTC 'now' (replacement for the deprecated datetime.utcnow()).

    Naive on purpose: SQLite DateTime columns store naive values, so mixing in
    tz-aware datetimes would break comparisons.
    """
    return datetime.now(UTC).replace(tzinfo=None)


engine = create_engine(settings.database_url, connect_args={"check_same_thread": False})

# SQLite: enable foreign keys
if settings.database_url.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys(dbapi_conn: Any, connection_record: Any) -> None:
        dbapi_conn.execute("PRAGMA foreign_keys=ON")


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


# Dependency to get DB session
def get_db() -> Generator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Initialize DB (create tables)
# Import for its side effect: registers every model on Base.metadata before create_all.
from . import models  # noqa: E402, F401 - must follow Base; models imports Base from here


def init_db() -> None:
    Base.metadata.create_all(bind=engine)

    # Guarded ALTERs to add columns to databases created before they existed
    for statement in (
        "ALTER TABLE clients ADD COLUMN phone VARCHAR",
        "ALTER TABLE users ADD COLUMN business_name VARCHAR",
        "ALTER TABLE users ADD COLUMN logo_path VARCHAR",
        "ALTER TABLE reminders ADD COLUMN link VARCHAR",
        "ALTER TABLE users ADD COLUMN is_demo BOOLEAN NOT NULL DEFAULT 0",
    ):
        # An error here means the column already exists
        with contextlib.suppress(Exception), engine.begin() as conn:
            conn.execute(text(statement))
