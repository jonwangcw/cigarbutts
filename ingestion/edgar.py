"""EDGAR API client — universe fetch, submissions fetch, and company facts fetch."""

import logging
import os
import time

import requests

logger = logging.getLogger(__name__)

_UNIVERSE_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
_COMPANY_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"

_RATE_LIMIT_SLEEP = 0.11  # SEC allows max 10 requests/second


def _get_headers() -> dict[str, str]:
    """Return required HTTP headers for all EDGAR requests."""
    return {"User-Agent": os.environ["EDGAR_USER_AGENT"]}


def _get(url: str) -> dict:
    """GET a JSON endpoint with the required User-Agent header and rate limiting."""
    time.sleep(_RATE_LIMIT_SLEEP)
    resp = requests.get(url, headers=_get_headers(), timeout=30)
    resp.raise_for_status()
    return resp.json()


def fetch_company_universe() -> list[dict]:
    """Fetch the full SEC-registered company universe with ticker, CIK, name, exchange.

    Returns:
        List of dicts with keys: ticker, cik, name, exchange.
    """
    logger.info("Fetching company universe from EDGAR")
    data = _get(_UNIVERSE_URL)
    # Response shape: {"fields": [...], "data": [[val, val, ...], ...]}
    fields = data["fields"]
    rows = data["data"]
    companies = [dict(zip(fields, row)) for row in rows]
    logger.info("Fetched %d companies from EDGAR universe", len(companies))
    return companies


def fetch_submissions(cik: str) -> dict:
    """Fetch all filing submissions metadata for a company by CIK.

    Args:
        cik: Company CIK (will be zero-padded to 10 digits).

    Returns:
        Raw submissions JSON dict from EDGAR.
    """
    cik_padded = str(cik).zfill(10)
    url = _SUBMISSIONS_URL.format(cik=cik_padded)
    logger.debug("Fetching submissions for CIK %s", cik_padded)
    return _get(url)


def fetch_company_facts(cik: str) -> dict:
    """Fetch XBRL company facts (all reported financial concepts) for a company.

    Args:
        cik: Company CIK (will be zero-padded to 10 digits).

    Returns:
        Raw companyfacts JSON dict from EDGAR.
    """
    cik_padded = str(cik).zfill(10)
    url = _COMPANY_FACTS_URL.format(cik=cik_padded)
    logger.debug("Fetching company facts for CIK %s", cik_padded)
    return _get(url)


def extract_filings_from_submissions(
    submissions: dict,
    cutoff_date: str,
) -> list[dict]:
    """Extract qualifying filing records from a submissions response.

    Filters to form types 10-K, 10-Q, 10-K/A, 10-Q/A with filingDate >= cutoff_date.

    Args:
        submissions: Raw submissions JSON from fetch_submissions().
        cutoff_date: ISO date string (YYYY-MM-DD). Only filings on or after this date.

    Returns:
        List of dicts with keys: accn, filingDate, periodOfReport, form.
    """
    QUALIFYING_FORMS = {"10-K", "10-Q", "10-K/A", "10-Q/A"}

    recent = submissions.get("filings", {}).get("recent", {})
    accns = recent.get("accessionNumber", [])
    dates = recent.get("filingDate", [])
    periods = recent.get("reportDate", [])
    forms = recent.get("form", [])

    results = []
    for accn, filing_date, period, form in zip(accns, dates, periods, forms):
        if form not in QUALIFYING_FORMS:
            continue
        if filing_date < cutoff_date:
            continue
        results.append(
            {
                "accn": accn,
                "filingDate": filing_date,
                "periodOfReport": period,  # sourced from reportDate in submissions JSON
                "form": form,
            }
        )

    return results
