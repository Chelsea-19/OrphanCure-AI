# Forensic Root-Cause Audit: Multi-LLM Blind Evaluation v1 (24 Tasks) & Single-Judge Stability

> **Evaluation Mode**: `MODEL_ASSISTED` (`human_expert_validation: false`).  
> This audit analyzes historical model-assisted evaluation artifacts (`audit/multi_llm_blind_eval_24.json`, `audit/live_gemini_judge_a_stability.json`, and code in `evidence_review/contracts.py`, `evidence_review/__main__.py`, and `notebooks/03_orphancure_qwen_judge.ipynb`). Historical JSON artifacts are preserved untouched for provenance.

---

## 1. Executive Summary

In the v1 24-task Multi-LLM Blind Evaluation (`audit/multi_llm_blind_eval_24.json`), two independent model families—**Judge A (`gemini-3.5-flash-lite`)** and **Judge B (`Qwen/Qwen2.5-7B-Instruct`)**—evaluated 24 claim–PMID tasks backed by frozen PubMed abstracts (`frozen50_v1-62150e74602c`). Although raw `(label, scope)` agreement appeared superficially high at **80.0%**, the underlying evaluation suffered from **severe structural censoring and denominator shrinkage**:

| Metric (Historical v1, `n = 24`) | Judge A (`gemini-3.5-flash-lite`) | Judge B (`Qwen/Qwen2.5-7B-Instruct`) | Joint (`A ∩ B`) |
|---|---:|---:|---:|
| Valid `RECORDED` coverage | **14 / 24 (58.3%)** | **12 / 24 (50.0%)** | **10 / 24 (41.7%)** |
| Dropped as `MISSING_QUOTE` | **9 / 24 (37.5%)** | **11 / 24 (45.8%)** | 6 both / 14 ≥1 judge |
| Dropped as `QUOTE_MISMATCH` | **1 / 24 (4.2%)** | **1 / 24 (4.2%)** | 0 both / 2 ≥1 judge |
| Recorded `SUPPORTED` share | **14 / 14 (100.0%)** | **12 / 12 (100.0%)** | **10 / 10 (100.0%)** |
| Recorded `UNSUPPORTED` / `CONTRADICTED` / `INDETERMINATE` | **0 / 0 / 0** | **0 / 0 / 0** | **0 / 0 / 0** |
| Raw `(label, scope)` agreement | — | — | **8 / 10 (80.0%)** *(joint only; 8/24 = 33.3% overall)* |
| Label Cohen's κ | — | — | **`null`** (`p_o = 1.0`, `p_e = 1.0`, degenerate) |
| `(label, scope)` Cohen's κ | — | — | **`-0.1111`** (`p_o = 0.80`, `p_e = 0.82`) |

**Primary Root Cause**: A **prompt-vs-contract contradiction** between the judge system prompts and `evidence_review/contracts.py` silently converted every `UNSUPPORTED` decision with an empty quote (`""`) into a hard `MISSING_QUOTE` rejection, discarding 41.7%–50.0% of each judge's outputs and truncating the surviving recorded distribution to **100% `SUPPORTED`**.

---

## 2. Quantitative Root-Cause Analysis

### 2.1 Prompt-vs-Contract Contradiction (`evidence_review/contracts.py:77-79`)

Both Judge A (`evidence_review/__main__.py:81-87`) and Judge B (`notebooks/03_orphancure_qwen_judge.ipynb`) instructed the models:

- `"Use SUPPORTED for an explicit match, CONTRADICTED for explicit opposition under matching conditions, UNSUPPORTED for a clearly unrelated source."`
- `"Provide one short verbatim excerpt, or an empty quote if no relevant passage exists."` (and in Qwen: `"quote": "exact verbatim substring or empty"`).

However, `evidence_review/contracts.py` lines 77–79 enforced:

```python
quote = decision.quote.strip()
if not quote and decision.label != "INDETERMINATE":
    row["status"] = "MISSING_QUOTE"
    continue
```

Because an unrelated or non-supporting abstract by definition often has **no supporting verbatim passage**, both models followed the prompt and emitted `{"label": "UNSUPPORTED", "quote": "", ...}`. The contract validator immediately rejected every such decision as `MISSING_QUOTE`:

