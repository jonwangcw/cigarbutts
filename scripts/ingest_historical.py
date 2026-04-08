"""Run the full historical ingestion pipeline from 2012-01-01 onward.

Intended to be run once. Expected runtime: several hours for the full EDGAR universe.
Use --limit N to process only N companies as a smoke test before the full run.
"""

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
    parser = argparse.ArgumentParser(description="Historical EDGAR ingestion pipeline.")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        metavar="N",
        help="Process only the first N companies (for testing). Omit for full run.",
    )
    args = parser.parse_args()

    if args.limit is not None:
        print(f"Sample mode: processing {args.limit} companies only.")
    else:
        print("Starting historical ingestion. This will take several hours.")
        print("Tip: use --limit 10 for a quick smoke test first.")
    print("Progress is logged to stdout. Press Ctrl+C to abort.")

    run_pipeline(mode="historical", company_limit=args.limit)
    print("Historical ingestion complete.")


if __name__ == "__main__":
    sys.exit(main())
