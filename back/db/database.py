"""Connection to the atenadados database (the corujao's PostgreSQL).

Configured the same way as the corujao (corujao/src/config/db.ts), with the
application user, never the admin:

    DB_HOST          database host (in Docker: "atenadados", on the cpe-proxy network)
    DB_PORT          port (default 5432)
    DB_NAME          database name
    DB_APP_USER      application user (atenadados_app)
    DB_APP_PASSWORD  its password

CPE_DATABASE_URL, when set, overrides all of them with a full SQLAlchemy URL.
The tests use it for an in-memory SQLite, where the `atenadados` schema does
not exist and is translated away.
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator, Optional

from sqlalchemy import URL, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from db.models import SCHEMA, Base

DATABASE_URL_ENV = "CPE_DATABASE_URL"
REQUIRED_VARIABLES = ("DB_HOST", "DB_NAME", "DB_APP_USER", "DB_APP_PASSWORD")

_engine: Optional[Engine] = None
_SessionFactory: Optional[sessionmaker] = None


class DatabaseConfigError(RuntimeError):
    """The database variables are missing."""


def database_url() -> URL | str:
    """The connection URL: CPE_DATABASE_URL, or one built from the DB_* variables."""
    configured = os.environ.get(DATABASE_URL_ENV)
    if configured:
        return configured

    missing = [name for name in REQUIRED_VARIABLES if not os.environ.get(name)]
    if missing:
        raise DatabaseConfigError(
            "Variáveis de ambiente do banco ausentes: " + ", ".join(missing)
        )
    # URL.create escapes the password, whatever characters it has
    return URL.create(
        "postgresql+psycopg",
        username=os.environ["DB_APP_USER"],
        password=os.environ["DB_APP_PASSWORD"],
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT") or 5432),
        database=os.environ["DB_NAME"],
    )


def _is_sqlite(url: URL | str) -> bool:
    return str(url).startswith("sqlite")


def get_engine(url: URL | str | None = None, echo: bool = False) -> Engine:
    """Return the process-wide engine, creating it on first use.

    Passing an explicit url (e.g. an in-memory SQLite URL in tests) builds a
    fresh engine without touching the cached default one.
    """
    global _engine, _SessionFactory

    if url is not None:
        return _build_engine(url, echo=echo)

    if _engine is None:
        _engine = _build_engine(database_url(), echo=echo)
        _SessionFactory = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def _build_engine(url: URL | str, echo: bool = False) -> Engine:
    if not _is_sqlite(url):
        # pool_pre_ping: the database restarts on its own schedule (it is the
        # corujao's), so check a pooled connection before handing it out
        return create_engine(url, echo=echo, pool_pre_ping=True)

    engine_kwargs = {}
    if ":memory:" in str(url) or str(url) == "sqlite://":
        # A private in-memory DB lives only as long as its connection; share
        # one connection across sessions so the schema stays visible to all
        engine_kwargs["poolclass"] = StaticPool
    engine = create_engine(
        url,
        echo=echo,
        connect_args={"check_same_thread": False},
        **engine_kwargs,
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fk(dbapi_connection, _record):  # pragma: no cover - trivial
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    # SQLite has no schemas: atenadados.<table> becomes plain <table>
    return engine.execution_options(schema_translate_map={SCHEMA: None})


def get_session_factory() -> sessionmaker:
    """Return the session factory bound to the default engine."""
    global _SessionFactory
    if _SessionFactory is None:
        get_engine()
    return _SessionFactory


def get_session() -> Session:
    """Create a new Session bound to the default engine."""
    return get_session_factory()()


@contextmanager
def session_scope(session: Optional[Session] = None) -> Iterator[Session]:
    """Transactional scope: commit on success, roll back on error.

    Accepts an existing session (used unchanged, caller owns its lifecycle) or
    opens and closes its own when none is given.
    """
    if session is not None:
        yield session
        return

    new_session = get_session()
    try:
        yield new_session
        new_session.commit()
    except Exception:
        new_session.rollback()
        raise
    finally:
        new_session.close()


def init_db(engine: Optional[Engine] = None) -> None:
    """Create the mapped tables. Only for tests and throwaway databases.

    In production the tables are the corujao's (docker/postgres/002-schema.sql)
    and the app user is not allowed to create them.
    """
    Base.metadata.create_all(engine or get_engine())


def reset_engine() -> None:
    """Drop the cached engine/session factory. Mainly for tests."""
    global _engine, _SessionFactory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionFactory = None
