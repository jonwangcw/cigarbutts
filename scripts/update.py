"""Run an incremental update to ingest filings since the last completed run."""

import argparse
import logging
import sys

from dotenv import load_dotenv

load_dotenv()

from ingestion.pipeline import run_pipeline  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Incremental EDGAR ingestion pipeline.")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        metavar="N",
        help="Process only the first N companies (for testing). Omit for full run.",
    )
    args = parser.parse_args()

    print("Starting incremental update.")
    run_pipeline(mode="incremental", company_limit=args.limit)
    print("Incremental update complete.")


if __name__ == "__main__":
    sys.exit(main())
