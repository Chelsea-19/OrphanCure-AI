"""Tests for strict GeminiProvider telemetry (no silent fallback) and pair-clustered held-out statistics."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.config.settings import Settings, assess_model_lifecycle
from app.evaluation.heldout_stats import (
    pair_clustered_bootstrap,
    summarize_frozen_50_with_clustered_ci,
    summarize_heldout_review,
)
from app.services.llm_provider import GeminiProvider


def test_model_lifecycle_assessment_flags_historical_models():
    info = assess_model_lifecycle("models/gemini-2.5-flash-lite")
    assert info["model"] == "gemini-2.5-flash-lite"
    assert info["lifecycle_status"] == "historical_access_restrictions_verify_account"
    assert info["silent_substitution_allowed"] == "false"

    old = assess_model_lifecycle("gemini-1.5-flash")
    assert old["lifecycle_status"] == "deprecated"


@patch("app.services.llm_provider.genai.Client")
def test_provider_forbids_silent_fallback_and_records_version_and_failures(mock_client):
    settings = Settings(
        gemini_api_key="fake-key",
        default_model="gemini-3.5-flash-lite",
        fallback_model="gemini-2.5-flash",
        allow_fallback_model=False,
        llm_timeout_seconds=15.0,
        llm_max_calls=3,
        llm_max_cost_usd=0.01,
        llm_estimated_cost_per_call_usd=0.004,
    )
    provider = GeminiProvider(settings)
    gen = mock_client.return_value.models.generate_content

    # 1. Valid JSON records actual returned model_version.
    gen.return_value = SimpleNamespace(text='{"ok": true}', model_version="gemini-3.5-flash-lite-001")
    out = provider.generate("sys", "usr", json_mode=True)
    assert out == {"ok": True}
    assert gen.call_count == 1
    assert gen.call_args.kwargs["model"] == "gemini-3.5-flash-lite"

    # 2. Invalid/duplicate JSON fails WITHOUT silently calling fallback_model!
    gen.return_value = SimpleNamespace(text='{"a":1,"a":2}', model_version="gemini-3.5-flash-lite-001")
    bad = provider.generate("sys", "usr", json_mode=True)
    assert "error" in bad and bad["failure_category"] == "json_decode_error"
    assert gen.call_count == 2  # No silent retry with fallback model!

    # 3. Budget cap (2 calls = 0.008; 3rd call would be 0.012 > 0.01) blocks before calling SDK.
    blocked = provider.generate("sys", "usr")
    assert blocked["failure_category"] == "budget_exceeded"
    assert gen.call_count == 2

    # 4. Explicit fallback when allow_fallback_model=False is rejected.
    fb_rejected = provider.generate("sys", "usr", use_fallback=True)
    assert fb_rejected["failure_category"] == "fallback_disallowed"

    summary = provider.telemetry_summary()
    assert summary["returned_model_versions"] == ["gemini-3.5-flash-lite-001"]
    assert summary["fallback_calls"] == 1  # recorded as disallowed attempt
    assert summary["failure_counts"]["json_decode_error"] == 1
    assert summary["failure_counts"]["budget_exceeded"] == 1
    assert summary["failure_counts"]["fallback_disallowed"] == 1


@patch("app.services.llm_provider.genai.Client")
def test_provider_timeout_attribution(mock_client):
    provider = GeminiProvider(Settings(gemini_api_key="fake", llm_max_calls=5))
    mock_client.return_value.models.generate_content.side_effect = TimeoutError("timed out")
    out = provider.generate("sys", "usr")
    assert out["failure_category"] == "timeout"
    assert mock_client.return_value.models.generate_content.call_count == 1


def test_heldout_review_separates_quote_match_from_support_and_tracks_edge_cases():
    synthetic_pairs = [
        {
            "pair_id": "p1",
            "complete": True,
            "abstained": False,
            "claims": [
                {"quote_matched": True, "recorded": True, "supported": True, "disagreed": False},
                {"quote_matched": True, "recorded": True, "supported": False, "disagreed": True},
            ],
        },
        {
            "pair_id": "p2",
            "complete": True,
            "abstained": False,
            "claims": [
                {"quote_matched": True, "recorded": False, "supported": None, "disagreed": False},
            ],
        },
        {"pair_id": "p3", "complete": True, "abstained": True, "claims": []},
        {"pair_id": "p4", "complete": False, "abstained": False, "claims": []},
    ]
    report = summarize_heldout_review(synthetic_pairs, n_boot=200, seed=11)
    assert report["n_pairs"] == 4
    assert report["n_claims"] == 3
    assert report["incomplete_runs"] == 1
    assert report["abstentions"] == 1
    assert report["zero_claim_pairs"] == 1
    # Quote match is 3/3 = 1.0, while reviewer support is 1/2 = 0.5 and coverage is 2/3 = 0.6667.
    assert report["secondary_metrics"]["quote_match_rate"]["point"] == pytest.approx(1.0)
    assert report["primary_metrics"]["judgment_coverage"]["point"] == pytest.approx(2 / 3, abs=1e-3)
    assert report["primary_metrics"]["reviewer_supported_rate"]["point"] == pytest.approx(0.5)
    assert report["secondary_metrics"]["disagreement_rate"]["point"] == pytest.approx(0.5)


def test_frozen_50_pair_clustered_bootstrap_matches_real_snapshot():
    stats = summarize_frozen_50_with_clustered_ci(n_boot=300, seed=42)
    assert stats["n_pairs_total"] == 50
    assert stats["n_pairs_joint_complete"] == 41
    delta = stats["paired_accuracy_delta_full_minus_bypass"]
    assert delta["point"] == pytest.approx(1 / 41, abs=1e-3)
    assert delta["ci_low"] <= delta["point"] <= delta["ci_high"]
    full_f1 = stats["arms"]["full"]["proxy_f1_all_completed"]
    assert full_f1["point"] == pytest.approx(0.5333, abs=1e-3)
    assert full_f1["ci_low"] < full_f1["ci_high"]
