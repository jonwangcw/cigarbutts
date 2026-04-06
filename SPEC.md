# SPEC.md — Net-Net Stock Screener

## Project Overview

A Graham-style NCAV (Net Current Asset Value) screener that identifies US-listed stocks
trading below 2/3 of their net current asset value (NCAV/price ratio > 1.5). Uses
SEC-filed financial data as the authoritative source for fundamentals and yfinance for
historical price data. Designed for both current screening and point-in-time backtesting
without look-ahead bias.

---

## Repository Layout

```
netnet-screener/
├── SPEC.md
├── CLAUDE.md
├── README.md
├── .env                          # DB credentials, never committed
├── .env.example                  # Template with required keys, committed
├── requirements.txt
│
├── ingestion/
│   ├── __init__.py
│   ├── edgar.py                  # EDGAR API client
│   ├── xbrl.py                   # SEC XBRL JSON parser
│   ├── prices.py                 # yfinance historical price fetch
│   ├── filters.py                # Stage 1 metadata filters
│   └── pipeline.py               # Pipeline orchestrator
│
├── db/
│   ├── __init__.py
│   ├── schema.sql                # Table definitions and indexes
│   ├── connection.py             # psycopg2 connection pool/context manager
│   └── queries.py                # All SQL queries as named functions
│
├── screener/
│   ├── __init__.py
│   └── screen.py                 # Assembles result set for a given screen date
│
├── dashboard/
│   ├── __init__.py
│   └── app.py                    # Streamlit application
│
├── scripts/
│   ├── init_db.py                # Run once: creates schema
│   ├── ingest_historical.py      # Run once: full ingest from 2012
│   └── update.py                 # Run manually: incremental update
│
└── tests/
    ├── test_xbrl.py              # Unit tests for XBRL JSON parsing logic
    └── test_queries.py           # Unit tests for as-of query correctness
```

---

## Environment Variables

The `.env` file must define the following. The `.env.example` file should contain these
keys with empty or placeholder values and must be committed to version control. The
`.env` file itself must never be committed.

```
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=netnet
POSTGRES_USER=
POSTGRES_PASSWORD=
EDGAR_USER_AGENT=          # Required by SEC: "Name email@address.com"
```

---

## Database

### Engine
PostgreSQL via psycopg2 (no ORM). All queries are plain SQL defined in `db/queries.py`.

### Connection
`db/connection.py` provides a context manager that opens and closes a psycopg2
connection using credentials from environment variables. All database access goes
through this context manager.

### Schema

Defined in `db/schema.sql`. Applied by running `scripts/init_db.py`.

```sql
CREATE TABLE IF NOT EXISTS filings (
    id                  SERIAL PRIMARY KEY,
    ticker              TEXT NOT NULL,
    company_name        TEXT NOT NULL,
    cik                 TEXT NOT NULL,
    filing_date         DATE NOT NULL,      -- Date filing was publicly released
    period_end_date     DATE NOT NULL,      -- Accounting period end (display/staleness only)
    form_type           TEXT NOT NULL,      -- '10-K', '10-Q', '10-K/A', '10-Q/A'
    current_assets      NUMERIC,
    total_liabilities   NUMERIC,
    shares_outstanding  NUMERIC,
    ncav                NUMERIC,            -- Computed: current_assets - total_liabilities
    ncav_per_share      NUMERIC,            -- Computed: ncav / shares_outstanding
    sic_code            TEXT,
    exchange            TEXT,
    market_cap          NUMERIC,            -- At time of filing
    source_url          TEXT,               -- Direct link to SEC filing
    ingested_at         TIMESTAMPTZ DEFAULT NOW()
);

-- Indexes to support the as-of backtesting query efficiently
CREATE INDEX IF NOT EXISTS idx_filings_ticker_date
    ON filings (ticker, filing_date DESC);

CREATE INDEX IF NOT EXISTS idx_filings_filing_date
    ON filings (filing_date);

-- Tracks pipeline runs for incremental update logic
CREATE TABLE IF NOT EXISTS ingest_runs (
    id              SERIAL PRIMARY KEY,
    run_type        TEXT NOT NULL,          -- 'historical' or 'incremental'
    started_at      TIMESTAMPTZ NOT NULL,
    completed_at    TIMESTAMPTZ,
    filings_added   INTEGER,
    notes           TEXT
);
```

---

## Data Sources

### SEC EDGAR (`ingestion/edgar.py`)

All requests to the EDGAR API must include the `User-Agent` header set to the value
of the `EDGAR_USER_AGENT` environment variable. Failure to do so will result in
rate limiting by the SEC.

Respect EDGAR's rate limit of 10 requests/second. Implement a simple rate limiter
(e.g. `time.sleep(0.11)` between requests) in the EDGAR client.

**Endpoints used:**

