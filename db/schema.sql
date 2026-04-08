CREATE TABLE IF NOT EXISTS filings (
    id                  SERIAL PRIMARY KEY,
    ticker              TEXT NOT NULL,
    company_name        TEXT NOT NULL,
    cik                 TEXT NOT NULL,
    filing_date         DATE NOT NULL,
    period_end_date     DATE NOT NULL,
    form_type           TEXT NOT NULL,
    current_assets      NUMERIC,
    total_liabilities   NUMERIC,
    shares_outstanding  NUMERIC,
    ncav                NUMERIC,
    ncav_per_share      NUMERIC,
    sic_code            TEXT,
    exchange            TEXT,
    market_cap          NUMERIC,
    source_url          TEXT,
    ingested_at         TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_filings_ticker_date
    ON filings (ticker, filing_date DESC);

CREATE INDEX IF NOT EXISTS idx_filings_filing_date
    ON filings (filing_date);

CREATE TABLE IF NOT EXISTS ingest_runs (
    id              SERIAL PRIMARY KEY,
    run_type        TEXT NOT NULL,
    started_at      TIMESTAMPTZ NOT NULL,
    completed_at    TIMESTAMPTZ,
    filings_added   INTEGER,
    notes           TEXT
);
