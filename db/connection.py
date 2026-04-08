"""psycopg2 connection context manager for all database access."""

import contextlib
import os
from collections.abc import Generator

import psycopg2
import psycopg2.extensions


@contextlib.contextmanager
def get_connection() -> Generator[psycopg2.extensions.connection, None, None]:
    """Open a psycopg2 connection, commit on success, rollback on error.

    Reads credentials from environment variables. Callers must ensure
    load_dotenv() has been called at the script entry point before using this.
    """
    conn = psycopg2.connect(
        host=os.environ["POSTGRES_HOST"],
        port=os.environ["POSTGRES_PORT"],
        dbname=os.environ["POSTGRES_DB"],
        user=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
    )
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
