"""Merge hardened v2 Judge A (Gemini) + Judge B (Qwen) + deterministic citation check.

Produces:
1. `audit/multi_llm_blind_eval_v2_36.json` (redacted full v2 evaluation artifact with
   first-pass & retry-assisted metrics, 10-category failure taxonomy, 4x4 confusion
   matrix, per-label specific agreement, disagreement queue, and pair-clustered 95% CIs).
2. `docs/figures/v2_judge_coverage_and_failures.svg` (pure-Python SVG chart: v1 vs v2
   coverage & failure taxonomy).
3. `docs/figures/v2_judge_agreement_confusion.svg` (pure-Python SVG chart: 4x4 confusion
   matrix & cluster-bootstrap 95% CIs).
4. `audit/v2_blind_eval_explorer.json` (standalone redacted Explorer data — leaves
   `showcase/{index.html,style.css,app.js}` and `scripts.build_audit` hash untouched).

IMPORTANT: Outputs are strictly MODEL-ASSISTED (`human_expert_validation: false`).
"""

from __future__ import annotations

import argparse
from html import escape
import json
from pathlib import Path
from typing import Any

from evidence_review.hardened_judge import (
    FAILURE_TAXONOMY_CATEGORIES,
    LABELS,
    evaluate_v2_multi_judge,
    validate_v2_judge_report,
)


def _fmt_pct(val: float | None) -> str:
    if val is None:
        return "N/A"
    return f"{val * 100:.1f}%"


def _fmt_num(val: float | None, digits: int = 3) -> str:
    if val is None:
        return "null"
    return f"{val:.{digits}f}"


