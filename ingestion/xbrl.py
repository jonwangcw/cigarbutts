"""XBRL JSON parser — extracts balance sheet figures from SEC companyfacts responses."""

import logging
from decimal import Decimal

logger = logging.getLogger(__name__)

# Concept lookup order: first tag is primary, rest are fallbacks
_CURRENT_ASSETS_TAGS = ["AssetsCurrent", "Assets"]
_LIABILITIES_TAGS = ["Liabilities"]
_LIABILITIES_FALLBACK_SUM = ("LiabilitiesAndStockholdersEquity", "StockholdersEquity")
_SHARES_TAGS_USGAAP = ["CommonStockSharesOutstanding"]
_SHARES_TAGS_DEI = ["EntityCommonStockSharesOutstanding"]


def _get_usd_entries(facts: dict, concept: str) -> list[dict]:
    """Return filing entries for a us-gaap USD concept, or [] if missing."""
    try:
        return facts["facts"]["us-gaap"][concept]["units"]["USD"]
    except (KeyError, TypeError):
        return []


def _get_shares_entries(facts: dict, concept: str) -> list[dict]:
    """Return filing entries for a us-gaap shares concept, or [] if missing."""
    try:
        return facts["facts"]["us-gaap"][concept]["units"]["shares"]
    except (KeyError, TypeError):
        return []


def _get_dei_shares_entries(facts: dict, concept: str) -> list[dict]:
    """Return filing entries for a DEI shares concept (e.g. EntityCommonStockSharesOutstanding)."""
    try:
        return facts["facts"]["dei"][concept]["units"]["shares"]
    except (KeyError, TypeError):
        return []


def _best_entry(
    entries: list[dict],
    accn: str | None,
    period_end: str,
    form: str,
) -> dict | None:
    """Select the best matching entry from a list of XBRL concept entries.

    Match strategy:
    1. If accn is provided, match exactly on accession number.
    2. Otherwise, filter to entries where end == period_end and form == form,
       then pick the entry with the latest 'filed' date (handles amendments).

    Args:
        entries: List of XBRL filing entries for a concept.
        accn: Accession number to match, or None.
        period_end: Period end date string (YYYY-MM-DD).
        form: Filing form type (e.g. '10-K').

    Returns:
        Best matching entry dict, or None if no match found.
    """
    if accn is not None:
        # Prefer accn + period_end: avoids picking up comparative prior-period values
        # that share the same accession number in the same filing.
        for entry in entries:
            if entry.get("accn") == accn and entry.get("end") == period_end:
                return entry
        # Fall back to accn-only for cover-page items (e.g. shares) where end date differs.
        for entry in entries:
            if entry.get("accn") == accn:
                return entry

    # Fallback: match on period end + form, prefer latest filed
    candidates = [
        e for e in entries
        if e.get("end") == period_end and e.get("form") == form
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda e: e.get("filed", ""))


def extract_filing_financials(
    facts: dict,
    accn: str | None,
    period_end: str,
    form: str,
    ticker: str = "",
    cik: str = "",
) -> dict | None:
    """Extract current assets, total liabilities, and shares outstanding for a filing.

    Tries primary XBRL concepts first, then falls back per SPEC rules.
    Returns None (with a warning log) if any required concept cannot be resolved.

    Args:
        facts: Raw companyfacts JSON from fetch_company_facts().
        accn: Accession number for this filing (used for concept matching).
        period_end: Period end date string (YYYY-MM-DD).
        form: Filing form type (e.g. '10-Q').
        ticker: Ticker symbol (for warning log context).
        cik: CIK (for warning log context).

    Returns:
        Dict with keys: current_assets (Decimal), total_liabilities (Decimal),
        shares_outstanding (Decimal), used_assets_fallback (bool).
        Or None if extraction failed.
    """
    # --- Current assets ---
    current_assets: Decimal | None = None
    used_assets_fallback = False

    for i, tag in enumerate(_CURRENT_ASSETS_TAGS):
        entries = _get_usd_entries(facts, tag)
        entry = _best_entry(entries, accn, period_end, form)
        if entry is not None:
            current_assets = Decimal(str(entry["val"]))
            if i > 0:
                used_assets_fallback = True
                logger.warning(
                    "Used fallback tag '%s' for current assets: ticker=%s cik=%s "
                    "accn=%s period_end=%s",
                    tag, ticker, cik, accn, period_end,
                )
            break

    if current_assets is None:
        logger.warning(
            "Could not extract current assets: ticker=%s cik=%s accn=%s period_end=%s",
            ticker, cik, accn, period_end,
        )
        return None

    # --- Total liabilities ---
    total_liabilities: Decimal | None = None

    entries = _get_usd_entries(facts, _LIABILITIES_TAGS[0])
    entry = _best_entry(entries, accn, period_end, form)
    if entry is not None:
        total_liabilities = Decimal(str(entry["val"]))
    else:
        # Fallback: LiabilitiesAndStockholdersEquity - StockholdersEquity
        lse_tag, se_tag = _LIABILITIES_FALLBACK_SUM
        lse_entries = _get_usd_entries(facts, lse_tag)
        se_entries = _get_usd_entries(facts, se_tag)
        lse_entry = _best_entry(lse_entries, accn, period_end, form)
        se_entry = _best_entry(se_entries, accn, period_end, form)
        if lse_entry is not None and se_entry is not None:
            total_liabilities = Decimal(str(lse_entry["val"])) - Decimal(str(se_entry["val"]))
            logger.warning(
                "Used fallback for total liabilities (%s - %s): ticker=%s cik=%s "
                "accn=%s period_end=%s",
                lse_tag, se_tag, ticker, cik, accn, period_end,
            )

    if total_liabilities is None:
        logger.warning(
            "Could not extract total liabilities: ticker=%s cik=%s accn=%s period_end=%s",
            ticker, cik, accn, period_end,
        )
        return None

    # --- Shares outstanding ---
    shares_outstanding: Decimal | None = None

    # Try us-gaap tags first (period-matched)
    for tag in _SHARES_TAGS_USGAAP:
        entries = _get_shares_entries(facts, tag)
        entry = _best_entry(entries, accn, period_end, form)
        if entry is not None:
            shares_outstanding = Decimal(str(entry["val"]))
            break

    # Try DEI namespace (EntityCommonStockSharesOutstanding lives under dei, not us-gaap).
    # Cover-page shares may have a different end date, so fall back to accn-only match.
    if shares_outstanding is None:
        for tag in _SHARES_TAGS_DEI:
            entries = _get_dei_shares_entries(facts, tag)
            # Try period+form match first
            entry = _best_entry(entries, accn, period_end, form)
            if entry is None and accn is not None:
                # Cover-page shares often tagged with a different end date — match accn only
                for e in entries:
                    if e.get("accn") == accn:
                        entry = e
                        break
            if entry is not None:
                shares_outstanding = Decimal(str(entry["val"]))
                break

    if shares_outstanding is None:
        logger.warning(
            "Could not extract shares outstanding: ticker=%s cik=%s accn=%s period_end=%s",
            ticker, cik, accn, period_end,
        )
        return None

    if shares_outstanding == 0:
        logger.warning(
            "Shares outstanding is zero, skipping: ticker=%s cik=%s accn=%s period_end=%s",
            ticker, cik, accn, period_end,
        )
        return None

    return {
        "current_assets": current_assets,
        "total_liabilities": total_liabilities,
        "shares_outstanding": shares_outstanding,
        "used_assets_fallback": used_assets_fallback,
    }