1. **Company tickers universe**
   `https://www.sec.gov/files/company_tickers_exchange.json`
   Returns all SEC-registered companies with ticker, CIK, name, and exchange.
   Used to build the initial universe before Stage 1 filtering.

2. **Company submissions (filing metadata)**
   `https://data.sec.gov/submissions/CIK{cik_padded}.json`
   CIK must be zero-padded to 10 digits.
   Returns all filings for a company including `filingDate`, `periodOfReport`,
   and `form` (form type). Filter to form types: `10-K`, `10-Q`, `10-K/A`, `10-Q/A`.

3. **XBRL company facts (financials)**
   `https://data.sec.gov/api/xbrl/companyfacts/CIK{cik_padded}.json`
   Returns all reported XBRL financial concepts as structured JSON. Used in
   `ingestion/xbrl.py` to extract balance sheet figures.

### XBRL JSON Parsing (`ingestion/xbrl.py`)

The companyfacts JSON structure is:
```
data["facts"]["us-gaap"][CONCEPT]["units"]["USD"][LIST OF FILINGS]
```

Each entry in the list contains `val`, `end` (period end date), `filed` (filing date),
`form`, and `accn` (accession number).

**Required concepts and fallback order:**

| Field | Primary tag | Fallback tags |
|---|---|---|
| Current assets | `AssetsCurrent` | `Assets` (flag if fallback used) |
| Total liabilities | `Liabilities` | `LiabilitiesAndStockholdersEquity` minus `StockholdersEquity` |
| Shares outstanding | `CommonStockSharesOutstanding` | `EntityCommonStockSharesOutstanding` |

**Matching filing records to companyfacts entries:**
Match on `accn` (accession number) where possible. If accession number is unavailable,
match on `end` date (periodOfReport) and `form` type, preferring the entry with the
latest `filed` date for a given period (handles amendments automatically).

**Failure handling:**
If required concepts cannot be extracted for a filing, log the CIK, ticker, and
accession number to a warnings log and skip that filing. Do not abort the pipeline run.
A filing with missing data is preferable to a crashed pipeline.

**NCAV computation:**
```python
ncav = current_assets - total_liabilities
ncav_per_share = ncav / shares_outstanding
```

### Stock Prices (`ingestion/prices.py`)

Use `yfinance` to fetch historical closing prices.

```python
import yfinance as yf

def get_price_on_date(ticker: str, date: str) -> float | None:
    """
    Returns the closing price for ticker on or immediately before date.
    Returns None if the ticker cannot be resolved (e.g. delisted).
    """
```

Delisted tickers will still exist in the database for historical backtesting purposes.
yfinance may not resolve them — handle this gracefully by returning None and excluding
those companies from the screen result rather than raising an exception.

---

## Ingestion Pipeline

### Stage 1 — Metadata Filter (`ingestion/filters.py`)

Applied to raw EDGAR universe before any XBRL fetch.

**Exclusion criteria (any one excludes the company):**
- Exchange not in `{'NYSE', 'NASDAQ', 'AMEX'}` (exact string match against EDGAR data)
- SIC code in financial sector range `6000–6799` (banks, insurance, REITs, investment trusts)
- No SIC code available

**Universe filter:**
- US companies only (enforced by using the EDGAR US company tickers endpoint)

Market cap filtering is deferred to Stage 4 (dashboard) because market cap at filing
time requires price data. The Stage 1 filter uses only metadata available without
additional API calls.

### Stage 2 — XBRL Parse (`ingestion/xbrl.py` + `ingestion/edgar.py`)

For each company passing Stage 1:
1. Fetch the companyfacts JSON from EDGAR
2. For each 10-K / 10-Q / 10-K/A / 10-Q/A filing since 2012-01-01, extract
   current assets, total liabilities, shares outstanding
3. Compute NCAV and NCAV/share
4. Write the record to the `filings` table

### Stage 3 — Price Fetch (`ingestion/prices.py`)

For each filing record inserted in Stage 2:
1. Fetch the closing price on `filing_date` via yfinance
2. Update the filing record with `market_cap` (price × shares_outstanding)

Note: price at filing date is stored for market cap calculation and reference.
The actual NCAV/price ratio displayed in the screener is always computed at query
time using the price on the screen date, not the price at filing date.

### Orchestrator (`ingestion/pipeline.py`)

Entry point for both full historical and incremental runs. Responsibilities:
- Accepts a `mode` argument: `'historical'` or `'incremental'`
- For `'historical'`: processes all companies from 2012-01-01 onward
- For `'incremental'`: reads `last_completed_at` from `ingest_runs`, fetches only
  filings with `filing_date > last_completed_at`
- Processes companies sequentially with progress logging (do not parallelize in
  the prototype — EDGAR rate limits make parallelism dangerous without a proper
  request queue)
- Catches and logs per-company exceptions without aborting the full run
- Writes a record to `ingest_runs` on completion