def _build_post_hoc_arm_summary(
    report_a: dict[str, Any],
    report_b: dict[str, Any],
    key_map: dict[str, dict[str, Any]],
    deterministic: dict[str, dict[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    arms: dict[str, dict[str, Any]] = {}
    for arm in ("full", "no_verifier"):
        tids = [tid for tid, meta in sorted(key_map.items()) if meta.get("arm") == arm]
        a_rows = [report_a["rows"][t] for t in tids]
        b_rows = [report_b["rows"][t] for t in tids]
        arms[arm] = {
            "n": len(tids),
            "det_quote_matched": (
                sum(1 for t in tids if deterministic and deterministic.get(t, {}).get("quote_matched"))
                if deterministic
                else None
            ),
            "judge_a_valid": sum(1 for r in a_rows if r["valid"]),
            "judge_b_valid": sum(1 for r in b_rows if r["valid"]),
            "joint_valid": sum(1 for ra, rb in zip(a_rows, b_rows) if ra["valid"] and rb["valid"]),
            "both_supported": sum(
                1 for ra, rb in zip(a_rows, b_rows) if ra.get("label") == "SUPPORTED" and rb.get("label") == "SUPPORTED"
            ),
            "both_direct_supported": sum(
                1
                for ra, rb in zip(a_rows, b_rows)
                if (ra.get("label"), ra.get("scope")) == ("SUPPORTED", "DIRECT")
                and (rb.get("label"), rb.get("scope")) == ("SUPPORTED", "DIRECT")
            ),
            "both_unsupported": sum(
                1
                for ra, rb in zip(a_rows, b_rows)
                if ra.get("label") == "UNSUPPORTED" and rb.get("label") == "UNSUPPORTED"
            ),
        }
    return arms


def render_coverage_and_failures_svg(
    merged: dict[str, Any],
    v1_eval: dict[str, Any] | None = None,
) -> str:
    """Render a clean pure-Python SVG comparing coverage (v1 vs v2 pass-1 & retry) and failures."""
    ja = merged["judge_a"]["summary"]
    jb = merged["judge_b"]["summary"]
    fp_cmp = merged["first_pass_comparison"]
    rt_cmp = merged["retry_assisted_comparison"]

    bars: list[tuple[str, float, str]] = []
    if v1_eval:
        bars.extend(
            [
                ("v1 Gemini (n=24)", float(v1_eval["judge_a"].get("evidence_coverage") or 0.0), "#94a3b8"),
                ("v1 Qwen (n=24)", float(v1_eval["judge_b"].get("evidence_coverage") or 0.0), "#94a3b8"),
                ("v1 Joint (n=24)", float(v1_eval.get("joint_evidence_coverage") or 0.0), "#64748b"),
            ]
        )
    bars.extend(
        [
            ("v2 Gemini Pass-1", float(ja.get("first_pass_coverage") or 0.0), "#0ea5e9"),
            ("v2 Gemini +Retry", float(ja.get("retry_assisted_coverage") or 0.0), "#0284c7"),
            ("v2 Qwen Pass-1", float(jb.get("first_pass_coverage") or 0.0), "#10b981"),
            ("v2 Qwen +Retry", float(jb.get("retry_assisted_coverage") or 0.0), "#059669"),
            ("v2 Joint Pass-1", float(fp_cmp.get("joint_valid_coverage") or 0.0), "#f59e0b"),
            ("v2 Joint +Retry", float(rt_cmp.get("joint_valid_coverage") or 0.0), "#d97706"),
        ]
    )

    width, height = 980, 520
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<style>text{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;fill:#0f172a;}</style>',
        '<text x="28" y="34" font-size="18" font-weight="700">OrphanCure v2 Blind Evaluation: Valid Coverage &amp; 10-Category Failure Taxonomy</text>',
        '<text x="28" y="54" font-size="12" fill="#475569">MODEL-ASSISTED EVALUATION (human_expert_validation: false) · First-pass failures are always reported separately from max-1 format-repair retry.</text>',
        '<text x="28" y="84" font-size="14" font-weight="600">Valid Judgment Coverage (0%–100%)</text>',
    ]

    bar_x = 185
    max_bar_w = 290
    y0 = 98
    row_h = 34
    for idx, (label, val, color) in enumerate(bars):
        y = y0 + idx * row_h
        w = max(2.0, min(1.0, val) * max_bar_w)
        lines.append(f'<text x="{bar_x - 10}" y="{y + 17}" font-size="12" text-anchor="end">{escape(label)}</text>')
        lines.append(f'<rect x="{bar_x}" y="{y + 4}" width="{max_bar_w}" height="18" rx="3" fill="#f1f5f9"/>')
        lines.append(f'<rect x="{bar_x}" y="{y + 4}" width="{w:.1f}" height="18" rx="3" fill="{color}"/>')
        lines.append(f'<text x="{bar_x + max_bar_w + 8}" y="{y + 17}" font-size="12" font-weight="600">{_fmt_pct(val)}</text>')

    # Right panel: 10-category failure taxonomy table (First-pass / Retry-assisted for A & B)
    rx = 555
    lines.append(f'<text x="{rx}" y="84" font-size="14" font-weight="600">10-Category Failure Taxonomy (Pass-1 → +Retry)</text>')
    lines.append(f'<text x="{rx}" y="106" font-size="11" font-weight="700" fill="#475569">Category</text>')
    lines.append(f'<text x="{rx + 210}" y="106" font-size="11" font-weight="700" fill="#0284c7">Gemini</text>')
    lines.append(f'<text x="{rx + 300}" y="106" font-size="11" font-weight="700" fill="#059669">Qwen</text>')
    lines.append(f'<line x1="{rx}" y1="112" x2="{width - 24}" y2="112" stroke="#cbd5e1"/>')

    ja_fp = ja["first_pass"]["failure_taxonomy_counts"]
    ja_rt = ja["retry_assisted"]["failure_taxonomy_counts"]
    jb_fp = jb["first_pass"]["failure_taxonomy_counts"]
    jb_rt = jb["retry_assisted"]["failure_taxonomy_counts"]

    for idx, cat in enumerate(FAILURE_TAXONOMY_CATEGORIES):
        y = 132 + idx * 29
        bg = "#f8fafc" if idx % 2 == 0 else "#ffffff"
        lines.append(f'<rect x="{rx - 4}" y="{y - 16}" width="405" height="24" fill="{bg}"/>')
        lines.append(f'<text x="{rx}" y="{y}" font-size="11">{escape(cat)}</text>')
        lines.append(f'<text x="{rx + 210}" y="{y}" font-size="11">{ja_fp.get(cat, 0)} → {ja_rt.get(cat, 0)}</text>')
        lines.append(f'<text x="{rx + 300}" y="{y}" font-size="11">{jb_fp.get(cat, 0)} → {jb_rt.get(cat, 0)}</text>')

    # Footer cost & retry summary
    fy = 448
    lines.append(f'<rect x="28" y="{fy}" width="{width - 56}" height="52" rx="6" fill="#f8fafc" stroke="#e2e8f0"/>')
    lines.append(
        f'<text x="42" y="{fy + 21}" font-size="12" font-weight="600">'
        f'Gemini retry: {ja["retry_attempted_count"]} attempted, {ja["retry_recovered_count"]} recovered, '
        f'+${ja["additional_cost_usd"]:.6f} · '
        f'Qwen retry: {jb["retry_attempted_count"]} attempted, {jb["retry_recovered_count"]} recovered, '
        f'+${jb["additional_cost_usd"]:.6f}</text>'
    )
    lines.append(
        f'<text x="42" y="{fy + 40}" font-size="11" fill="#475569">'
        f'Joint valid coverage: {_fmt_pct(fp_cmp["joint_valid_coverage"])} first-pass → '
        f'{_fmt_pct(rt_cmp["joint_valid_coverage"])} retry-assisted '
        f'(n={rt_cmp["n_joint"]}/{rt_cmp["n_total"]}).</text>'
    )
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def render_agreement_confusion_svg(merged: dict[str, Any]) -> str:
    """Render pure-Python SVG with 4x4 label confusion matrix and cluster-bootstrap 95% CIs."""
    rt_cmp = merged["retry_assisted_comparison"]
    boot = merged["cluster_bootstrap_95ci"]
    cm = rt_cmp["label_confusion_matrix"]

    width, height = 980, 480
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<style>text{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;fill:#0f172a;}</style>',
        '<text x="28" y="34" font-size="18" font-weight="700">OrphanCure v2 Dual-Judge Agreement &amp; 4×4 Label Confusion Matrix</text>',
        '<text x="28" y="54" font-size="12" fill="#475569">MODEL-ASSISTED EVALUATION (human_expert_validation: false) · Rows = Judge A (Gemini), Columns = Judge B (Qwen).</text>',
    ]

    # Left: 4x4 confusion matrix
    mx, my, cell = 155, 118, 76
    max_val = max(1, *(cm[la][lb] for la in LABELS for lb in LABELS))
    short = {"SUPPORTED": "SUPP", "UNSUPPORTED": "UNSUP", "CONTRADICTED": "CONTR", "INDETERMINATE": "INDET"}
    lines.append(f'<text x="{mx + 2 * cell}" y="86" font-size="13" font-weight="600" text-anchor="middle">Judge B (Qwen) Label</text>')
    for j, lb in enumerate(LABELS):
        lines.append(f'<text x="{mx + j * cell + cell / 2}" y="{my - 10}" font-size="11" font-weight="700" text-anchor="middle">{short[lb]}</text>')
    for i, la in enumerate(LABELS):
        lines.append(f'<text x="{mx - 12}" y="{my + i * cell + cell / 2 + 4}" font-size="11" font-weight="700" text-anchor="end">{short[la]}</text>')
        for j, lb in enumerate(LABELS):
            v = cm[la][lb]
            ratio = v / max_val
            if i == j:
                # Green tint for diagonal agreements
                g = int(245 - ratio * 110)
                r = int(245 - ratio * 200)
                b = int(245 - ratio * 170)
            else:
                # Amber/red tint for off-diagonal disagreements
                r = 255
                g = int(248 - ratio * 130)
                b = int(240 - ratio * 150)
            fill = f"rgb({r},{g},{b})"
            x = mx + j * cell
            y = my + i * cell
            lines.append(f'<rect x="{x}" y="{y}" width="{cell - 4}" height="{cell - 4}" rx="6" fill="{fill}" stroke="#cbd5e1"/>')
            lines.append(f'<text x="{x + (cell - 4) / 2}" y="{y + (cell - 4) / 2 + 6}" font-size="18" font-weight="700" text-anchor="middle">{v}</text>')

    # Right: Metrics & pair-clustered 95% CIs
    rx = 515
    lines.append(f'<text x="{rx}" y="94" font-size="14" font-weight="600">Agreement &amp; Cluster-Bootstrap 95% CIs ({boot["n_clusters"]} pairs)</text>')
    metric_rows = [
        ("Joint Valid Coverage (Retry)", boot["joint_retry_assisted_coverage"], True),
        ("Raw Label Agreement", boot["raw_label_agreement"], True),
        ("Raw (Label, Scope) Agreement", boot["raw_label_scope_agreement"], True),
        ("Evidence Scope Agreement", boot["evidence_scope_agreement"], True),
        ("Label Cohen's κ", boot["label_cohens_kappa"], False),
        ("(Label, Scope) Cohen's κ", boot["label_scope_cohens_kappa"], False),
        ("Judge A SUPPORTED Rate", boot["judge_a_supported_rate"], True),
        ("Judge B SUPPORTED Rate", boot["judge_b_supported_rate"], True),
        ("Judge A UNSUPPORTED Rate", boot["judge_a_unsupported_rate"], True),
        ("Judge B UNSUPPORTED Rate", boot["judge_b_unsupported_rate"], True),
    ]
    for idx, (title, m, is_pct) in enumerate(metric_rows):
        y = 124 + idx * 30
        bg = "#f8fafc" if idx % 2 == 0 else "#ffffff"
        lines.append(f'<rect x="{rx - 4}" y="{y - 17}" width="440" height="25" fill="{bg}"/>')
        lines.append(f'<text x="{rx}" y="{y}" font-size="12">{escape(title)}</text>')
        if m["point"] is None:
            val_str = "undefined (degenerate)"
        elif is_pct:
            ci = f"[{_fmt_pct(m['ci_low'])}, {_fmt_pct(m['ci_high'])}]" if m["ci_low"] is not None else "[N/A]"
            val_str = f"{_fmt_pct(m['point'])}  {ci}"
        else:
            ci = f"[{_fmt_num(m['ci_low'])}, {_fmt_num(m['ci_high'])}]" if m["ci_low"] is not None else "[N/A]"
            val_str = f"{_fmt_num(m['point'])}  {ci}"
        lines.append(f'<text x="{rx + 430}" y="{y}" font-size="12" font-weight="600" text-anchor="end">{escape(val_str)}</text>')

    lines.append(
        f'<text x="28" y="{height - 20}" font-size="11" fill="#475569">'
        f'Disagreement queue: {rt_cmp["disagreement_count"]} total ({rt_cmp["label_disagreement_count"]} label, '
        f'{rt_cmp["scope_only_disagreement_count"]} scope-only) · '
        f'Quote vs semantic divergence: {rt_cmp["quote_vs_semantic_divergence_count"]} tasks.</text>'
    )
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def finalize_v2_blind_eval(
    *,
    judge_a_path: Path,
    judge_b_path: Path,
    manifest_path: Path,
    out_eval_path: Path,
    out_explorer_path: Path,
    out_fig_coverage: Path,
    out_fig_confusion: Path,
    key_map_path: Path | None = None,
    deterministic_path: Path | None = None,
    v1_eval_path: Path | None = None,
    n_boot: int = 2000,
    seed: int = 20261218,
) -> dict[str, Any]:
    report_a = validate_v2_judge_report(json.loads(judge_a_path.read_text(encoding="utf-8-sig")))
    report_b = validate_v2_judge_report(json.loads(judge_b_path.read_text(encoding="utf-8-sig")))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))

    # Verify task IDs and fingerprints against frozen manifest
    manifest_tasks = manifest["tasks"]
    if set(report_a["rows"].keys()) != set(manifest_tasks.keys()):
        raise ValueError("Judge A task IDs do not match frozen manifest")
    if set(report_b["rows"].keys()) != set(manifest_tasks.keys()):
        raise ValueError("Judge B task IDs do not match frozen manifest")
    for tid, meta in manifest_tasks.items():
        if report_a["rows"][tid]["fingerprint"] != meta["task_fingerprint"]:
            raise ValueError(f"Judge A fingerprint drift vs manifest on {tid}")
        if report_b["rows"][tid]["fingerprint"] != meta["task_fingerprint"]:
            raise ValueError(f"Judge B fingerprint drift vs manifest on {tid}")

    key_map = (
        json.loads(key_map_path.read_text(encoding="utf-8-sig"))
        if key_map_path and key_map_path.exists()
        else None
    )
    deterministic = (
        json.loads(deterministic_path.read_text(encoding="utf-8-sig"))
        if deterministic_path and deterministic_path.exists()
        else None
    )
    v1_eval = (
        json.loads(v1_eval_path.read_text(encoding="utf-8-sig"))
        if v1_eval_path and v1_eval_path.exists()
        else None
    )

    cluster_map = {tid: meta["pair_id"] for tid, meta in key_map.items()} if key_map else None

    merged = evaluate_v2_multi_judge(
        report_a,
        report_b,
        deterministic_checks=deterministic,
        cluster_map=cluster_map,
        n_boot=n_boot,
        seed=seed,
    )
    merged["split_info"] = {
        "manifest_path": manifest_path.as_posix(),
        "n_tasks": manifest["n_tasks"],
        "n_pairs": manifest["n_pairs"],
        "sampling_seed": manifest["sampling_seed"],
        "pubmed_snapshot_version": manifest["pubmed_snapshot_version"],
        "tasks_payload_sha256": manifest["tasks_payload_sha256"],
        "disjointness_audit": manifest["disjointness_audit"],
    }
    if key_map:
        merged["post_hoc_arm_summary"] = _build_post_hoc_arm_summary(
            report_a, report_b, key_map, deterministic
        )

    out_eval_path.parent.mkdir(parents=True, exist_ok=True)
    out_eval_path.write_text(
        json.dumps(merged, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # Generate pure-Python SVG charts
    out_fig_coverage.parent.mkdir(parents=True, exist_ok=True)
    out_fig_coverage.write_text(render_coverage_and_failures_svg(merged, v1_eval), encoding="utf-8")
    out_fig_confusion.parent.mkdir(parents=True, exist_ok=True)
    out_fig_confusion.write_text(render_agreement_confusion_svg(merged), encoding="utf-8")

    # Generate standalone redacted Explorer payload (does not touch build_audit files!)
    explorer_rows = []
    for tid in sorted(manifest_tasks):
        ra = report_a["rows"][tid]
        rb = report_b["rows"][tid]
        explorer_rows.append(
            {
                "task_id": tid,
                "pmid": manifest_tasks[tid]["pmid"],
                "task_fingerprint": manifest_tasks[tid]["task_fingerprint"],
                "deterministic": deterministic.get(tid) if deterministic else None,
                "judge_a": {
                    "valid": ra["valid"],
                    "label": ra.get("label"),
                    "scope": ra.get("scope"),
                    "quote_status": ra.get("quote_status"),
                    "span": ra.get("span"),
                    "failure_category": ra.get("failure_category"),
                    "retry_attempted": ra.get("retry_attempted", False),
                    "retry_recovered": ra.get("retry_recovered", False),
                },
                "judge_b": {
                    "valid": rb["valid"],
                    "label": rb.get("label"),
                    "scope": rb.get("scope"),
                    "quote_status": rb.get("quote_status"),
                    "span": rb.get("span"),
                    "failure_category": rb.get("failure_category"),
                    "retry_attempted": rb.get("retry_attempted", False),
                    "retry_recovered": rb.get("retry_recovered", False),
                },
            }
        )
    explorer_payload = {
        "schema_version": "v2_blind_eval_explorer",
        "evaluation_mode": merged["evaluation_mode"],
        "human_expert_validation": False,
        "disclaimer": merged["disclaimer"],
        "split_info": merged["split_info"],
        "summary": {
            "judge_a": merged["judge_a"]["summary"],
            "judge_b": merged["judge_b"]["summary"],
            "first_pass_comparison": {
                k: v
                for k, v in merged["first_pass_comparison"].items()
                if k not in ("disagreement_queue", "quote_vs_semantic_divergence")
            },
            "retry_assisted_comparison": {
                k: v
                for k, v in merged["retry_assisted_comparison"].items()
                if k not in ("disagreement_queue", "quote_vs_semantic_divergence")
            },
            "cluster_bootstrap_95ci": merged["cluster_bootstrap_95ci"],
            "post_hoc_arm_summary": merged.get("post_hoc_arm_summary"),
        },
        "disagreement_queue": merged["retry_assisted_comparison"]["disagreement_queue"],
        "tasks": explorer_rows,
    }
    out_explorer_path.parent.mkdir(parents=True, exist_ok=True)
    out_explorer_path.write_text(
        json.dumps(explorer_payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return merged


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--judge-a", type=Path, default=Path("audit/v2_judge_a_gemini_36.json"))
    parser.add_argument("--judge-b", type=Path, required=True, help="Redacted v2 Judge B (Qwen) JSON report")
    parser.add_argument("--manifest", type=Path, default=Path("audit/blind_v2_36_manifest.json"))
    parser.add_argument("--key-map", type=Path, default=Path("private_cache/blind_v2_36_key_map.json"))
    parser.add_argument("--deterministic", type=Path, default=Path("private_cache/blind_v2_36_deterministic.json"))
    parser.add_argument("--v1-eval", type=Path, default=Path("audit/multi_llm_blind_eval_24.json"))
    parser.add_argument("--out", type=Path, default=Path("audit/multi_llm_blind_eval_v2_36.json"))
    parser.add_argument("--out-explorer", type=Path, default=Path("audit/v2_blind_eval_explorer.json"))
    parser.add_argument(
        "--out-fig-coverage",
        type=Path,
        default=Path("docs/figures/v2_judge_coverage_and_failures.svg"),
    )
    parser.add_argument(
        "--out-fig-confusion",
        type=Path,
        default=Path("docs/figures/v2_judge_agreement_confusion.svg"),
    )
    parser.add_argument("--n-boot", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=20261218)
    args = parser.parse_args()

    merged = finalize_v2_blind_eval(
        judge_a_path=args.judge_a,
        judge_b_path=args.judge_b,
        manifest_path=args.manifest,
        out_eval_path=args.out,
        out_explorer_path=args.out_explorer,
        out_fig_coverage=args.out_fig_coverage,
        out_fig_confusion=args.out_fig_confusion,
        key_map_path=args.key_map,
        deterministic_path=args.deterministic,
        v1_eval_path=args.v1_eval,
        n_boot=args.n_boot,
        seed=args.seed,
    )
    print(
        json.dumps(
            {
                "saved_eval": args.out.as_posix(),
                "saved_explorer": args.out_explorer.as_posix(),
                "saved_svg_coverage": args.out_fig_coverage.as_posix(),
                "saved_svg_confusion": args.out_fig_confusion.as_posix(),
                "first_pass_joint_coverage": merged["first_pass_comparison"]["joint_valid_coverage"],
                "retry_assisted_joint_coverage": merged["retry_assisted_comparison"]["joint_valid_coverage"],
                "raw_label_agreement": merged["retry_assisted_comparison"]["raw_label_agreement"],
                "label_cohens_kappa": merged["retry_assisted_comparison"]["label_cohens_kappa"],
                "label_scope_cohens_kappa": merged["retry_assisted_comparison"]["label_scope_cohens_kappa"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
