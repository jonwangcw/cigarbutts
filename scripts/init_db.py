"""Run once to create the database schema. Safe to re-run (idempotent)."""

import pathlib
import sys

from dotenv import load_dotenv

load_dotenv()

# Import after load_dotenv so env vars are available
from db.connection import get_connection  # noqa: E402


def main() -> None:
    schema_path = pathlib.Path(__file__).parent.parent / "db" / "schema.sql"
    sql = schema_path.read_text(encoding="utf-8")

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)

    print("Schema applied successfully.")


if __name__ == "__main__":
    sys.exit(main())
