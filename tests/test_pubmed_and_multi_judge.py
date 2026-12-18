"""Offline tests for NCBI PubMed snapshot fetcher, Multi-LLM Blind Evaluation, Cohen's Kappa, and token telemetry."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from evidence_review.__main__ import review_with_gemini
from evidence_review.contracts import compile_tasks, evaluate, fingerprint
from evidence_review.multi_judge import (
    cohens_kappa,
    deterministic_citation_check,
    evaluate_multi_llm_judges,
    evaluate_single_judge_stability,
)
from evidence_review.pubmed_snapshot import (
    fetch_pubmed_snapshot,
    parse_efetch_xml,
    verify_frozen_snapshot,
)

SAMPLE_XML = b"""<?xml version="1.0"?>
<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation>
      <PMID>11111</PMID>
      <Article>
        <Journal><Title>Test Journal</Title><JournalIssue><PubDate><Year>2025</Year></PubDate></JournalIssue></Journal>
        <ArticleTitle>Drug A Study</ArticleTitle>
        <Abstract>
          <AbstractText Label="RESULTS">Drug A lowered marker Z by 40 percent.</AbstractText>
        </Abstract>
      </Article>
    </MedlineCitation>
  </PubmedArticle>
  <PubmedArticle>
    <MedlineCitation>
      <PMID>22222</PMID>
      <Article>
        <ArticleTitle>Abstractless Letter</ArticleTitle>
      </Article>
    </MedlineCitation>
  </PubmedArticle>
