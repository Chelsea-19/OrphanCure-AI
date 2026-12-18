"""Tests for same-draft controlled ablation, separate retry experiments, blinded packets, and disagreement queues."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.evaluation.controlled_ablation import (
    assert_separate_experiments,
    build_blinded_review_packet,
    build_disagreement_queue,
    run_end_to_end_retry_experiment,
    run_same_draft_citation_ablation,
)
from app.evaluation.replay import ROOT, load
from app.models.claims import Claim, ClaimEvidenceBundle
from app.models.evidence import Paper, PaperEvidence
from app.models.state import UnifiedRunState
from evidence_review.contracts import compile_tasks, evaluate, fingerprint, validate_verified_report


def _frozen_state() -> UnifiedRunState:
    state = UnifiedRunState()
    state.papers = [
        Paper(
            pmid="111",
            title="Synthetic study",
            abstract="Compound A lowered biomarker Z by 40 percent in murine cohort models.",
        )
    ]
    state.draft_claims = [
        Claim(
            claim_id="C1",
            statement="Compound A lowered biomarker Z.",
            confidence_numeric=0.8,
            provenance=ClaimEvidenceBundle(
                paper_evidence=[
                    PaperEvidence(
                        pmid="111",
                        evidence_snippet="Compound A lowered biomarker Z by 40 percent",
                    )
                ]
            ),
        ),
        Claim(
            claim_id="C2",
            statement="Compound A cured human disease.",
            confidence_numeric=0.6,
            provenance=ClaimEvidenceBundle(
                paper_evidence=[
                    PaperEvidence(
                        pmid="999",
                        evidence_snippet="Not in retrieved snapshot",
                    )
                ]
            ),
        ),
    ]
    return state


def test_same_draft_citation_ablation_shares_frozen_input_and_never_marks_skipped_unsupported():
    result = run_same_draft_citation_ablation(
        _frozen_state(),
        pair_id="synthetic_pair_001",
        config_snapshot={"model": "fixture", "temperature": 0.0},
    )
    assert result["experiment_type"] == "same_draft_citation_ablation"
    manifest = result["manifest"]
    assert (
        manifest["arms"]["citation_check_on"]["input_sha256"]
        == manifest["arms"]["citation_check_off"]["input_sha256"]
        == result["input_sha256"]
    )
    on_arm = result["arms"]["citation_check_on"]
    off_arm = result["arms"]["citation_check_off"]
    assert on_arm["trace_statuses"] == {"VERIFIED": 1, "UNVERIFIED": 1}
    assert off_arm["trace_statuses"] == {"SKIPPED": 2}
    # Skipping verification must NOT convert claims into unsupported claims.
    assert off_arm["metrics"]["unsupported_claim_rate"] is None
    assert off_arm["metrics"]["citation_verified_rate"] is None


def test_end_to_end_retry_experiment_stays_separate_from_same_draft_ablation():
    ablation = run_same_draft_citation_ablation(_frozen_state(), pair_id="p1")

    def fake_step(attempt: int, verify_citations: bool):
        if attempt == 0:
            return {"gate_decision": "rerun", "raw_output": {"draft": 0}}
        return {"gate_decision": "abstain", "raw_output": {"draft": 1}, "abstained": True}

    e2e = run_end_to_end_retry_experiment(
        pair_id="p1",
        verify_citations=True,
        max_reruns=2,
        step_fn=fake_step,
    )
    assert e2e["experiment_type"] == "end_to_end_retry"
    assert e2e["retries_used"] == 1
    assert e2e["abstained"] is True
    assert len(e2e["attempts"]) == 2
    with pytest.raises(ValueError, match="Cannot combine distinct experiment types"):
        assert_separate_experiments(ablation, e2e)


def test_blinded_packet_excludes_pilot_and_strips_arm_metadata():
    pairs, manifest = load()
    assert len(manifest) == 102
    pilot_ids = set(json.loads((ROOT / "audit/pilot.json").read_text(encoding="utf-8")).keys())
    packet, key_map = build_blinded_review_packet(
        pairs,
        sample_seed=17,
        max_pairs=5,
        exclude_task_ids=pilot_ids,
    )
    assert len(packet) == 10  # 5 pairs x 2 arms
    assert packet.keys() == key_map.keys()
    assert not (set(packet) & pilot_ids)
    for task_id, entry in packet.items():
        assert set(entry) == {"pmid", "statement"}
        assert entry["pmid"].isdigit()
        assert entry["statement"].strip()
    assert {v["arm"] for v in key_map.values()} == {"full", "no_verifier"}


def test_disagreement_queue_and_verified_report_cli_comparison(tmp_path):
    packet = {
        "t1": {"pmid": "11", "statement": "Drug A lowered biomarker Z."},
        "t2": {"pmid": "22", "statement": "Drug B lacked abstract."},
    }
    tasks = compile_tasks(packet, {"11": "Drug A lowered biomarker Z in mice."})
    fp = fingerprint(tasks["t1"])
    human = evaluate(
        tasks,
        {"t1": {"fingerprint": fp, "decision": {"label": "SUPPORTED", "scope": "DIRECT", "quote": "lowered biomarker Z"}}},
        "human/reviewer_1",
    )
    model = evaluate(
        tasks,
        {"t1": {"fingerprint": fp, "decision": {"label": "SUPPORTED", "scope": "BACKGROUND", "quote": "lowered biomarker Z"}}},
        "gemini/fixture",
    )
    queue = build_disagreement_queue(human, model)
    assert queue["comparison"]["n_joint"] == 1
    assert queue["comparison"]["label_scope_agreement"] == 0.0
    assert len(queue["disagreement_queue"]) == 1
    assert queue["disagreement_queue"][0]["adjudication_status"] == "PENDING"
    assert len(queue["unpaired_queue"]) == 1
    assert queue["unpaired_queue"][0]["status_a"] == "NO_ABSTRACT"

    # CLI --compare-reports compares verified redacted reports without masquerading as raw human answers.
    p_a = tmp_path / "human_report.json"
    p_b = tmp_path / "model_report.json"
    p_a.write_text(json.dumps(human), encoding="utf-8")
    p_b.write_text(json.dumps(model), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "evidence_review", "--compare-reports", str(p_a), str(p_b)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    cli_out = json.loads(proc.stdout)
    assert cli_out["comparison"]["disagreement_ids"] == ["t1"]
    assert "lowered biomarker Z" not in proc.stdout

    # Rejects malformed reports trying to masquerade as verified reports.
    with pytest.raises(ValueError):
        validate_verified_report({"reviewer": "fake", "answers": {}})
