"""Unit tests for db/queries.py — as-of query correctness.

Requires a real PostgreSQL test database. Set TEST_POSTGRES_* environment variables
before running. Tests are skipped automatically if the variables are not configured.
"""

import os
from datetime import date
from decimal import Decimal

import pytest

# Skip the entire module if test DB is not configured
pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_POSTGRES_DB"),
    reason="TEST_POSTGRES_* environment variables not set",
)


@pytest.fixture(scope="module")
def test_conn():
    """Open a connection to the test PostgreSQL database for the duration of the module."""
    import psycopg2

    conn = psycopg2.connect(
        host=os.environ.get("TEST_POSTGRES_HOST", "localhost"),
        port=os.environ.get("TEST_POSTGRES_PORT", "5432"),
        dbname=os.environ["TEST_POSTGRES_DB"],
        user=os.environ.get("TEST_POSTGRES_USER", ""),
        password=os.environ.get("TEST_POSTGRES_PASSWORD", ""),
    )
    conn.autocommit = False
    yield conn
    conn.rollback()
    conn.close()


# Tickers reserved for test data (unlikely to exist in real data)
_TEST_TICKERS = ("__TEST_TICKER_A__", "__TEST_TICKER_B__")


@pytest.fixture(autouse=True)
def clean_test_data(test_conn):
    """Remove test filings before and after each test."""
    _delete_test_rows(test_conn)
    test_conn.commit()
    yield
    _delete_test_rows(test_conn)
    test_conn.commit()


def _delete_test_rows(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM filings WHERE ticker = ANY(%s)",
            (list(_TEST_TICKERS),),
        )


def _insert_filing(
    conn,
    ticker: str,
    filing_date: date,
    ncav_per_share: Decimal = Decimal("5.00"),
    period_end_date: date | None = None,
) -> int:
    """Helper: insert a minimal test filing row, return its id."""
    if period_end_date is None:
        period_end_date = filing_date

    sql = """
        INSERT INTO filings (
            ticker, company_name, cik, filing_date, period_end_date, form_type,
            current_assets, total_liabilities, shares_outstanding,
            ncav, ncav_per_share, sic_code, exchange, source_url
        ) VALUES (
            %(ticker)s, 'Test Co', '0000000001', %(filing_date)s, %(period_end_date)s,
            '10-Q', 10000000, 5000000, 1000000,
            5000000, %(ncav_per_share)s, '7370', 'NASDAQ', 'https://example.com'
        )
        RETURNING id;
    """
    with conn.cursor() as cur:
        cur.execute(sql, {
            "ticker": ticker,
            "filing_date": filing_date,
            "period_end_date": period_end_date,
            "ncav_per_share": ncav_per_share,
        })
        return cur.fetchone()[0]


