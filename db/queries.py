"""All SQL queries as named functions. No SQL lives outside this module."""

import logging
from datetime import date, datetime
from decimal import Decimal

import psycopg2.extensions
import psycopg2.extras

logger = logging.getLogger(__name__)


def insert_filing(
    conn: psycopg2.extensions.connection,
    ticker: str,
    company_name: str,
    cik: str,
    filing_date: date,
    period_end_date: date,
    form_type: str,
    current_assets: Decimal,
    total_liabilities: Decimal,
    shares_outstanding: Decimal,
    ncav: Decimal,
    ncav_per_share: Decimal,
    sic_code: str | None,
    exchange: str | None,
    source_url: str | None,
) -> int:
    """Insert a filing row and return its new id.

    Args:
        conn: Open psycopg2 connection.
        All other args map directly to filings table columns.

    Returns:
        The id of the newly inserted row.
    """
    sql = """
        INSERT INTO filings (
            ticker, company_name, cik, filing_date, period_end_date, form_type,
            current_assets, total_liabilities, shares_outstanding,
            ncav, ncav_per_share, sic_code, exchange, source_url
        ) VALUES (
            %(ticker)s, %(company_name)s, %(cik)s, %(filing_date)s, %(period_end_date)s,
            %(form_type)s, %(current_assets)s, %(total_liabilities)s,
            %(shares_outstanding)s, %(ncav)s, %(ncav_per_share)s,
            %(sic_code)s, %(exchange)s, %(source_url)s
        )
        RETURNING id;
    """
    with conn.cursor() as cur:
        cur.execute(sql, {
            "ticker": ticker,
            "company_name": company_name,
            "cik": cik,
            "filing_date": filing_date,
            "period_end_date": period_end_date,
            "form_type": form_type,
            "current_assets": current_assets,
            "total_liabilities": total_liabilities,
            "shares_outstanding": shares_outstanding,
            "ncav": ncav,
            "ncav_per_share": ncav_per_share,
            "sic_code": sic_code,
            "exchange": exchange,
            "source_url": source_url,
        })
        row = cur.fetchone()
    return row[0]


def update_filing_market_cap(
    conn: psycopg2.extensions.connection,
    filing_id: int,
    market_cap: Decimal,
) -> None:
    """Set market_cap on an existing filing row.

    Args:
        conn: Open psycopg2 connection.
        filing_id: Primary key of the filing to update.
        market_cap: Computed market cap (price * shares_outstanding).
    """
    sql = """
        UPDATE filings
        SET market_cap = %(market_cap)s
        WHERE id = %(filing_id)s;
    """
    with conn.cursor() as cur:
        cur.execute(sql, {"market_cap": market_cap, "filing_id": filing_id})


def filing_exists(
    conn: psycopg2.extensions.connection,
    cik: str,
    accn: str,
) -> bool:
    """Return True if a filing for this CIK and accession number already exists.

    Uses source_url containing the accession number as the dedup key.

    Args:
        conn: Open psycopg2 connection.
        cik: Company CIK string.
        accn: Accession number string (e.g. '0001234567-23-000001').
    """
    # Accession numbers in SEC URLs have dashes stripped: 0001234567-23-000001 → 0001234567230000001
    accn_nodash = accn.replace("-", "")
    sql = """
        SELECT EXISTS(
            SELECT 1 FROM filings
            WHERE cik = %(cik)s
              AND source_url LIKE %(pattern)s
        );
    """
    with conn.cursor() as cur:
        cur.execute(sql, {"cik": cik, "pattern": f"%{accn_nodash}%"})
        row = cur.fetchone()
    return bool(row[0])


def get_as_of_filings(
    conn: psycopg2.extensions.connection,
    screen_date: date,
) -> list[dict]:
    """Return the most recent filing per ticker with filing_date <= screen_date.

    Uses DISTINCT ON (ticker) ordered by filing_date DESC to get the latest
    available filing for each company as of the screen date. Only filings with
    a non-null ncav_per_share are included.

    Args:
        conn: Open psycopg2 connection.
        screen_date: The as-of date for the screen.

    Returns:
        List of dicts with filing data.
    """
    sql = """
        SELECT DISTINCT ON (ticker)
            ticker,
            company_name,
            cik,
            filing_date,
            period_end_date,
            form_type,
            ncav_per_share,
            shares_outstanding,
            market_cap,
            source_url,
            sic_code,
            exchange
        FROM filings
        WHERE filing_date <= %(screen_date)s
          AND ncav_per_share IS NOT NULL
        ORDER BY ticker, filing_date DESC;
    """
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, {"screen_date": screen_date})
        rows = cur.fetchall()
    return [dict(row) for row in rows]


def get_last_completed_run(
    conn: psycopg2.extensions.connection,
) -> datetime | None:
    """Return the completed_at timestamp of the most recently completed ingest run.

    Args:
        conn: Open psycopg2 connection.

    Returns:
        datetime of the last successful run, or None if no completed run exists.
    """
    sql = """
        SELECT MAX(completed_at)
        FROM ingest_runs
        WHERE completed_at IS NOT NULL;
    """
    with conn.cursor() as cur:
        cur.execute(sql)
        row = cur.fetchone()
    return row[0] if row else None


def insert_ingest_run(
    conn: psycopg2.extensions.connection,
    run_type: str,
    started_at: datetime,
) -> int:
    """Insert a new ingest_runs row and return its id.

    Args:
        conn: Open psycopg2 connection.
        run_type: 'historical' or 'incremental'.
        started_at: When the run started.

    Returns:
        The id of the newly inserted row.
    """
    sql = """
        INSERT INTO ingest_runs (run_type, started_at)
        VALUES (%(run_type)s, %(started_at)s)
        RETURNING id;
    """
    with conn.cursor() as cur:
        cur.execute(sql, {"run_type": run_type, "started_at": started_at})
        row = cur.fetchone()
    return row[0]


def complete_ingest_run(
    conn: psycopg2.extensions.connection,
    run_id: int,
    completed_at: datetime,
    filings_added: int,
    notes: str,
) -> None:
    """Mark an ingest_runs row as completed.

    Args:
        conn: Open psycopg2 connection.
        run_id: Primary key of the run to complete.
        completed_at: Completion timestamp.
        filings_added: Number of filing rows inserted during this run.
        notes: Any additional notes (errors summary, etc.).
    """
    sql = """
        UPDATE ingest_runs
        SET completed_at = %(completed_at)s,
            filings_added = %(filings_added)s,
            notes = %(notes)s
        WHERE id = %(run_id)s;
    """
    with conn.cursor() as cur:
        cur.execute(sql, {
            "completed_at": completed_at,
            "filings_added": filings_added,
            "notes": notes,
            "run_id": run_id,
        })
