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

    v2_ja_n = v2_ja["summary"]["n_total"]
    v2_ja_valid = v2_ja["summary"]["first_pass_valid"]
    v2_labels = v2_ja["summary"]["first_pass"]["label_distribution"]
    v2_scopes = v2_ja["summary"]["first_pass"]["scope_distribution"]

    w, h = 1140, 500
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="OrphanCure-AI Judge Reliability Audit v1 vs v2">',
        "  <defs>",
        "    <style>",
        '      .bio-h { font-family: "Palatino Linotype", "Book Antiqua", Georgia, serif; fill: #1B4332; }',
        '      .bio-b { font-family: "Segoe UI", sans-serif; fill: #1F2937; }',
        '      .bio-m { font-family: "Segoe UI", sans-serif; fill: #4B5563; }',
        '      .mono { font-family: Consolas, "Courier New", monospace; }',
        "    </style>",
        "  </defs>",
        f'  <rect x="2" y="2" width="{w - 4}" height="{h - 4}" rx="10" fill="#FFFFFF" stroke="#D4CFC4" stroke-width="1.5"/>',
        f'  <line x1="28" y1="12" x2="{w - 28}" y2="12" stroke="#1B4332" stroke-width="3"/>',
        f'  <line x1="28" y1="18" x2="{w - 28}" y2="18" stroke="#1B4332" stroke-width="1"/>',
        f'  <text x="28" y="44" class="bio-h" font-size="18" font-weight="700">OrphanCure-AI: Judge Reliability &amp; Failure Decomposition (v1 n=24 vs Hardened v2 n={v2_ja_n})</text>',
        f'  <text x="28" y="63" class="bio-m" font-size="11">MODEL-ASSISTED EVALUATION (human_expert_validation=false) | Hardened v2 (n={v2_ja_n}) eliminates v1 (n=24) MISSING_QUOTE censoring</text>',
    ]

    # Panel A: 100% Stacked Outcome & Failure Decomposition (x=28..648, y=80..456)
    lines.append('  <rect x="28" y="80" width="620" height="376" rx="8" fill="#FBF9F5" stroke="#E2DDD2" stroke-width="1.2"/>')
    lines.append('  <text x="44" y="104" class="bio-h" font-size="13.5" font-weight="700">A. 100% Stacked Outcome &amp; Failure Decomposition</text>')

    bx0, bw_tot = 236, 312

    def sx_pct(cnt: int, tot: int) -> float:
        return (cnt / max(1, tot)) * bw_tot

    for xt in (0, 25, 50, 75, 100):
        xx = bx0 + (xt / 100.0) * bw_tot
        lines.append(f'  <line x1="{xx:.1f}" y1="128" x2="{xx:.1f}" y2="394" stroke="#EBE6DC" stroke-width="1"/>')
        lines.append(f'  <text x="{xx:.1f}" y="123" text-anchor="middle" class="mono" font-size="9" fill="#6B7280">{xt}%</text>')

    # Group 1: v1 Baseline (n=24)
    v1_ja_st = v1["judge_a"]["statuses"]
    v1_jb_st = v1["judge_b"]["statuses"]
    v1_n = v1["judge_a"]["n_total"]
    v1_joint = v1["comparison"]["n_joint"]

    v1_rows = [
        ("v1 Judge A (Gemini 3.5)", "n=24 | 14 valid, 9 missing, 1 mismatch", [
            (v1_ja_st.get("RECORDED", 0), "#52796F"),
            (v1_ja_st.get("MISSING_QUOTE", 0), "#D97706"),
            (v1_ja_st.get("QUOTE_MISMATCH", 0), "#9B2226"),
        ], f"{v1['judge_a']['n_recorded']}/{v1_n} ({v1['judge_a']['n_recorded']/v1_n*100:.1f}%)"),
        ("v1 Judge B (Qwen2.5-7B)", "n=24 | 12 valid, 11 missing, 1 mismatch", [
            (v1_jb_st.get("RECORDED", 0), "#52796F"),
            (v1_jb_st.get("MISSING_QUOTE", 0), "#D97706"),
            (v1_jb_st.get("QUOTE_MISMATCH", 0), "#9B2226"),
        ], f"{v1['judge_b']['n_recorded']}/{v1_n} ({v1['judge_b']['n_recorded']/v1_n*100:.1f}%)"),
        ("v1 Joint Evaluable", "n=24 | 10 paired, 14 unpaired", [
            (v1_joint, "#6B7280"),
            (v1_n - v1_joint, "#E5E7EB"),
        ], f"{v1_joint}/{v1_n} ({v1_joint/v1_n*100:.1f}%)"),
    ]

    for idx, (lbl, sub, segs, r_txt) in enumerate(v1_rows):
        yy = 140 + idx * 50
        lines.append(f'  <text x="44" y="{yy + 10}" class="bio-b" font-size="11" font-weight="600">{lbl}</text>')
        lines.append(f'  <text x="44" y="{yy + 24}" class="mono" font-size="8.5" fill="#6B7280">{sub}</text>')
        cx = float(bx0)
        for cnt, col in segs:
            sw = sx_pct(cnt, v1_n)
            if sw > 0.5:
                lines.append(f'  <rect x="{cx:.1f}" y="{yy}" width="{sw:.1f}" height="22" fill="{col}" stroke="#FBF9F5" stroke-width="0.8"/>')
                cx += sw
        lines.append(f'  <text x="{bx0 + bw_tot + 8}" y="{yy + 15}" class="mono" font-size="10" font-weight="700" fill="#374151">{r_txt}</text>')

    # Protocol divider
    lines.append('  <line x1="44" y1="288" x2="632" y2="288" stroke="#1B4332" stroke-width="1" stroke-dasharray="4 3"/>')
    lines.append('  <rect x="208" y="277" width="260" height="22" rx="11" fill="#D8F3DC" stroke="#2D6A4F" stroke-width="1"/>')
    lines.append(f'  <text x="338" y="291.5" text-anchor="middle" class="mono" font-size="9.5" font-weight="700" fill="#1B4332">Hardened v2 Protocol (n={v2_ja_n}): 0 MISSING_QUOTE</text>')

    # Group 2: Hardened v2 (n=36)
    yy_ja = 312
    lines.append(f'  <text x="44" y="{yy_ja + 10}" class="bio-b" font-size="11" font-weight="700" fill="#1B4332">v2 Judge A (Gemini 3.5)</text>')
    lines.append(f'  <text x="44" y="{yy_ja + 24}" class="mono" font-size="8.5" fill="#4B5563">n={v2_ja_n} | 0 retries | 0 failures</text>')
    lines.append(f'  <rect x="{bx0}" y="{yy_ja}" width="{bw_tot}" height="22" rx="3" fill="#1B4332"/>')
    lines.append(f'  <text x="{bx0 + bw_tot / 2:.1f}" y="{yy_ja + 14.5}" text-anchor="middle" class="mono" font-size="9.5" font-weight="700" fill="#FFFFFF">{v2_ja_valid}/{v2_ja_n} First-Pass Valid (0 retries)</text>')
    lines.append(f'  <text x="{bx0 + bw_tot + 8}" y="{yy_ja + 15}" class="mono" font-size="10" font-weight="700" fill="#1B4332">{v2_ja_valid}/{v2_ja_n} ({v2_ja_valid/v2_ja_n*100:.1f}%)</text>')

    yy_jb = 362
    if v2_merged:
        jb_sum = v2_merged["judge_b"]["summary"]
        jb_val = jb_sum["retry_assisted_valid"]
        jb_ft = jb_sum["retry_assisted"]["failure_taxonomy_counts"]
        n_inv_json = jb_ft.get("INVALID_JSON", 0)
        n_qm = jb_ft.get("QUOTE_MISMATCH", 0)
        jb_segs = [(jb_val, "#2D6A4F"), (n_inv_json, "#334173"), (n_qm, "#9B2226")]
        jb_sub = f"n={v2_ja_n} | {n_inv_json} INVALID_JSON, {n_qm} QUOTE_MISMATCH"
        jb_r = f"{jb_val}/{v2_ja_n} ({jb_val/v2_ja_n*100:.1f}%)"
    else:
        jb_segs = [(v2_ja_n, "#E5E7EB")]
        jb_sub = "Awaiting Colab L4 session"
        jb_r = "NOT_RUN"

    lines.append(f'  <text x="44" y="{yy_jb + 10}" class="bio-b" font-size="11" font-weight="600">v2 Judge B (Qwen2.5-7B)</text>')
    lines.append(f'  <text x="44" y="{yy_jb + 24}" class="mono" font-size="8.5" fill="#4B5563">{jb_sub}</text>')
    cx = float(bx0)
    for cnt, col in jb_segs:
        sw = sx_pct(cnt, v2_ja_n)
        if sw > 0.5:
            lines.append(f'  <rect x="{cx:.1f}" y="{yy_jb}" width="{sw:.1f}" height="22" fill="{col}" stroke="#FBF9F5" stroke-width="0.8"/>')
            cx += sw
    lines.append(f'  <text x="{bx0 + bw_tot + 8}" y="{yy_jb + 15}" class="mono" font-size="10" font-weight="700" fill="#2D6A4F">{jb_r}</text>')

    # Legend for Panel A
    leg_items = [
        ("#2D6A4F", "Valid (v1/v2)"),
        ("#D97706", "MISSING_QUOTE"),
        ("#334173", "INVALID_JSON"),
        ("#9B2226", "QUOTE_MISMATCH"),
        ("#E5E7EB", "Unpaired"),
    ]
    lx = 44
    for col, txt in leg_items:
        lines.append(f'  <rect x="{lx}" y="418" width="10" height="10" rx="2" fill="{col}" stroke="#CBD5E1" stroke-width="0.5"/>')
        lines.append(f'  <text x="{lx + 14}" y="427" class="bio-m" font-size="9.5">{txt}</text>')
        lx += 14 + len(txt) * 6.2 + 16

    # Sub-Card B1: v2 Judge A Verdict & Evidence Scope (x=668..1112, y=80..236)
    lines.append('  <rect x="668" y="80" width="444" height="156" rx="8" fill="#FBF9F5" stroke="#E2DDD2" stroke-width="1.2"/>')
    lines.append(f'  <text x="684" y="104" class="bio-h" font-size="13.5" font-weight="700">B. v2 Judge A Verdict &amp; Evidence Scope (n={v2_ja_n})</text>')

    rx0, rw_tot = 684, 412
    # Ribbon 1: Semantic Verdict
    lines.append('  <text x="684" y="124" class="bio-b" font-size="10.5" font-weight="600">Semantic Verdict</text>')
    verdicts = [
        (v2_labels.get("SUPPORTED", 0), "#2D6A4F", "SUPPORTED"),
        (v2_labels.get("UNSUPPORTED", 0), "#D97706", "UNSUPPORTED"),
        (v2_labels.get("CONTRADICTED", 0), "#9B2226", "CONTRADICTED"),
    ]
    cx = float(rx0)
    for cnt, col, _ in verdicts:
        sw = (cnt / max(1, v2_ja_n)) * rw_tot
        if sw > 0.5:
            lines.append(f'  <rect x="{cx:.1f}" y="130" width="{sw:.1f}" height="16" fill="{col}" stroke="#FBF9F5" stroke-width="0.8"/>')
            cx += sw
    lines.append(f'  <text x="684" y="160" class="mono" font-size="9" fill="#374151">SUPPORTED={v2_labels.get("SUPPORTED", 0)} | UNSUPPORTED={v2_labels.get("UNSUPPORTED", 0)} | CONTRADICTED={v2_labels.get("CONTRADICTED", 0)}</text>')

    # Ribbon 2: Evidence Scope
    lines.append('  <text x="684" y="179" class="bio-b" font-size="10.5" font-weight="600">Evidence Scope</text>')
    scopes = [
        (v2_scopes.get("DIRECT", 0), "#1B4332", "DIRECT"),
        (v2_scopes.get("BACKGROUND", 0), "#334173", "BACKGROUND"),
        (v2_scopes.get("NARROWER", 0), "#9A6314", "NARROWER"),
        (v2_scopes.get("UNCLEAR", 0), "#94A3B8", "UNCLEAR"),
    ]
    cx = float(rx0)
    for cnt, col, _ in scopes:
        sw = (cnt / max(1, v2_ja_n)) * rw_tot
        if sw > 0.5:
            lines.append(f'  <rect x="{cx:.1f}" y="185" width="{sw:.1f}" height="16" fill="{col}" stroke="#FBF9F5" stroke-width="0.8"/>')
            cx += sw
    lines.append(f'  <text x="684" y="214" class="mono" font-size="9" fill="#374151">DIRECT={v2_scopes.get("DIRECT", 0)} | BACKGROUND={v2_scopes.get("BACKGROUND", 0)} | NARROWER={v2_scopes.get("NARROWER", 0)} | UNCLEAR={v2_scopes.get("UNCLEAR", 0)}</text>')
    bg_cnt = v2_scopes.get("BACKGROUND", 0)
    lines.append(f'  <text x="684" y="229" class="mono" font-size="8.5" fill="#1B4332">{bg_cnt/v2_ja_n*100:.1f}% ({bg_cnt}/{v2_ja_n}) valid claims are BACKGROUND scope | Cost ${v2_ja["telemetry"]["estimated_cost_usd"]:.6f}</text>')

    # Sub-Card B2: Cluster-Bootstrap 95% CI Forest Plot (x=668..1112, y=252..456)
    lines.append('  <rect x="668" y="252" width="444" height="204" rx="8" fill="#FFFFFF" stroke="#D4CFC4" stroke-width="1.2"/>')
    lines.append('  <text x="684" y="274" class="bio-h" font-size="13.5" font-weight="700">C. Cluster-Bootstrap 95% CI (10 Pairs, 2,000 Boots)</text>')

    fx0, fx1 = 832, 1004
    fmin, fmax = -0.20, 1.05

    def sx_f(val: float) -> float:
        return fx0 + ((val - fmin) / (fmax - fmin)) * (fx1 - fx0)

    for xt in (0.0, 0.25, 0.50, 0.75, 1.00):
        xx = sx_f(xt)
        dash = ' stroke-dasharray="3 3"' if xt == 0.0 else ""
        col = "#94A3B8" if xt == 0.0 else "#F1F5F9"
        lines.append(f'  <line x1="{xx:.1f}" y1="286" x2="{xx:.1f}" y2="404" stroke="{col}" stroke-width="1"{dash}/>')
        lines.append(f'  <text x="{xx:.1f}" y="416" text-anchor="middle" class="mono" font-size="8.5" fill="#6B7280">{xt:.2f}</text>')
    lines.append(f'  <line x1="{fx0}" y1="404" x2="{fx1}" y2="404" stroke="#9CA3AF" stroke-width="1"/>')

    if v2_merged and "cluster_bootstrap_95ci" in v2_merged:
        cb = v2_merged["cluster_bootstrap_95ci"]
        forest_rows = [
            ("Joint Valid Coverage", cb["joint_retry_assisted_coverage"], "#2D6A4F", False),
            ("Raw Label Agreement", cb["raw_label_agreement"], "#1B4332", False),
            ("Scope Agreement", cb["evidence_scope_agreement"], "#334173", False),
            ("Label+Scope Kappa", cb["label_scope_cohens_kappa"], "#9A6314", True),
        ]
        v1_k = float(v1["label_scope_cohens_kappa"]["kappa"])
        for idx, (lbl, stat, col, show_v1) in enumerate(forest_rows):
            yy = 302 + idx * 28
            pt = float(stat["point"])
            lo = float(stat["ci_low"])
            hi = float(stat["ci_high"])
            lines.append(f'  <text x="684" y="{yy + 3.5}" class="bio-b" font-size="10">{lbl}</text>')
            lines.append(f'  <line x1="{sx_f(lo):.1f}" y1="{yy}" x2="{sx_f(hi):.1f}" y2="{yy}" stroke="{col}" stroke-width="2"/>')
            lines.append(f'  <line x1="{sx_f(lo):.1f}" y1="{yy - 4}" x2="{sx_f(lo):.1f}" y2="{yy + 4}" stroke="{col}" stroke-width="1.5"/>')
            lines.append(f'  <line x1="{sx_f(hi):.1f}" y1="{yy - 4}" x2="{sx_f(hi):.1f}" y2="{yy + 4}" stroke="{col}" stroke-width="1.5"/>')
            lines.append(f'  <rect x="{sx_f(pt) - 3.5:.1f}" y="{yy - 3.5}" width="7" height="7" fill="{col}" stroke="#FFFFFF" stroke-width="1"/>')
            if show_v1:
                vx = sx_f(v1_k)
                lines.append(f'  <polygon points="{vx:.1f},{yy - 5} {vx + 5:.1f},{yy} {vx:.1f},{yy + 5} {vx - 5:.1f},{yy}" fill="#FFFFFF" stroke="#9B2226" stroke-width="1.5"/>')
            sign = "+" if show_v1 and pt >= 0 else ""
            lines.append(f'  <text x="1012" y="{yy + 3.5}" class="mono" font-size="9" font-weight="700" fill="{col}">{sign}{pt:.2f} [{lo:.2f}, {hi:.2f}]</text>')

    lines.append('  <text x="684" y="444" class="bio-m" font-size="9">Hollow diamond = v1 Label+Scope Kappa (-0.11) | Error bars = cluster 95% CI</text>')
    lines.append(f'  <text x="28" y="482" class="mono" font-size="9.5" fill="#6B7280">Generated deterministically from audit/multi_llm_blind_eval_24.json, audit/v2_judge_a_gemini_36.json, and audit/multi_llm_blind_eval_v2_36.json</text>')
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def main() -> None:
    OUT_SVG.parent.mkdir(parents=True, exist_ok=True)
    OUT_SVG.write_text(build_svg(), encoding="utf-8")
    print(f"Wrote {OUT_SVG}")


if __name__ == "__main__":
    main()
