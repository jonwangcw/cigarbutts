"""Unit tests for ingestion/xbrl.py using fixture JSON files. No live API calls."""

import json
import pathlib
from decimal import Decimal

import pytest

from ingestion.xbrl import extract_filing_financials

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class TestHappyPath:
    def test_all_concepts_extracted(self) -> None:
        facts = load_fixture("companyfacts_happy.json")
        result = extract_filing_financials(
            facts=facts,
            accn="0001234567-23-000001",
            period_end="2023-06-30",
            form="10-Q",
        )
        assert result is not None
        assert result["current_assets"] == Decimal("5000000")
        assert result["total_liabilities"] == Decimal("2000000")
        assert result["shares_outstanding"] == Decimal("1000000")
        assert result["used_assets_fallback"] is False

    def test_ncav_is_positive(self) -> None:
        facts = load_fixture("companyfacts_happy.json")
        result = extract_filing_financials(
            facts=facts,
            accn="0001234567-23-000001",
            period_end="2023-06-30",
            form="10-Q",
        )
        assert result is not None
        ncav = result["current_assets"] - result["total_liabilities"]
        assert ncav == Decimal("3000000")


class TestFallbackAssets:
    def test_uses_assets_when_assets_current_missing(self) -> None:
        facts = load_fixture("companyfacts_fallback.json")
        result = extract_filing_financials(
            facts=facts,
            accn="0001234567-23-000002",
            period_end="2023-06-30",
            form="10-Q",
        )
        assert result is not None
        assert result["current_assets"] == Decimal("8000000")
        assert result["used_assets_fallback"] is True

    def test_other_concepts_still_extracted(self) -> None:
        facts = load_fixture("companyfacts_fallback.json")
        result = extract_filing_financials(
            facts=facts,
            accn="0001234567-23-000002",
            period_end="2023-06-30",
            form="10-Q",
        )
        assert result is not None
        assert result["total_liabilities"] == Decimal("3000000")
        assert result["shares_outstanding"] == Decimal("2000000")


class TestMissingConcept:
    def test_returns_none_when_assets_missing(self) -> None:
        facts = load_fixture("companyfacts_missing.json")
        result = extract_filing_financials(
            facts=facts,
            accn="0001234567-23-000003",
            period_end="2023-06-30",
            form="10-Q",
            ticker="TEST",
            cik="0001234567",
        )
        assert result is None

    def test_does_not_raise(self) -> None:
        facts = load_fixture("companyfacts_missing.json")
        # Should log a warning and return None gracefully, never raise
        try:
            extract_filing_financials(
                facts=facts,
                accn="0001234567-23-000003",
                period_end="2023-06-30",
                form="10-Q",
            )
        except Exception as e:
            pytest.fail(f"extract_filing_financials raised unexpectedly: {e}")

    def test_empty_facts_returns_none(self) -> None:
        result = extract_filing_financials(
            facts={"facts": {"us-gaap": {}}},
            accn="0000000000-00-000000",
            period_end="2023-06-30",
            form="10-Q",
        )
        assert result is None


class TestAmendmentHandling:
    def test_accn_match_selects_original(self) -> None:
        """When accn is provided, it matches the exact filing, not the amendment."""
        facts = load_fixture("companyfacts_amendment.json")
        result = extract_filing_financials(
            facts=facts,
            accn="0001234567-23-000004",
            period_end="2023-06-30",
            form="10-Q",
        )
        assert result is not None
        assert result["current_assets"] == Decimal("4000000")

    def test_accn_match_selects_amendment(self) -> None:
        """When accn matches the amendment accession, the amendment values are returned."""
        facts = load_fixture("companyfacts_amendment.json")
        result = extract_filing_financials(
            facts=facts,
            accn="0001234567-23-000005",
            period_end="2023-06-30",
            form="10-Q/A",
        )
        assert result is not None
        assert result["current_assets"] == Decimal("4500000")

    def test_no_accn_selects_latest_filed(self) -> None:
        """Without accn, fallback matching picks the entry with the latest filed date."""
        facts = load_fixture("companyfacts_amendment.json")
        # Use the amendment form type to test fallback: two 10-Q/A entries don't exist,
        # but if we pass no accn and form=10-Q, only one candidate exists for that form.
        # For a true amendment test with no accn, use form=10-Q/A which matches the later entry.
        result = extract_filing_financials(
            facts=facts,
            accn=None,
            period_end="2023-06-30",
            form="10-Q/A",
        )
        assert result is not None
        # Amendment values (later filed date wins)
        assert result["current_assets"] == Decimal("4500000")
        assert result["total_liabilities"] == Decimal("1600000")