- **Gemini (`Judge A`)**: `9/24 (37.5%)` rejected as `MISSING_QUOTE`, `1/24 (4.2%)` as `QUOTE_MISMATCH`, leaving `14/24 (58.3%)` `RECORDED`.
- **Qwen (`Judge B`)**: `11/24 (45.8%)` rejected as `MISSING_QUOTE`, `1/24 (4.2%)` as `QUOTE_MISMATCH`, leaving `12/24 (50.0%)` `RECORDED`.
- **Cross-tabulation of all 24 task statuses `(Gemini, Qwen)`**:

| `(Gemini status, Qwen status)` | Count | Share of 24 |
|---|---:|---:|
| `('RECORDED', 'RECORDED')` — jointly evaluable | **10** | 41.7% |
| `('MISSING_QUOTE', 'MISSING_QUOTE')` — both rejected empty quote | **6** | 25.0% |
| `('RECORDED', 'MISSING_QUOTE')` | **4** | 16.7% |
| `('MISSING_QUOTE', 'RECORDED')` | **2** | 8.3% |
| `('MISSING_QUOTE', 'QUOTE_MISMATCH')` | **1** | 4.2% |
| `('QUOTE_MISMATCH', 'MISSING_QUOTE')` | **1** | 4.2% |
| **Total** | **24** | **100.0%** |

Crucially, **100% of the 14 unpaired tasks (14/14)** involved `MISSING_QUOTE` on at least one judge. Moreover, cross-referencing against the deterministic citation verifier (`deterministic_24.json`) shows that on the **4 tasks where deterministic quote matching failed (`QUOTE_MISMATCH`)**:
- `3/4` yielded `('MISSING_QUOTE', 'MISSING_QUOTE')` (both judges attempted to emit empty-quote non-support), and
- `1/4` yielded `('QUOTE_MISMATCH', 'MISSING_QUOTE')`.

Not a single `UNSUPPORTED`, `CONTRADICTED`, or `INDETERMINATE` judgment survived `contracts.py` into the recorded set for either judge.

### 2.2 Why Label κ Was `null` and `(label, scope)` κ Was `-0.1111`

Because all non-`SUPPORTED` empty-quote decisions were censored out of `RECORDED`:

1. **Label collapse (`label_cohens_kappa = null`)**:  
   All 10 jointly recorded tasks had `label = SUPPORTED` from both judges (`10/10`). Thus:
   $$p_o = \frac{10}{10} = 1.0, \qquad p_e = 1.0 \times 1.0 = 1.0 \implies \kappa_{\text{label}} = \frac{p_o - p_e}{1 - p_e} = \frac{0}{0} \text{ (undefined / } \texttt{null}\text{)}.$$

2. **Denominator restriction & negative `(label, scope)` κ (`-0.1111`)**:  
   Raw `(label, scope)` agreement of **80.0% (`8/10`)** was computed **only over the 10 jointly recorded tasks (41.7% of the 24-task packet)**, NOT over all 24 tasks (`8/24 = 33.3%`). On those 10 surviving tasks, the `2 × 2` contingency table over `{(SUPPORTED, DIRECT), (SUPPORTED, BACKGROUND)}` was:

| Judge A \ Judge B | `(SUPPORTED, DIRECT)` | `(SUPPORTED, BACKGROUND)` | Judge A Total |
|---|---:|---:|---:|
| **`(SUPPORTED, DIRECT)`** | **8** | **1** (`2137a6360440`) | **9** (90%) |
| **`(SUPPORTED, BACKGROUND)`** | **1** (`6ccac2cfab2d`) | **0** | **1** (10%) |
| **Judge B Total** | **9** (90%) | **1** (10%) | **10** |

   Therefore:
   $$p_o = \frac{8 + 0}{10} = 0.80, \qquad p_e = (0.9)(0.9) + (0.1)(0.1) = 0.81 + 0.01 = 0.82$$
   $$\kappa_{\text{label,scope}} = \frac{0.80 - 0.82}{1 - 0.82} = \frac{-0.02}{0.18} = -0.1111.$$

   Because both judges placed 90% of surviving cases in a single cell (`(SUPPORTED, DIRECT)`) and disagreed on the only two `BACKGROUND` calls (zero overlap on `BACKGROUND`), chance-expected agreement (`0.82`) exceeded observed agreement (`0.80`). This is a textbook interaction of **selection censoring** (removing negative/unsupported classes) and the **Kappa prevalence paradox**.

### 2.3 Single-Judge Stability & Transport Failure Conflation (`audit/live_gemini_judge_a_stability.json`)

