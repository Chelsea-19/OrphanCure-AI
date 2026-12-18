"""Model-assisted Multi-LLM Blind Evaluation (Judge A: Gemini, Judge B: Qwen) + Deterministic Citation Check.

IMPORTANT: Outputs from this module are strictly MODEL-ASSISTED evaluations and MUST NOT
be presented as independent human expert validation.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
from typing import Any, Sequence

from .contracts import compare, parse_json, validate_verified_report

EVALUATION_MODE_LABEL = "MODEL_ASSISTED_MULTI_LLM_BLIND_EVALUATION"
DISCLAIMER = (
    "Model-assisted evaluation using independent LLMs (e.g., Gemini + open-source Qwen) "
    "paired with deterministic quote verification. This is NOT human expert validation."
)


def deterministic_citation_check(
    tasks: dict[str, dict[str, Any]],
    snippets_by_task: dict[str, str],
) -> dict[str, dict[str, Any]]:
    """Verify exact verbatim quote presence in the frozen abstract independently of semantic support."""
    results: dict[str, dict[str, Any]] = {}
    for task_id, payload in tasks.items():
        abstract = str(payload.get("abstract") or "")
        snippet = str(snippets_by_task.get(task_id) or "").strip()
        if not abstract.strip():
            results[task_id] = {"status": "NO_ABSTRACT", "quote_matched": False, "span": None}
        elif not snippet:
            results[task_id] = {"status": "NO_SNIPPET", "quote_matched": False, "span": None}
        elif snippet in abstract:
            start = abstract.index(snippet)
            results[task_id] = {
                "status": "QUOTE_MATCHED",
                "quote_matched": True,
                "span": [start, start + len(snippet)],
            }
        else:
            results[task_id] = {"status": "QUOTE_MISMATCH", "quote_matched": False, "span": None}
    return results


def cohens_kappa(labels_a: Sequence[Any], labels_b: Sequence[Any]) -> dict[str, Any]:
    """Compute exact Cohen's Kappa with safe handling for empty or single-class degenerate cases."""
    if len(labels_a) != len(labels_b):
        raise ValueError("Label sequences must have identical length")
    n = len(labels_a)
    if n == 0:
        return {
            "n_joint": 0,
            "observed_agreement": None,
            "expected_agreement": None,
            "kappa": None,
            "status": "insufficient_joint_samples",
        }
    p_o = sum(1 for a, b in zip(labels_a, labels_b) if a == b) / n
    counts_a = Counter(labels_a)
    counts_b = Counter(labels_b)
    categories = set(counts_a) | set(counts_b)
    p_e = sum((counts_a[c] / n) * (counts_b[c] / n) for c in categories)
    if abs(1.0 - p_e) < 1e-12:
        return {
            "n_joint": n,
            "observed_agreement": round(p_o, 4),
            "expected_agreement": round(p_e, 4),
            "kappa": None,
            "status": "degenerate_single_category_expected_agreement_1",
        }
    kappa = (p_o - p_e) / (1.0 - p_e)
    return {
        "n_joint": n,
        "observed_agreement": round(p_o, 4),
        "expected_agreement": round(p_e, 4),
        "kappa": round(kappa, 4),
        "status": "ok",
    }


def summarize_single_judge(report: dict[str, Any]) -> dict[str, Any]:
    """Compute Evidence Coverage, Abstention Rate, label/scope counts, and failure breakdown for one judge."""
    validate_verified_report(report)
    rows = report["rows"]
    n_total = len(rows)
    recorded = [r for r in rows.values() if r["status"] == "RECORDED"]
    n_recorded = len(recorded)
    n_indeterminate = sum(1 for r in recorded if r["label"] == "INDETERMINATE")
    n_supported = sum(1 for r in recorded if r["label"] == "SUPPORTED")
    n_unrecorded = n_total - n_recorded
    return {
        "judge": report["reviewer"],
        "n_total": n_total,
        "n_recorded": n_recorded,
        "n_unrecorded": n_unrecorded,
        "evidence_coverage": round(n_recorded / n_total, 4) if n_total else None,
        "abstention_rate_within_recorded": round(n_indeterminate / n_recorded, 4) if n_recorded else None,
        "overall_non_definitive_rate": (
            round((n_indeterminate + n_unrecorded) / n_total, 4) if n_total else None
        ),
        "supported_rate_within_recorded": round(n_supported / n_recorded, 4) if n_recorded else None,
        "statuses": dict(Counter(r["status"] for r in rows.values())),
        "labels": dict(Counter(r["label"] for r in recorded)),
        "scopes": dict(Counter(r["scope"] for r in recorded)),
    }


