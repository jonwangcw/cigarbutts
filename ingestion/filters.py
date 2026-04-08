"""Stage 1 metadata filters — applied to the raw EDGAR universe before any XBRL fetch."""

import logging

logger = logging.getLogger(__name__)

ALLOWED_EXCHANGES = {"NYSE", "NASDAQ", "AMEX"}
FINANCIAL_SIC_MIN = 6000
FINANCIAL_SIC_MAX = 6799


def apply_stage1_filters(companies: list[dict]) -> list[dict]:
    """Filter the EDGAR company universe to NYSE/NASDAQ/AMEX companies.

    Excludes companies where exchange is not NYSE, NASDAQ, or AMEX.
    SIC-based filtering (no SIC, financial sector) is deferred to the pipeline
    loop after fetching submissions, since SIC is not in the universe endpoint.

    Args:
        companies: List of company dicts from fetch_company_universe().

    Returns:
        Filtered list of company dicts.
    """
    passed = []
    excluded_exchange = 0

    for company in companies:
        exchange = (company.get("exchange") or "").upper()
        if exchange not in ALLOWED_EXCHANGES:
            excluded_exchange += 1
            continue
        passed.append(company)

    logger.info(
        "Stage 1 filter: %d passed, %d excluded (exchange)",
        len(passed),
        excluded_exchange,
    )
    return passed


def is_financial_sic(sic: str | int | None) -> bool:
    """Return True if the SIC code falls in the financial sector range 6000–6799."""
    if sic is None:
        return False
    try:
        return FINANCIAL_SIC_MIN <= int(sic) <= FINANCIAL_SIC_MAX
    except (ValueError, TypeError):
        return False
