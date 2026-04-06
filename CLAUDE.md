# CLAUDE.md — Claude Code Instructions

## What This Project Is

A Graham-style net-net stock screener. It ingests SEC EDGAR filing data into a local
PostgreSQL database and provides a Streamlit dashboard for point-in-time backtesting.
Read SPEC.md fully before writing any code.

---

## Before You Start Any Task

- Read SPEC.md if you have not already done so in this session
- Confirm your understanding of which module you are working in and its stated
  responsibility before writing code
- If a task is ambiguous or would require a decision not covered by the SPEC,
  stop and ask rather than assuming

---

## Hard Rules — Never Do These Without Explicit Confirmation

- Do not parallelize the ingestion pipeline. EDGAR rate limits make this dangerous.
- Do not use an ORM. All SQL is written explicitly in `db/queries.py`.
- Do not use `FLOAT` for monetary values. Use `NUMERIC` in the schema and
  `Decimal` in Python where precision matters.
- Do not use `periodOfReport` for filtering or sorting in any backtesting query.
  Only `filing_date` is used for point-in-time logic. This is the most important
  correctness constraint in the project.
- Do not commit or reference `.env` in any code or documentation. Use `.env.example`.
- Do not add dependencies not listed in `requirements.txt` without asking first.

---

## Code Conventions

- Python 3.11+
- Type hints on all function signatures
- Docstrings on all public functions — one line summary, then params/returns if
  non-obvious
- Use Python's `logging` module throughout. No `print()` in library code.
  Scripts (`scripts/`) may use print for user-facing progress output.
- All database access goes through `db/connection.py`. No ad hoc psycopg2
  connections elsewhere.
- All SQL queries live in `db/queries.py` as named functions. No inline SQL
  in other modules.
- Environment variables loaded via `python-dotenv` at the entry point of each
  script. Library modules read from `os.environ` directly — do not call
  `load_dotenv()` inside library code.

---

## EDGAR API Rules

- Every request to any EDGAR endpoint must include the header:
  `User-Agent: {EDGAR_USER_AGENT}` where the value comes from the environment variable.
- Rate limit: maximum 10 requests/second. Implement as `time.sleep(0.11)` between
  requests in `ingestion/edgar.py`.
- CIKs must be zero-padded to 10 digits when constructing EDGAR URLs.

---

## Error Handling Philosophy

The ingestion pipeline must be robust to per-company failures. A single company
failing to parse should never abort the full pipeline run. The pattern to follow:

```python
for company in companies:
    try:
        process(company)
    except Exception as e:
        logger.error(f"Failed to process {company['ticker']} ({company['cik']}): {e}")
        continue
```

Log enough context to diagnose the failure later (ticker, CIK, filing date, reason).

---

## Testing

- Tests live in `tests/`
- Use fixture files (saved JSON) for XBRL tests — do not make live API calls in tests
- The as-of query tests require a test PostgreSQL database. Configure via environment
  variables with a `TEST_` prefix (e.g. `TEST_POSTGRES_DB`).
- Run tests with `pytest` from the project root

---

## What To Build First (Suggested Order)

1. `db/schema.sql` and `scripts/init_db.py` — get the database standing
2. `db/connection.py` — connection context manager
3. `ingestion/edgar.py` — EDGAR client (universe fetch + submissions fetch)
4. `ingestion/filters.py` — Stage 1 metadata filter
5. `ingestion/xbrl.py` — XBRL JSON parser + unit tests
6. `db/queries.py` — as-of query + unit tests
7. `ingestion/prices.py` — yfinance wrapper
8. `ingestion/pipeline.py` — orchestrator
9. `scripts/ingest_historical.py` and `scripts/update.py`
10. `screener/screen.py`
11. `dashboard/app.py`
12. `scripts/init_db.py` final polish + README
```