def evaluate_multi_llm_judges(
    report_a: dict[str, Any],
    report_b: dict[str, Any],
    *,
    deterministic_checks: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compare two independent LLM judges (e.g., Gemini vs Qwen) with Cohen's Kappa and disagreement queue."""
    validate_verified_report(report_a)
    validate_verified_report(report_b)
    base_cmp = compare(report_a, report_b)

    joint_ids = [
        tid
        for tid in sorted(report_a["rows"])
        if report_a["rows"][tid]["status"] == "RECORDED"
        and report_b["rows"][tid]["status"] == "RECORDED"
    ]
    labels_a = [report_a["rows"][tid]["label"] for tid in joint_ids]
    labels_b = [report_b["rows"][tid]["label"] for tid in joint_ids]
    pairs_a = [(report_a["rows"][tid]["label"], report_a["rows"][tid]["scope"]) for tid in joint_ids]
    pairs_b = [(report_b["rows"][tid]["label"], report_b["rows"][tid]["scope"]) for tid in joint_ids]

    disagreement_queue = []
    for tid in base_cmp["disagreement_ids"]:
        left = report_a["rows"][tid]
        right = report_b["rows"][tid]
        entry = {
            "task_id": tid,
            "fingerprint": left["fingerprint"],
            "judge_a": {"id": report_a["reviewer"], "label": left["label"], "scope": left["scope"], "span": left.get("span")},
            "judge_b": {"id": report_b["reviewer"], "label": right["label"], "scope": right["scope"], "span": right.get("span")},
            "label_disagreed": left["label"] != right["label"],
            "scope_disagreed": left["scope"] != right["scope"],
            "spot_check_status": "PENDING",
        }
        if deterministic_checks and tid in deterministic_checks:
            entry["deterministic_citation"] = deterministic_checks[tid]
        disagreement_queue.append(entry)

    quote_vs_semantic_divergence = []
    if deterministic_checks:
        for tid, det in sorted(deterministic_checks.items()):
            if not det.get("quote_matched"):
                continue
            ra = report_a["rows"].get(tid, {})
            rb = report_b["rows"].get(tid, {})
            a_non_support = ra.get("status") == "RECORDED" and (ra.get("label") != "SUPPORTED" or ra.get("scope") != "DIRECT")
            b_non_support = rb.get("status") == "RECORDED" and (rb.get("label") != "SUPPORTED" or rb.get("scope") != "DIRECT")
            if a_non_support or b_non_support:
                quote_vs_semantic_divergence.append(
                    {
                        "task_id": tid,
                        "quote_matched": True,
                        "judge_a": {"label": ra.get("label"), "scope": ra.get("scope")},
                        "judge_b": {"label": rb.get("label"), "scope": rb.get("scope")},
                    }
                )

    return {
        "evaluation_mode": EVALUATION_MODE_LABEL,
        "human_expert_validation": False,
        "disclaimer": DISCLAIMER,
        "judge_a": summarize_single_judge(report_a),
        "judge_b": summarize_single_judge(report_b),
        "joint_evidence_coverage": (
            round(len(joint_ids) / base_cmp["n_total"], 4) if base_cmp["n_total"] else None
        ),
        "comparison": base_cmp,
        "label_cohens_kappa": cohens_kappa(labels_a, labels_b),
        "label_scope_cohens_kappa": cohens_kappa(pairs_a, pairs_b),
        "quote_vs_semantic_divergence_count": len(quote_vs_semantic_divergence),
        "quote_vs_semantic_divergence": quote_vs_semantic_divergence,
        "disagreement_queue": disagreement_queue,
    }


def evaluate_single_judge_stability(run_reports: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Measure test-retest stability of one LLM judge across >=2 independent runs on identical inputs."""
    if len(run_reports) < 2:
        raise ValueError("Need at least 2 repeated runs to evaluate single-judge stability")
    for rep in run_reports:
        validate_verified_report(rep)
    base_keys = set(run_reports[0]["rows"].keys())
    for rep in run_reports[1:]:
        if set(rep["rows"].keys()) != base_keys:
            raise ValueError("All stability runs must cover the exact same task IDs")
        for tid in base_keys:
            if rep["rows"][tid]["fingerprint"] != run_reports[0]["rows"][tid]["fingerprint"]:
                raise ValueError(f"Input fingerprint drift on task {tid}")

    # Pairwise stability between consecutive runs + full-consensus rate across all runs.
    first, second = run_reports[0], run_reports[1]
    joint_ids = [
        tid
        for tid in sorted(base_keys)
        if first["rows"][tid]["status"] == "RECORDED" and second["rows"][tid]["status"] == "RECORDED"
    ]
    label_kappa = cohens_kappa(
        [first["rows"][tid]["label"] for tid in joint_ids],
        [second["rows"][tid]["label"] for tid in joint_ids],
    )
    pair_kappa = cohens_kappa(
        [(first["rows"][tid]["label"], first["rows"][tid]["scope"]) for tid in joint_ids],
        [(second["rows"][tid]["label"], second["rows"][tid]["scope"]) for tid in joint_ids],
    )

    unstable_ids = []
    fully_recorded_all_runs = 0
    for tid in sorted(base_keys):
        outcomes = [
            (r["rows"][tid]["status"], r["rows"][tid].get("label"), r["rows"][tid].get("scope"))
            for r in run_reports
        ]
        if all(o[0] == "RECORDED" for o in outcomes):
            fully_recorded_all_runs += 1
        if len(set(outcomes)) > 1:
            unstable_ids.append(tid)

    n_total = len(base_keys)
    return {
        "evaluation_mode": "MODEL_ASSISTED_SINGLE_JUDGE_STABILITY",
        "human_expert_validation": False,
        "disclaimer": DISCLAIMER,
        "n_runs": len(run_reports),
        "n_tasks": n_total,
        "fully_recorded_across_all_runs": fully_recorded_all_runs,
        "exact_stability_rate": round(1.0 - len(unstable_ids) / n_total, 4) if n_total else None,
        "unstable_task_ids": unstable_ids,
        "run1_vs_run2_label_kappa": label_kappa,
        "run1_vs_run2_label_scope_kappa": pair_kappa,
        "per_run_summaries": [summarize_single_judge(r) for r in run_reports],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--judge-a", type=Path, help="Verified report JSON from Judge A (e.g., Gemini)")
    parser.add_argument("--judge-b", type=Path, help="Verified report JSON from Judge B (e.g., Qwen on Colab)")
    parser.add_argument("--stability-runs", type=Path, nargs="+", help="Two or more repeated runs from one judge")
    parser.add_argument("--out", type=Path, help="Optional path to save the output JSON")
    args = parser.parse_args()

    if args.stability_runs:
        reports = [parse_json(p.read_text(encoding="utf-8-sig")) for p in args.stability_runs]
        result = evaluate_single_judge_stability(reports)
    elif args.judge_a and args.judge_b:
        rep_a = parse_json(args.judge_a.read_text(encoding="utf-8-sig"))
        rep_b = parse_json(args.judge_b.read_text(encoding="utf-8-sig"))
        result = evaluate_multi_llm_judges(rep_a, rep_b)
    else:
        parser.error("Provide either (--judge-a and --judge-b) or --stability-runs")

    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
