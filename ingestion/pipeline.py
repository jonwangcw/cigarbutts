"""Pipeline orchestrator — drives both historical and incremental ingestion runs."""

import logging
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from db.connection import get_connection
from db.queries import (
    complete_ingest_run,
    filing_exists,
    get_last_completed_run,
    insert_filing,
    insert_ingest_run,
    update_filing_market_cap,
)
from ingestion.edgar import (
    extract_filings_from_submissions,
    fetch_company_facts,
    fetch_company_universe,
    fetch_submissions,
)
from ingestion.filters import apply_stage1_filters, is_financial_sic
from ingestion.prices import get_price_on_date
from ingestion.xbrl import extract_filing_financials

logger = logging.getLogger(__name__)

_HISTORICAL_CUTOFF = date(2012, 1, 1)


def _build_source_url(cik: str, accn: str) -> str:
    """Build a direct link to the SEC filing viewer for the given CIK and accession number."""
    cik_padded = str(cik).zfill(10)
    accn_nodash = accn.replace("-", "")
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik_padded)}/{accn_nodash}/{accn_nodash}-index.htm"


def run_pipeline(mode: str, company_limit: int | None = None) -> None:
    """Orchestrate full historical or incremental EDGAR ingestion.

    Processes companies sequentially (no parallelism — EDGAR rate limits).
    Per-company failures are caught and logged; they do not abort the run.

    Args:
        mode: 'historical' to ingest from 2012-01-01, or 'incremental' to
              ingest only filings since the last completed run.
        company_limit: If set, process only the first N companies after Stage 1
              filtering. Useful for sampling before committing to a full run.
    """
    if mode not in ("historical", "incremental"):
        raise ValueError(f"mode must be 'historical' or 'incremental', got {mode!r}")

    logger.info("Starting %s pipeline run", mode)
    started_at = datetime.now(tz=timezone.utc)

    # Determine cutoff date
    cutoff: date
    if mode == "historical":
        cutoff = _HISTORICAL_CUTOFF
    else:
        with get_connection() as conn:
            last_run = get_last_completed_run(conn)
        if last_run is not None:
            cutoff = last_run.date()
            logger.info("Incremental cutoff: %s (last completed run)", cutoff)
        else:
            cutoff = _HISTORICAL_CUTOFF
            logger.info("No completed run found; falling back to historical cutoff %s", cutoff)

    cutoff_str = cutoff.isoformat()

    # Record the start of this run
    with get_connection() as conn:
        run_id = insert_ingest_run(conn, run_type=mode, started_at=started_at)
    logger.info("Ingest run id=%d started", run_id)

    # Fetch and filter universe
    companies = fetch_company_universe()
    companies = apply_stage1_filters(companies)
    if company_limit is not None:
        companies = companies[:company_limit]
        logger.info("Sample mode: limiting to %d companies", company_limit)

    logger.info("Processing %d companies after Stage 1 filter", len(companies))

    total_filings_added = 0
    error_count = 0
    skipped_no_sic = 0
    skipped_financial_sic = 0
    skipped_no_filings = 0

    for i, company in enumerate(companies):
        ticker = company.get("ticker", "UNKNOWN")
        cik = str(company.get("cik", ""))
        name = company.get("name", "")
        exchange = company.get("exchange", "")
        sic = str(company.get("sic") or company.get("sicCode") or "")

        if i % 100 == 0:
            logger.info(
                "Progress: %d/%d companies processed, %d filings added so far",
                i, len(companies), total_filings_added,
            )

        try:
            submissions = fetch_submissions(cik)

            # SIC filter deferred here because universe endpoint lacks SIC data
            sub_sic = submissions.get("sic") or None
            if sub_sic is None:
                skipped_no_sic += 1
                logger.debug("Skipping %s: no SIC in submissions", ticker)
                continue
            if is_financial_sic(sub_sic):
                skipped_financial_sic += 1
                logger.debug("Skipping %s: financial SIC %s", ticker, sub_sic)
                continue
            # Propagate SIC to company record for later storage
            sic = str(sub_sic)

            qualifying_filings = extract_filings_from_submissions(submissions, cutoff_str)

            if not qualifying_filings:
                skipped_no_filings += 1
                continue

            facts = fetch_company_facts(cik)

            for filing in qualifying_filings:
                accn = filing["accn"]
                filing_date_str = filing["filingDate"]
                period_end_str = filing["periodOfReport"]
                form = filing["form"]

                # Dedup check
                with get_connection() as conn:
                    if filing_exists(conn, cik, accn):
                        logger.debug(
                            "Skipping existing filing: ticker=%s accn=%s", ticker, accn
                        )
                        continue

                financials = extract_filing_financials(
                    facts=facts,
                    accn=accn,
                    period_end=period_end_str,
                    form=form,
                    ticker=ticker,
                    cik=cik,
                )
                if financials is None:
                    continue

                current_assets = financials["current_assets"]
                total_liabilities = financials["total_liabilities"]
                shares_outstanding = financials["shares_outstanding"]

                ncav = current_assets - total_liabilities
                try:
                    ncav_per_share = ncav / shares_outstanding
                except InvalidOperation:
                    logger.warning(
                        "NCAV/share computation failed: ticker=%s accn=%s", ticker, accn
                    )
                    continue

                filing_date = date.fromisoformat(filing_date_str)
                period_end_date = date.fromisoformat(period_end_str)
                source_url = _build_source_url(cik, accn)

                with get_connection() as conn:
                    filing_id = insert_filing(
                        conn=conn,
                        ticker=ticker,
                        company_name=name,
                        cik=cik,
                        filing_date=filing_date,
                        period_end_date=period_end_date,
                        form_type=form,
                        current_assets=current_assets,
                        total_liabilities=total_liabilities,
                        shares_outstanding=shares_outstanding,
                        ncav=ncav,
                        ncav_per_share=ncav_per_share,
                        sic_code=sic or None,
                        exchange=exchange or None,
                        source_url=source_url,
                    )

                # Fetch price and update market cap
                price = get_price_on_date(ticker, filing_date_str)
                if price is not None:
                    market_cap = Decimal(str(price)) * shares_outstanding
                    with get_connection() as conn:
                        update_filing_market_cap(conn, filing_id, market_cap)

                total_filings_added += 1
                logger.info(
                    "Added filing: ticker=%s form=%s filing_date=%s",
                    ticker, form, filing_date_str,
                )

        except Exception as e:
            error_count += 1
            logger.error(
                "Failed to process ticker=%s cik=%s: %s",
                ticker, cik, e,
                exc_info=True,
            )
            continue

    completed_at = datetime.now(tz=timezone.utc)
    notes = f"{error_count} company-level errors" if error_count else ""

    with get_connection() as conn:
        complete_ingest_run(
            conn=conn,
            run_id=run_id,
            completed_at=completed_at,
            filings_added=total_filings_added,
            notes=notes,
        )

    logger.info(
        "Pipeline run id=%d completed: %d filings added, %d errors, "
        "%d skipped (no SIC), %d skipped (financial SIC), %d skipped (no qualifying filings)",
        run_id, total_filings_added, error_count,
        skipped_no_sic, skipped_financial_sic, skipped_no_filings,
    )