---

## Screening Logic (`screener/screen.py`)

### As-Of Query

For a screen run on date D, select the most recent filing per ticker whose
`filing_date <= D`:

```sql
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
```

### Price Fetch and Ratio Computation

For each company returned by the as-of query:
1. Fetch historical closing price on `screen_date` via yfinance
2. If price is None (delisted, unresolvable): exclude from results
3. Compute `ncav_price_ratio = ncav_per_share / price`
4. Compute `days_since_filing = screen_date - filing_date`

### Threshold Filter

Return only companies where `ncav_price_ratio >= 1.5`.

### Result Schema

Each result record contains:
```python
{
    "ticker": str,
    "company_name": str,
    "price": float,
    "ncav_per_share": float,
    "ncav_price_ratio": float,
    "market_cap": float,
    "exchange": str,
    "filing_date": date,
    "period_end_date": date,
    "days_since_filing": int,
    "source_url": str,
}
```

---

## Dashboard (`dashboard/app.py`)

Built with Streamlit.

### Layout

**Header section:**
- App title: "Net-Net Stock Screener"
- Date input: user enters the screen date (defaults to today)
- "Run Screen" button triggers `screener/screen.py`

**Sidebar filters (applied to results after screening):**
- Minimum stock price (float input, default $1.00)
- Minimum 30-day average daily dollar volume (float input, default $0 — off by default)
- Exchange (multiselect: NYSE, NASDAQ, AMEX — all selected by default)
- Market cap range (min/max numeric inputs)

**Results section:**
- Count of qualifying companies displayed above the table
- Results table with columns:
  - Company (name + ticker)
  - Price
  - NCAV/Share
  - NCAV/Price Ratio (sorted descending by default)
  - Market Cap
  - Exchange
  - Filing Date
  - Days Since Filing (highlighted in amber if > 90 days)
  - Source (clickable link to SEC filing)
- If no companies qualify: display a message stating the count of companies
  screened and that none met the threshold, rather than an empty table

**Staleness flag:**
Rows where `days_since_filing > 90` are highlighted in amber to signal that the
balance sheet data is more than one quarter old.

---

## Scripts

### `scripts/init_db.py`
Reads `db/schema.sql` and executes it against the configured PostgreSQL instance.
Idempotent — uses `CREATE TABLE IF NOT EXISTS`. Safe to re-run.

### `scripts/ingest_historical.py`
Calls `ingestion/pipeline.py` with `mode='historical'`. Intended to be run once.
Logs progress to stdout. Expected runtime: hours for the full EDGAR universe — user
should be warned in the README.

### `scripts/update.py`
Calls `ingestion/pipeline.py` with `mode='incremental'`. Intended to be run
manually as needed to bring the database up to date with recent filings.

---

## Error Handling and Logging

- Use Python's standard `logging` module throughout. Do not use `print()` in
  library code (only in scripts).
- Log level `INFO` for normal pipeline progress (company processed, filing added).
- Log level `WARNING` for recoverable issues (missing XBRL concept, yfinance
  failure, filing skipped).
- Log level `ERROR` for unexpected exceptions caught at the pipeline orchestrator level.
- All warnings about skipped filings should include: ticker, CIK, filing_date,
  and reason for skipping.

---

## Testing

### `tests/test_xbrl.py`
Unit tests for `ingestion/xbrl.py`. Use fixture JSON files (captured real EDGAR
responses) rather than live API calls. Test cases must cover:
- Happy path: all three concepts present and correctly extracted
- Fallback: primary tag missing, fallback tag used
- Failure: required concept entirely absent, function returns None gracefully
- Amendment handling: two entries for same period, correct (later) one selected

### `tests/test_queries.py`
Unit tests for the as-of query in `db/queries.py`. Use a test PostgreSQL database
(configured via environment variables) or SQLite-compatible query if abstracted.
Test cases must cover:
- Correct filing selected when multiple filings exist for the same ticker
- Filing with `filing_date` exactly equal to `screen_date` is included
- Filing with `filing_date` one day after `screen_date` is excluded
- Amendment supersedes original for the same period

---

## Dependencies (`requirements.txt`)

```
psycopg2-binary
yfinance
streamlit
requests
python-dotenv
pytest
```

---

## Constraints and Conventions

- Python 3.11+
- All database access via `db/connection.py` context manager — no ad hoc connections
- No ORM. All SQL written explicitly in `db/queries.py`
- No parallelism in the prototype ingestion pipeline
- EDGAR `User-Agent` header must be present on every request
- `.env` must never be committed. `.env.example` must always be kept up to date
- All monetary values stored as `NUMERIC` (not `FLOAT`) to avoid floating point
  rounding errors in financial calculations
- The `filingDate` field is always used for point-in-time queries.
  `periodOfReport` is never used for filtering or sorting in backtesting logic.
```
