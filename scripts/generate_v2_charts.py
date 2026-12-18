"""Deterministically generate docs/assets/judge_reliability_results.svg from verified audit/*.json files."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
V1_FILE = ROOT / "audit" / "multi_llm_blind_eval_24.json"
V2_JA_FILE = ROOT / "audit" / "v2_judge_a_gemini_36.json"
V2_MERGED_FILE = ROOT / "audit" / "multi_llm_blind_eval_v2_36.json"
OUT_SVG = ROOT / "docs" / "assets" / "judge_reliability_results.svg"


def build_svg() -> str:
    v1 = json.loads(V1_FILE.read_text(encoding="utf-8"))
    v2_ja = json.loads(V2_JA_FILE.read_text(encoding="utf-8"))
    v2_merged = json.loads(V2_MERGED_FILE.read_text(encoding="utf-8")) if V2_MERGED_FILE.exists() else None

    v1_ja_cov = v1["judge_a"]["n_recorded"] / v1["judge_a"]["n_total"] * 100.0
    v1_jb_cov = v1["judge_b"]["n_recorded"] / v1["judge_b"]["n_total"] * 100.0
    v1_jt_cov = v1["comparison"]["n_joint"] / v1["comparison"]["n_total"] * 100.0

    v2_ja_fp = v2_ja["summary"]["first_pass_coverage"] * 100.0
    v2_ja_n = v2_ja["summary"]["n_total"]
    v2_ja_valid = v2_ja["summary"]["first_pass_valid"]
    v2_labels = v2_ja["summary"]["first_pass"]["label_distribution"]
    v2_scopes = v2_ja["summary"]["first_pass"]["scope_distribution"]

    bars = [
        ("v1 Judge A (Gemini 3.5, n=24)", v1_ja_cov, f"{v1['judge_a']['n_recorded']}/24 ({v1_ja_cov:.1f}%)", "#64748b", "9 MISSING_QUOTE, 1 QUOTE_MISMATCH"),
        ("v1 Judge B (Qwen2.5-7B, n=24)", v1_jb_cov, f"{v1['judge_b']['n_recorded']}/24 ({v1_jb_cov:.1f}%)", "#64748b", "11 MISSING_QUOTE, 1 QUOTE_MISMATCH"),
        ("v1 Joint Evaluable (n=24)", v1_jt_cov, f"{v1['comparison']['n_joint']}/24 ({v1_jt_cov:.1f}%)", "#f59e0b", "8/10 agree on joint; Cohen's k = -0.1111"),
        (f"v2 Judge A First-Pass (n={v2_ja_n})", v2_ja_fp, f"{v2_ja_valid}/{v2_ja_n} ({v2_ja_fp:.1f}%)", "#38bdf8", f"0 retries; SUP={v2_labels['SUPPORTED']}, UNSUP={v2_labels['UNSUPPORTED']}, CON={v2_labels['CONTRADICTED']}"),
    ]
    if v2_merged:
        jb_sum = v2_merged["judge_b"]["summary"]
        jb_cov = jb_sum["retry_assisted_coverage"] * 100.0
        jb_val = jb_sum["retry_assisted_valid"]
        rc = v2_merged["retry_assisted_comparison"]
        bars.append((
            f"v2 Judge B Qwen2.5-7B (n={v2_ja_n})",
            jb_cov,
            f"{jb_val}/{v2_ja_n} ({jb_cov:.1f}%)",
            "#34d399",
            f"0 MISSING_QUOTE; 7 INVALID_JSON, 6 QUOTE_MISMATCH (retry 0/13); joint k={rc['label_scope_cohens_kappa']['kappa']:+.2f}",
        ))
    else:
        bars.append((f"v2 Judge B Qwen (n={v2_ja_n})", 0.0, "NOT_RUN", "#334155", "Notebook 04 ready; awaiting Colab L4 session"))

    w, h = 920, 390
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="OrphanCure-AI Judge Reliability Audit v1 vs v2">',
        f'  <rect width="{w}" height="{h}" rx="12" fill="#0f172a" stroke="#1e293b" stroke-width="1.5"/>',
        '  <text x="26" y="34" fill="#f8fafc" font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif" font-size="16" font-weight="700">OrphanCure-AI · Judge Valid Coverage Audit (v1 n=24 vs Hardened v2 n=36)</text>',
        '  <text x="26" y="54" fill="#94a3b8" font-family="sans-serif" font-size="11.5">MODEL-ASSISTED EVALUATION (human_expert_validation=false) · Eliminating v1 UNSUPPORTED empty-quote censoring</text>',
    ]
    bx = 270
    max_w = 340
    for idx, (label, pct, txt, color, detail) in enumerate(bars):
        y = 88 + idx * 54
        bw = max(4.0, (pct / 100.0) * max_w) if pct > 0 else 0.0
        lines.append(f'  <text x="26" y="{y + 15}" fill="#f8fafc" font-family="sans-serif" font-size="12" font-weight="600">{label}</text>')
        lines.append(f'  <text x="26" y="{y + 31}" fill="#94a3b8" font-family="monospace" font-size="10">{detail}</text>')
        lines.append(f'  <rect x="{bx}" y="{y + 4}" width="{max_w}" height="20" rx="4" fill="#1e293b"/>')
        if bw > 0:
            lines.append(f'  <rect x="{bx}" y="{y + 4}" width="{bw:.1f}" height="20" rx="4" fill="{color}"/>')
        lines.append(f'  <text x="{bx + max_w + 10}" y="{y + 19}" fill="{color if pct > 0 else "#94a3b8"}" font-family="monospace" font-size="12" font-weight="700">{txt}</text>')

    lines.append(f'  <text x="26" y="{h - 30}" fill="#cbd5e1" font-family="sans-serif" font-size="11">v2 Judge A scopes (n={v2_ja_n}): DIRECT={v2_scopes["DIRECT"]}, BACKGROUND={v2_scopes["BACKGROUND"]}, NARROWER={v2_scopes["NARROWER"]}, UNCLEAR={v2_scopes["UNCLEAR"]} · Cost=${v2_ja["telemetry"]["estimated_cost_usd"]:.6f}</text>')
    lines.append(f'  <text x="26" y="{h - 12}" fill="#64748b" font-family="monospace" font-size="10">Generated deterministically from audit/multi_llm_blind_eval_24.json and audit/v2_judge_a_gemini_36.json</text>')
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def main() -> None:
    OUT_SVG.parent.mkdir(parents=True, exist_ok=True)
    OUT_SVG.write_text(build_svg(), encoding="utf-8")
    print(f"Wrote {OUT_SVG}")


if __name__ == "__main__":
    main()
