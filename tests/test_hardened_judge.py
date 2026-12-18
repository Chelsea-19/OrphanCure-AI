"""Tests for hardened v2 judge evaluator, 10-category failure taxonomy, controlled retry, and merge pipeline."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from evidence_review.contracts import compile_tasks, fingerprint
from evidence_review.hardened_judge import (
    FAILURE_TAXONOMY_CATEGORIES,
    FAILURE_TAXONOMY_GROUPS,
    evaluate_v2_attempt,
    evaluate_v2_multi_judge,
    run_gemini_judge_v2,
    run_v2_judge_with_retry,
)
from scripts.finalize_v2_blind_eval import finalize_v2_blind_eval


def _sample_tasks() -> dict[str, dict[str, str]]:
    return compile_tasks(
        {
            "t1": {"pmid": "11", "statement": "Drug A lowered marker Z."},
            "t2": {"pmid": "22", "statement": "Drug B cured disease Y."},
            "t3": {"pmid": "33", "statement": "Drug C worsened outcome W."},
            "t4": {"pmid": "44", "statement": "Drug D has cell-line activity."},
            "t5": {"pmid": "55", "statement": "Missing abstract claim."},
        },
        {
            "11": "In patients, Drug A lowered marker Z by 40 percent.",
            "22": "This study analyzed plant chlorophyll synthesis in algae.",
            "33": "Drug C significantly improved outcome W and reduced mortality.",
            "44": "Drug D inhibited growth in cultured mouse cells only.",
        },
    )


def test_ten_category_failure_taxonomy_and_unsupported_empty_quote():
    tasks = _sample_tasks()
    assert len(FAILURE_TAXONOMY_CATEGORIES) == 10
    assert set(FAILURE_TAXONOMY_GROUPS.values()) == {
        "technical_failure",
        "semantic_uncertainty",
        "inadequate_evidence",
    }

    # 1. MISSING_ABSTRACT -> inadequate_evidence
    r_miss_ab = evaluate_v2_attempt(tasks["t5"], raw_text="")
    assert r_miss_ab["valid"] is False
    assert r_miss_ab["failure_category"] == "MISSING_ABSTRACT"
    assert r_miss_ab["taxonomy_group"] == "inadequate_evidence"

    # 2. INVALID_JSON -> technical_failure
    r_json = evaluate_v2_attempt(tasks["t1"], raw_text="not json")
    assert r_json["failure_category"] == "INVALID_JSON"
    assert r_json["taxonomy_group"] == "technical_failure"

    # 3. MISSING_QUOTE -> SUPPORTED with empty quote is STILL a technical failure!
    r_miss_q = evaluate_v2_attempt(
        tasks["t1"],
        raw_text=json.dumps({"label": "SUPPORTED", "scope": "DIRECT", "quote": ""}),
    )
    assert r_miss_q["valid"] is False
    assert r_miss_q["failure_category"] == "MISSING_QUOTE"
    assert r_miss_q["taxonomy_group"] == "technical_failure"

    # 4. QUOTE_MISMATCH -> technical_failure
    r_qmis = evaluate_v2_attempt(
        tasks["t1"],
        raw_text=json.dumps({"label": "SUPPORTED", "scope": "DIRECT", "quote": "fabricated quote"}),
    )
    assert r_qmis["failure_category"] == "QUOTE_MISMATCH"
    assert r_qmis["taxonomy_group"] == "technical_failure"

    # 5. INVALID_LABEL -> technical_failure
    r_lbl = evaluate_v2_attempt(
        tasks["t1"],
        raw_text=json.dumps({"label": "MAYBE", "scope": "DIRECT", "quote": "Drug A lowered marker Z"}),
    )
    assert r_lbl["failure_category"] == "INVALID_LABEL"
    assert r_lbl["taxonomy_group"] == "technical_failure"

    # 6. SCOPE_MISMATCH (invalid scope value AND SUPPORTED + NARROWER) -> technical_failure
    r_scp1 = evaluate_v2_attempt(
        tasks["t1"],
        raw_text=json.dumps({"label": "SUPPORTED", "scope": "WIDE", "quote": "Drug A lowered marker Z"}),
    )
    r_scp2 = evaluate_v2_attempt(
        tasks["t1"],
        raw_text=json.dumps({"label": "SUPPORTED", "scope": "NARROWER", "quote": "Drug A lowered marker Z"}),
    )
    assert r_scp1["failure_category"] == "SCOPE_MISMATCH"
    assert r_scp2["failure_category"] == "SCOPE_MISMATCH"
    assert r_scp2["taxonomy_group"] == "technical_failure"

    # 7. EXPLICIT_ABSTENTION (INDETERMINATE) -> valid RECORDED + semantic_uncertainty
    r_abst = evaluate_v2_attempt(
        tasks["t4"],
        raw_text=json.dumps({"label": "INDETERMINATE", "scope": "NARROWER", "quote": "cultured mouse cells only"}),
    )
    assert r_abst["valid"] is True
    assert r_abst["abstention"] is True
    assert r_abst["failure_category"] == "EXPLICIT_ABSTENTION"
    assert r_abst["taxonomy_group"] == "semantic_uncertainty"
    assert r_abst["quote_status"] == "CONTEXTUAL_QUOTE_MATCH"
    assert "cultured mouse cells" not in json.dumps(r_abst)

    # 8. PROVIDER_ERROR -> technical_failure
    r_prov = evaluate_v2_attempt(tasks["t1"], provider_error="ServerError")
    assert r_prov["failure_category"] == "PROVIDER_ERROR"
    assert r_prov["taxonomy_group"] == "technical_failure"

    # 9. TIMEOUT -> technical_failure
    r_to = evaluate_v2_attempt(tasks["t1"], provider_error="TimeoutError")
    assert r_to["failure_category"] == "TIMEOUT"
    assert r_to["taxonomy_group"] == "technical_failure"

    # 10. CONTEXT_TRUNCATION -> technical_failure
    r_trunc = evaluate_v2_attempt(tasks["t1"], raw_text='{"label": "SUPPORTED", "quo', finish_reason="MAX_TOKENS")
    assert r_trunc["failure_category"] == "CONTEXT_TRUNCATION"
    assert r_trunc["taxonomy_group"] == "technical_failure"

    # v2 Key Fix: UNSUPPORTED with empty quote is VALID with quote_status="NO_SUPPORTING_QUOTE"
    r_unsup_empty = evaluate_v2_attempt(
        tasks["t2"],
        raw_text=json.dumps({"label": "UNSUPPORTED", "scope": "UNCLEAR", "quote": ""}),
    )
    assert r_unsup_empty["valid"] is True
    assert r_unsup_empty["status"] == "RECORDED"
    assert r_unsup_empty["label"] == "UNSUPPORTED"
    assert r_unsup_empty["quote_status"] == "NO_SUPPORTING_QUOTE"
    assert r_unsup_empty["span"] is None

    # UNSUPPORTED with verbatim contextual quote is also VALID
    r_unsup_ctx = evaluate_v2_attempt(
        tasks["t2"],
        raw_text=json.dumps({"label": "UNSUPPORTED", "scope": "BACKGROUND", "quote": "plant chlorophyll synthesis"}),
    )
    assert r_unsup_ctx["valid"] is True
    assert r_unsup_ctx["quote_status"] == "CONTEXTUAL_QUOTE_MATCH"
    assert r_unsup_ctx["span"] is not None


def test_controlled_format_repair_retry_preserves_first_pass_metrics():
    tasks = {k: v for k, v in _sample_tasks().items() if k in {"t1", "t2", "t3"}}
    calls_by_pmid: dict[str, int] = {}

    def fake_call(payload: dict[str, str], repair_feedback: str | None) -> dict:
        pmid = payload["pmid"]
        calls_by_pmid[pmid] = calls_by_pmid.get(pmid, 0) + 1
        if pmid == "11":
            # Passes on attempt 1
            return {
                "raw_text": json.dumps({"label": "SUPPORTED", "scope": "DIRECT", "quote": "Drug A lowered marker Z"}),
                "model_version": "gemini-3.5-flash-lite",
                "input_tokens": 100,
                "output_tokens": 25,
                "latency_ms": 120.0,
                "finish_reason": "STOP",
                "error": None,
            }
        if pmid == "22":
            # Fails attempt 1 with QUOTE_MISMATCH, recovers on repair attempt 2 with UNSUPPORTED + ""
            if repair_feedback is None:
                return {
                    "raw_text": json.dumps({"label": "UNSUPPORTED", "scope": "UNCLEAR", "quote": "paraphrased"}),
                    "model_version": "gemini-3.5-flash-lite",
                    "input_tokens": 100,
                    "output_tokens": 25,
                    "latency_ms": 130.0,
                    "finish_reason": "STOP",
                    "error": None,
                }
            return {
                "raw_text": json.dumps({"label": "UNSUPPORTED", "scope": "UNCLEAR", "quote": ""}),
                "model_version": "gemini-3.5-flash-lite",
                "input_tokens": 140,
                "output_tokens": 20,
                "latency_ms": 110.0,
                "finish_reason": "STOP",
                "error": None,
            }
        # pmid == "33": Fails both attempts with MISSING_QUOTE -> remains in remaining_failures
        return {
            "raw_text": json.dumps({"label": "CONTRADICTED", "scope": "DIRECT", "quote": ""}),
            "model_version": "gemini-3.5-flash-lite",
            "input_tokens": 100,
            "output_tokens": 20,
            "latency_ms": 100.0,
            "finish_reason": "STOP",
            "error": None,
        }

    rep = run_v2_judge_with_retry(
        tasks,
        fake_call,
        reviewer="gemini/gemini-3.5-flash-lite",
        requested_model="gemini-3.5-flash-lite",
        max_retries=1,
    )
    s = rep["summary"]
    assert rep["human_expert_validation"] is False
    assert s["first_pass_valid"] == 1
    assert s["first_pass_coverage"] == pytest.approx(1 / 3, abs=1e-4)
    assert s["retry_assisted_valid"] == 2
    assert s["retry_assisted_coverage"] == pytest.approx(2 / 3, abs=1e-4)
    assert s["retry_attempted_count"] == 2
    assert s["retry_recovered_count"] == 1
    assert s["additional_cost_usd"] > 0
    assert s["remaining_failures"]["count"] == 1
    assert s["remaining_failures"]["by_category"] == {"MISSING_QUOTE": 1}
    # First-pass rows must NEVER be overwritten by retry!
    assert rep["first_pass_rows"]["t2"]["valid"] is False
    assert rep["first_pass_rows"]["t2"]["failure_category"] == "QUOTE_MISMATCH"
    assert rep["rows"]["t2"]["valid"] is True
    assert rep["rows"]["t2"]["retry_recovered"] is True


def test_v2_multi_judge_metrics_confusion_and_cluster_bootstrap():
    tasks = {k: v for k, v in _sample_tasks().items() if k != "t5"}

    def make_report(reviewer: str, decisions: dict[str, dict]) -> dict:
        def _call(payload, _repair):
            for tid, t in tasks.items():
                if t["pmid"] == payload["pmid"]:
                    return {
                        "raw_text": json.dumps(decisions[tid]),
                        "model_version": reviewer,
                        "input_tokens": 100,
                        "output_tokens": 20,
                        "latency_ms": 50.0,
                        "finish_reason": "STOP",
                        "error": None,
                    }
            raise AssertionError("Unknown task")

        return run_v2_judge_with_retry(
            tasks, _call, reviewer=reviewer, requested_model=reviewer, max_retries=0
        )

    rep_a = make_report(
        "gemini/judge-a",
        {
            "t1": {"label": "SUPPORTED", "scope": "DIRECT", "quote": "Drug A lowered marker Z"},
            "t2": {"label": "UNSUPPORTED", "scope": "UNCLEAR", "quote": ""},
            "t3": {"label": "CONTRADICTED", "scope": "DIRECT", "quote": "significantly improved outcome W"},
            "t4": {"label": "INDETERMINATE", "scope": "NARROWER", "quote": "cultured mouse cells only"},
        },
    )
    rep_b = make_report(
        "qwen/judge-b",
        {
            "t1": {"label": "SUPPORTED", "scope": "BACKGROUND", "quote": "Drug A lowered marker Z"},
            "t2": {"label": "UNSUPPORTED", "scope": "UNCLEAR", "quote": ""},
            "t3": {"label": "CONTRADICTED", "scope": "DIRECT", "quote": "significantly improved outcome W"},
            "t4": {"label": "UNSUPPORTED", "scope": "NARROWER", "quote": ""},
        },
    )
    cluster_map = {"t1": "pair_1", "t2": "pair_1", "t3": "pair_2", "t4": "pair_2"}
    det = {t: {"status": "QUOTE_MATCHED", "quote_matched": True, "span": [0, 5]} for t in tasks}

    merged = evaluate_v2_multi_judge(
        rep_a, rep_b, deterministic_checks=det, cluster_map=cluster_map, n_boot=200, seed=7
    )
    assert merged["human_expert_validation"] is False
    cmp_rt = merged["retry_assisted_comparison"]
    assert cmp_rt["joint_valid_coverage"] == 1.0
    assert cmp_rt["raw_label_agreement"] == pytest.approx(0.75)
    assert cmp_rt["evidence_scope_agreement"] == pytest.approx(0.75)
    assert cmp_rt["raw_label_scope_agreement"] == pytest.approx(0.5)
    assert cmp_rt["label_cohens_kappa"]["status"] == "ok"
    assert cmp_rt["label_confusion_matrix"]["SUPPORTED"]["SUPPORTED"] == 1
    assert cmp_rt["label_confusion_matrix"]["INDETERMINATE"]["UNSUPPORTED"] == 1
    assert cmp_rt["per_label_agreement"]["UNSUPPORTED"]["specific_agreement"] == pytest.approx(2 / 3, abs=1e-4)
    assert cmp_rt["disagreement_count"] == 2
    assert cmp_rt["label_disagreement_count"] == 1
    assert cmp_rt["scope_only_disagreement_count"] == 1
    boot = merged["cluster_bootstrap_95ci"]
    assert boot["cluster_unit"] == "drug_disease_pair"
    assert boot["n_clusters"] == 2
    assert boot["raw_label_agreement"]["ci_low"] <= boot["raw_label_agreement"]["point"] <= boot["raw_label_agreement"]["ci_high"]


@patch.dict(os.environ, {"GEMINI_API_KEY": "test-placeholder"})
@patch("google.genai.Client")
def test_gemini_v2_uses_response_json_schema_and_logs_telemetry(mock_client):
    tasks = {"t1": _sample_tasks()["t1"]}
    mock_client.return_value.models.generate_content.return_value = SimpleNamespace(
        text=json.dumps({"label": "SUPPORTED", "scope": "DIRECT", "quote": "Drug A lowered marker Z"}),
        model_version="gemini-3.5-flash-lite",
        usage_metadata=SimpleNamespace(prompt_token_count=200, candidates_token_count=40),
        candidates=[SimpleNamespace(finish_reason="STOP")],
    )
    rep = run_gemini_judge_v2(tasks, model="gemini-3.5-flash-lite", min_interval_sec=0.0)
    call_kwargs = mock_client.return_value.models.generate_content.call_args.kwargs
    cfg = call_kwargs["config"]
    assert cfg.response_json_schema is not None
    assert getattr(cfg, "response_schema", None) is None
    assert rep["telemetry"]["requested_model"] == "gemini-3.5-flash-lite"
    assert rep["telemetry"]["returned_model_versions"] == ["gemini-3.5-flash-lite"]
    assert rep["summary"]["first_pass_coverage"] == 1.0
    assert "Drug A lowered" not in json.dumps(rep)


def test_frozen_36_manifest_disjointness_and_finalize_pipeline(tmp_path):
    manifest_path = Path("audit/blind_v2_36_manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["n_tasks"] == 36
    assert manifest["n_pairs"] == 10
    assert manifest["human_expert_validation"] is False
    assert manifest["disjointness_audit"]["strictly_disjoint"] is True
    assert manifest["leakage_audit"]["arm_metadata_in_payload"] is False
    assert manifest["leakage_audit"]["raw_abstracts_in_manifest"] is False

    # Build synthetic redacted Judge A & Judge B matching exact manifest fingerprints and run finalize
    def make_synth(reviewer: str, alt: bool) -> dict:
        rows = {}
        for idx, (tid, meta) in enumerate(sorted(manifest["tasks"].items())):
            lbl = "SUPPORTED" if (idx % 2 == 0) else ("UNSUPPORTED" if not alt or idx % 3 != 0 else "INDETERMINATE")
            scp = "DIRECT" if lbl == "SUPPORTED" else "UNCLEAR"
            rows[tid] = {
                "fingerprint": meta["task_fingerprint"],
                "status": "RECORDED",
                "valid": True,
                "label": lbl,
                "scope": scp,
                "quote_status": "VERBATIM_MATCH" if lbl == "SUPPORTED" else "NO_SUPPORTING_QUOTE",
                "span": [0, 20] if lbl == "SUPPORTED" else None,
                "abstention": lbl == "INDETERMINATE",
                "failure_category": "EXPLICIT_ABSTENTION" if lbl == "INDETERMINATE" else None,
                "taxonomy_group": "semantic_uncertainty" if lbl == "INDETERMINATE" else None,
                "retry_attempted": False,
                "retry_recovered": False,
                "first_pass_failure_category": None,
            }
        from evidence_review.hardened_judge import summarize_v2_rows

        s = summarize_v2_rows(rows)
        return {
            "schema_version": "hardened_judge_report_v2",
            "evaluation_mode": "MODEL_ASSISTED_LLM_JUDGE_V2",
            "human_expert_validation": False,
            "reviewer": reviewer,
            "first_pass_rows": rows,
            "rows": rows,
            "summary": {
                "n_total": 36,
                "first_pass_valid": s["n_valid"],
                "first_pass_coverage": s["valid_coverage"],
                "retry_assisted_valid": s["n_valid"],
                "retry_assisted_coverage": s["valid_coverage"],
                "retry_attempted_count": 0,
                "retry_recovered_count": 0,
                "additional_cost_usd": 0.0,
                "remaining_failures": {"count": 0, "by_category": {}, "task_ids_by_category": {}},
                "first_pass": s,
                "retry_assisted": s,
            },
            "telemetry": {"requested_model": reviewer},
        }

    ja_p = tmp_path / "ja.json"
    jb_p = tmp_path / "jb.json"
    ja_p.write_text(json.dumps(make_synth("gemini/synth", False)), encoding="utf-8")
    jb_p.write_text(json.dumps(make_synth("qwen/synth", True)), encoding="utf-8")

    out_eval = tmp_path / "merged.json"
    out_exp = tmp_path / "explorer.json"
    out_svg1 = tmp_path / "cov.svg"
    out_svg2 = tmp_path / "conf.svg"

    merged = finalize_v2_blind_eval(
        judge_a_path=ja_p,
        judge_b_path=jb_p,
        manifest_path=manifest_path,
        out_eval_path=out_eval,
        out_explorer_path=out_exp,
        out_fig_coverage=out_svg1,
        out_fig_confusion=out_svg2,
        n_boot=100,
        seed=42,
    )
    assert out_eval.exists() and out_exp.exists()
    assert "<svg" in out_svg1.read_text(encoding="utf-8")
    assert "<svg" in out_svg2.read_text(encoding="utf-8")
    assert merged["human_expert_validation"] is False
    assert merged["retry_assisted_comparison"]["n_joint"] == 36