</PubmedArticleSet>
"""


def test_pubmed_snapshot_dedup_cache_rate_limit_missing_and_hash_verify(tmp_path):
    calls = []
    sleeps = []

    def fake_fetch(url: str, timeout: float) -> bytes:
        calls.append(url)
        return SAMPLE_XML

    res1 = fetch_pubmed_snapshot(
        ["22222", "11111", "11111", "33333"],  # duplicate + missing abstract + not found
        cache_dir=tmp_path,
        snapshot_name="snap1",
        batch_size=2,
        min_interval_sec=0.35,
        http_fetch=fake_fetch,
        sleep_fn=sleeps.append,
    )
    prov1 = res1["provenance"]
    assert prov1["n_requested"] == 3
    assert prov1["n_found"] == 1
    assert prov1["n_missing"] == 2
    assert prov1["missing_pmids"] == ["22222", "33333"]
    assert prov1["http_calls"] == 2
    assert len(sleeps) == 1  # rate limit triggered between batch 1 and batch 2

    # Second run hits local cache -> 0 HTTP calls!
    res2 = fetch_pubmed_snapshot(
        ["11111", "22222", "33333"],
        cache_dir=tmp_path,
        snapshot_name="snap1",
        http_fetch=lambda u, t: pytest.fail("Should have used local cache"),
    )
    assert res2["provenance"]["n_from_cache"] == 3
    assert res2["provenance"]["http_calls"] == 0

    verified = verify_frozen_snapshot(Path(res1["abstracts_path"]), Path(res1["provenance_path"]))
    assert verified["verified"] is True

    # Tampering with frozen abstract triggers SHA-256 drift error.
    Path(res1["abstracts_path"]).write_text('{"11111": "Tampered"}', encoding="utf-8")
    with pytest.raises(ValueError, match="mismatch"):
        verify_frozen_snapshot(Path(res1["abstracts_path"]), Path(res1["provenance_path"]))


def test_cohens_kappa_multi_judge_and_single_judge_stability():
    k = cohens_kappa(["SUPPORTED", "UNSUPPORTED", "SUPPORTED", "INDETERMINATE"],
                     ["SUPPORTED", "UNSUPPORTED", "CONTRADICTED", "INDETERMINATE"])
    assert k["status"] == "ok"
    assert k["observed_agreement"] == pytest.approx(0.75)
    assert 0.5 < k["kappa"] < 1.0

    # Degenerate single-class case returns kappa=None instead of ZeroDivisionError.
    deg = cohens_kappa(["SUPPORTED", "SUPPORTED"], ["SUPPORTED", "SUPPORTED"])
    assert deg["kappa"] is None

    packet = {
        "t1": {"pmid": "11", "statement": "Drug A lowered Z."},
        "t2": {"pmid": "22", "statement": "Drug B cured Y."},
        "t3": {"pmid": "33", "statement": "Missing source."},
    }
    abstracts = {
        "11": "Drug A lowered Z in mice.",
        "22": "Drug B was mentioned in background review only.",
    }
    tasks = compile_tasks(packet, abstracts)
    fp1, fp2 = fingerprint(tasks["t1"]), fingerprint(tasks["t2"])

    det = deterministic_citation_check(
        tasks,
        {"t1": "Drug A lowered Z", "t2": "mentioned in background review"},
    )
    assert det["t1"]["quote_matched"] is True and det["t2"]["quote_matched"] is True and det["t3"]["status"] == "NO_ABSTRACT"

    judge_a = evaluate(
        tasks,
        {
            "t1": {"fingerprint": fp1, "decision": {"label": "SUPPORTED", "scope": "DIRECT", "quote": "Drug A lowered Z"}},
            "t2": {"fingerprint": fp2, "decision": {"label": "INDETERMINATE", "scope": "BACKGROUND", "quote": "mentioned in background review"}},
        },
        "gemini/gemini-2.5-flash-lite",
    )
    judge_b = evaluate(
        tasks,
        {
            "t1": {"fingerprint": fp1, "decision": {"label": "SUPPORTED", "scope": "DIRECT", "quote": "Drug A lowered Z"}},
            "t2": {"fingerprint": fp2, "decision": {"label": "UNSUPPORTED", "scope": "BACKGROUND", "quote": "mentioned in background review"}},
        },
        "qwen/Qwen2.5-7B-Instruct",
    )

    multi = evaluate_multi_llm_judges(judge_a, judge_b, deterministic_checks=det)
    assert multi["evaluation_mode"] == "MODEL_ASSISTED_MULTI_LLM_BLIND_EVALUATION"
    assert multi["human_expert_validation"] is False
    assert multi["joint_evidence_coverage"] == pytest.approx(2 / 3, abs=1e-3)
    assert multi["judge_a"]["abstention_rate_within_recorded"] == pytest.approx(0.5)
    assert len(multi["disagreement_queue"]) == 1
    assert multi["disagreement_queue"][0]["task_id"] == "t2"
    # Quote matched verbatim on t2, yet both judges rejected DIRECT SUPPORTED -> flagged!
    assert multi["quote_vs_semantic_divergence_count"] == 1

    # Single-judge stability across 2 repeated runs
    run2 = evaluate(
        tasks,
        {
            "t1": {"fingerprint": fp1, "decision": {"label": "SUPPORTED", "scope": "DIRECT", "quote": "Drug A lowered Z"}},
            "t2": {"fingerprint": fp2, "decision": {"label": "INDETERMINATE", "scope": "BACKGROUND", "quote": "mentioned in background review"}},
        },
        "gemini/gemini-2.5-flash-lite#run2",
    )
    stab = evaluate_single_judge_stability([judge_a, run2])
    assert stab["exact_stability_rate"] == 1.0
    assert stab["run1_vs_run2_label_kappa"]["kappa"] == 1.0


@patch.dict(os.environ, {"GEMINI_API_KEY": "placeholder"})
@patch("google.genai.Client")
def test_gemini_review_records_tokens_latency_failure_rate_and_cost(mock_client):
    tasks = compile_tasks(
        {"t1": {"pmid": "11", "statement": "Item A was blue."}},
        {"11": "We observed blue items."},
    )
    mock_client.return_value.interactions.create.return_value = SimpleNamespace(
        output_text=json.dumps({"label": "SUPPORTED", "quote": "blue items", "scope": "DIRECT"}),
        model_version="gemini-2.5-flash-lite-001",
        usage=SimpleNamespace(input_tokens=120, output_tokens=30),
    )
    rep = review_with_gemini(tasks, "gemini-2.5-flash-lite", 1, max_cost_usd=0.10)
    tel = rep["telemetry"]
    assert rep["human_expert_validation"] is False
    assert tel["returned_model_versions"] == ["gemini-2.5-flash-lite-001"]
    assert tel["calls_made"] == 1
    assert tel["input_tokens"] == 120
    assert tel["output_tokens"] == 30
    assert tel["total_tokens"] == 150
    assert tel["failure_rate"] == 0.0
    assert tel["estimated_cost_usd"] > 0
