"""Assembles the net-net screen result set for a given screen date."""

import logging
from datetime import date

from db.connection import get_connection
from db.queries import get_as_of_filings
from ingestion.prices import get_30day_avg_dollar_volume, get_price_on_date

logger = logging.getLogger(__name__)

_NCAV_RATIO_THRESHOLD = 1.5


def run_screen(screen_date: date) -> list[dict]:
    """Return net-net qualifying companies as of screen_date.

    For each company, fetches the most recent filing as of screen_date,
    retrieves the current price and 30-day average dollar volume from yfinance,
    computes the NCAV/price ratio, and returns companies where ratio >= 1.5.

    Args:
        screen_date: The as-of date for the screen.

    Returns:
        List of result dicts, each containing ticker, company_name, price,
        ncav_per_share, ncav_price_ratio, market_cap, exchange, filing_date,
        period_end_date, days_since_filing, source_url, avg_dollar_volume.
    """
    screen_date_str = screen_date.isoformat()

    with get_connection() as conn:
        filings = get_as_of_filings(conn, screen_date)

    logger.info("As-of query returned %d companies for screen_date=%s", len(filings), screen_date)

    results = []
    for filing in filings:
        ticker = filing["ticker"]

        price = get_price_on_date(ticker, screen_date_str)
        if price is None or price <= 0:
            logger.debug("Skipping ticker=%s: no price on %s", ticker, screen_date_str)
            continue

        ncav_per_share = float(filing["ncav_per_share"])
        ncav_price_ratio = ncav_per_share / price

        if ncav_price_ratio < _NCAV_RATIO_THRESHOLD:
            continue

        avg_dollar_volume = get_30day_avg_dollar_volume(ticker, screen_date_str)

        filing_date = filing["filing_date"]
        days_since_filing = (screen_date - filing_date).days

        results.append({
            "ticker": ticker,
            "company_name": filing["company_name"],
            "price": price,
            "ncav_per_share": ncav_per_share,
            "ncav_price_ratio": ncav_price_ratio,
            "market_cap": float(filing["market_cap"]) if filing["market_cap"] is not None else None,
            "exchange": filing["exchange"],
            "filing_date": filing_date,
            "period_end_date": filing["period_end_date"],
            "days_since_filing": days_since_filing,
            "source_url": filing["source_url"],
            "avg_dollar_volume": avg_dollar_volume,
        })

    results.sort(key=lambda r: r["ncav_price_ratio"], reverse=True)
    logger.info(
        "Screen complete: %d companies qualify out of %d screened",
        len(results), len(filings),
    )
    return results