Auditing the 6-task test-retest stability report (`audit/live_gemini_judge_a_stability.json`) and its underlying redacted runs (`private_cache/judge_a_gemini_run{1,2}.json`) reveals two additional failure modes:

1. **Transient `ServerError` conflated into `MISSING_REVIEW`**:
   - **Run 1 (`n = 6`)**: `5/6 (83.3%)` `RECORDED` (4 `DIRECT`, 1 `BACKGROUND`), `1/6` `QUOTE_MISMATCH` (`c8e7b9d56b`), `0` provider errors.
   - **Run 2 (`n = 6`)**: `4/6 (66.7%)` `RECORDED` (3 `DIRECT`, 1 `BACKGROUND`), `2/6 (33.3%)` `MISSING_REVIEW` (`c8e7b9d56b`, `c9522be847`), both caused by transient Gemini `ServerError` (`provider_errors: {"c8e7b9d56b": "ServerError", "c9522be847": "ServerError"}`).
   - Exact stability fell to **4/6 (66.7%)**, even though on the 4 jointly recorded tasks `run1_vs_run2_label_scope_kappa` was `1.0` (`p_o = 1.0`, `p_e = 0.625`)—demonstrating that **infrastructure errors (`PROVIDER_ERROR`) were indistinguishable from missing reviews** in the v1 status schema.

2. **Unlogged re-calls / retry opacity**:
   - In `audit/multi_llm_blind_eval_24.json`, `judge_a_telemetry` logged `calls_made: 31` for `24` tasks (`failure_count: 0`), indicating 7 extra API calls without separating `first_pass_coverage` from `retry_assisted_coverage` or tracking `additional_cost_usd`.

### 2.4 Historical Split Overlap Finding

Cross-checking `private_cache/blind24/key_map_24.json` against `audit/pilot.json` revealed that 1 drug–disease pair (`repodb_0f3a4d1dcb0d3feb`: tasks `564f1b8dadab` / PMID `41346006` and `6ccac2cfab2d` / PMID `36305673`) shared identical claim–abstract fingerprints (`ff8092a35179...` and `1f234ef0b9ae...`) with pilot tasks `51debb2d2a` and `9e34da3e7e`. In v2, we enforce **strict disjointness at the pair ID, claim ID, task ID, and `(pmid, statement)` levels**.

---

## 3. Hardening Remedies Implemented in v2

| v1 Failure Mode | v2 Hardening Fix (`evidence_review/hardened_judge.py`) |
|---|---|
| `UNSUPPORTED` + `quote=""` rejected as `MISSING_QUOTE` | Allow `UNSUPPORTED` with either a verbatim contextual quote (`CONTEXTUAL_QUOTE_MATCH`) OR empty quote (`quote_status="NO_SUPPORTING_QUOTE"`), while keeping empty quote on `SUPPORTED`/`CONTRADICTED` strictly as `MISSING_QUOTE` technical failure. |
| Coarse 7-status schema conflating provider errors, invalid JSON, truncation, and semantic abstention | Introduce explicit **10-category failure taxonomy** (`MISSING_ABSTRACT`, `INVALID_JSON`, `MISSING_QUOTE`, `QUOTE_MISMATCH`, `INVALID_LABEL`, `SCOPE_MISMATCH`, `EXPLICIT_ABSTENTION`, `PROVIDER_ERROR`, `TIMEOUT`, `CONTEXT_TRUNCATION`) grouped into `technical_failure`, `semantic_uncertainty`, and `inadequate_evidence`. |
| Unaudited extra API calls hiding first-pass failures | Implement **controlled format-repair retry (max 1 retry)** on technical errors while ALWAYS reporting `first_pass_coverage`, `retry_assisted_coverage`, `additional_cost_usd`, and `remaining_failures` separately. |
| Degenerate κ and missing distributional / cluster uncertainty diagnostics | Report per-judge & joint coverage (first-pass & retry), raw agreement, Cohen's κ (null if degenerate), 4×4 confusion matrix, per-label specific agreement, technical failure rate, abstention rate, scope agreement, disagreement queue, and **pair-clustered bootstrap 95% CIs**. |
| Pair overlap with `audit/pilot.json` & small `n=24` sample | Construct a **frozen independent 36-task blinded split** (`audit/blind_v2_36_manifest.json`) strictly disjoint from both `audit/pilot.json` and `blind24`, balanced `18 full / 18 no_verifier` and `18 positive / 18 negative_or_failed` across 10 disjoint pairs. |
