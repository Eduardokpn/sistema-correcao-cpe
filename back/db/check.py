"""Check the database before the API starts: `python -m db.check`.

What the API container runs first (see docker-entrypoint.sh). The tables are
the corujao's, so nothing is created or migrated here: it only waits for the
database to accept connections and confirms the tables this system uses exist,
so a wrong DB_* variable or a missing schema stops the container with a clear
message instead of failing on the first request.
"""
from __future__ import annotations

import sys
import time

from sqlalchemy import inspect
from sqlalchemy.exc import OperationalError

from db.database import DatabaseConfigError, get_engine
from db.models import SCHEMA, Base

ATTEMPTS = 15
WAIT_SECONDS = 2


def missing_tables(engine) -> list[str]:
    schema = None if engine.dialect.name == "sqlite" else SCHEMA
    existing = set(inspect(engine).get_table_names(schema=schema))
    return sorted(table.name for table in Base.metadata.sorted_tables if table.name not in existing)


def check() -> None:
    engine = get_engine()
    for attempt in range(1, ATTEMPTS + 1):
        try:
            missing = missing_tables(engine)
            break
        except OperationalError as error:
            if attempt == ATTEMPTS:
                raise
            # The database may still be starting (it is another compose project)
            print(f"[db.check] Banco indisponível ({attempt}/{ATTEMPTS}): {error.orig}")
            time.sleep(WAIT_SECONDS)

    if missing:
        raise SystemExit(
            f"[db.check] Tabelas ausentes no schema {SCHEMA}: {', '.join(missing)}. "
            "Elas são criadas pelo corujao (docker/postgres/002-schema.sql)."
        )
    print(f"[db.check] Banco ok: as tabelas do schema {SCHEMA} existem.")


if __name__ == "__main__":
    try:
        check()
    except DatabaseConfigError as error:
        sys.exit(f"[db.check] {error}")