class TestAsOfQuery:
    def test_selects_most_recent_filing_before_screen_date(self, test_conn) -> None:
        """Two filings exist; as-of query returns the most recent one before screen_date."""
        from db.queries import get_as_of_filings

        ticker = _TEST_TICKERS[0]
        _insert_filing(test_conn, ticker, date(2022, 1, 15), Decimal("3.00"))
        _insert_filing(test_conn, ticker, date(2022, 6, 30), Decimal("5.00"))
        test_conn.commit()

        # Screen on 2022-08-01: should return the 2022-06-30 filing (most recent)
        results = get_as_of_filings(test_conn, date(2022, 8, 1))
        matches = [r for r in results if r["ticker"] == ticker]
        assert len(matches) == 1
        assert matches[0]["filing_date"] == date(2022, 6, 30)
        assert float(matches[0]["ncav_per_share"]) == pytest.approx(5.0)

    def test_earlier_filing_selected_when_screen_date_before_later_filing(
        self, test_conn
    ) -> None:
        """Screen date between two filings returns the earlier one."""
        from db.queries import get_as_of_filings

        ticker = _TEST_TICKERS[0]
        _insert_filing(test_conn, ticker, date(2022, 1, 15), Decimal("3.00"))
        _insert_filing(test_conn, ticker, date(2022, 6, 30), Decimal("5.00"))
        test_conn.commit()

        # Screen on 2022-03-01: should return the 2022-01-15 filing only
        results = get_as_of_filings(test_conn, date(2022, 3, 1))
        matches = [r for r in results if r["ticker"] == ticker]
        assert len(matches) == 1
        assert matches[0]["filing_date"] == date(2022, 1, 15)

    def test_filing_on_exact_screen_date_is_included(self, test_conn) -> None:
        """A filing with filing_date == screen_date must be included (<=, not <)."""
        from db.queries import get_as_of_filings

        ticker = _TEST_TICKERS[0]
        exact_date = date(2022, 9, 15)
        _insert_filing(test_conn, ticker, exact_date, Decimal("4.00"))
        test_conn.commit()

        results = get_as_of_filings(test_conn, exact_date)
        matches = [r for r in results if r["ticker"] == ticker]
        assert len(matches) == 1
        assert matches[0]["filing_date"] == exact_date

    def test_filing_one_day_after_screen_date_is_excluded(self, test_conn) -> None:
        """A filing with filing_date one day after screen_date must NOT appear."""
        from db.queries import get_as_of_filings

        ticker = _TEST_TICKERS[0]
        _insert_filing(test_conn, ticker, date(2022, 9, 16))
        test_conn.commit()

        results = get_as_of_filings(test_conn, date(2022, 9, 15))
        matches = [r for r in results if r["ticker"] == ticker]
        assert len(matches) == 0

    def test_distinct_on_returns_one_row_per_ticker(self, test_conn) -> None:
        """DISTINCT ON (ticker) — multiple filings for same ticker yield exactly one result row."""
        from db.queries import get_as_of_filings

        ticker = _TEST_TICKERS[0]
        _insert_filing(test_conn, ticker, date(2021, 3, 1))
        _insert_filing(test_conn, ticker, date(2021, 6, 1))
        _insert_filing(test_conn, ticker, date(2021, 9, 1))
        test_conn.commit()

        results = get_as_of_filings(test_conn, date(2022, 1, 1))
        matches = [r for r in results if r["ticker"] == ticker]
        assert len(matches) == 1
        assert matches[0]["filing_date"] == date(2021, 9, 1)

    def test_multiple_tickers_each_get_own_row(self, test_conn) -> None:
        """Two different tickers each appear once with their own most recent filing."""
        from db.queries import get_as_of_filings

        ticker_a, ticker_b = _TEST_TICKERS
        _insert_filing(test_conn, ticker_a, date(2022, 3, 1), Decimal("2.00"))
        _insert_filing(test_conn, ticker_b, date(2022, 5, 1), Decimal("7.00"))
        test_conn.commit()

        results = get_as_of_filings(test_conn, date(2022, 12, 31))
        a_rows = [r for r in results if r["ticker"] == ticker_a]
        b_rows = [r for r in results if r["ticker"] == ticker_b]
        assert len(a_rows) == 1
        assert len(b_rows) == 1
        assert float(a_rows[0]["ncav_per_share"]) == pytest.approx(2.0)
        assert float(b_rows[0]["ncav_per_share"]) == pytest.approx(7.0)

    def test_null_ncav_per_share_excluded(self, test_conn) -> None:
        """Filings with ncav_per_share IS NULL are excluded from the as-of results."""
        ticker = _TEST_TICKERS[0]
        sql = """
            INSERT INTO filings (
                ticker, company_name, cik, filing_date, period_end_date, form_type,
                current_assets, total_liabilities, shares_outstanding,
                ncav, ncav_per_share, exchange, source_url
            ) VALUES (
                %s, 'Test Co', '0000000001', %s, %s, '10-Q',
                10000000, 5000000, 1000000, 5000000, NULL, 'NASDAQ', 'https://example.com'
            );
        """
        with test_conn.cursor() as cur:
            cur.execute(sql, (ticker, date(2022, 6, 1), date(2022, 6, 1)))
        test_conn.commit()

        from db.queries import get_as_of_filings

        results = get_as_of_filings(test_conn, date(2022, 12, 31))
        matches = [r for r in results if r["ticker"] == ticker]
        assert len(matches) == 0
