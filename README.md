# OrphanCure-AI

**Biomedical evidence RAG & blind Multi-LLM citation audit platform** linking drug-repurposing claims to Open Targets and PubMed records—separating verbatim quote matching, abstract semantic support, and repoDB proxy agreement, backed by a frozen 50-pair audit, a local rate-limited NCBI E-utilities cache (`129/130` abstracts resolved), and a hardened 10-category judge reliability suite.

[Live Evidence Explorer (Firebase)](https://orphancure-ai.web.app/) · [GitHub Pages Mirror](https://chelsea-19.github.io/OrphanCure-AI/) · [Judge Reliability Audit](./docs/judge_reliability_audit.md) · [Evaluation Protocol](./docs/audit.md) · [![CI](https://github.com/Chelsea-19/OrphanCure-AI/actions/workflows/verify.yml/badge.svg)](https://github.com/Chelsea-19/OrphanCure-AI/actions)

---

## Why this problem matters

Biomedical agents frequently attach real PMIDs to claims whose cited abstract only mentions the drug or disease as background context—or does not support the claim at all. Historical automated pipelines often conflated unchecked citations with unsupported claims or dropped negative judgments when no supporting quote existed. **OrphanCure-AI** separates deterministic quote verification from model-assisted semantic evaluation and preserves exact denominators, invalid responses, and failure modes.

> **Evaluation Scope Disclaimer**: All automated LLM judge runs are strictly **model-assisted evaluations** (`MODEL_ASSISTED`, `human_expert_validation: false`). Model agreement is NOT human clinical accuracy or expert adjudication. Research and education only.

## Key contributions

- **Frozen 50-Pair Evidence Audit & Explorer (`scripts/build_audit.py`)**: Replays 50 paired drug–disease reports without API keys (preserving deterministic manifest hash `0fb0194c1dc5`), exposing quote matches, partial runs, zero-claim completions, and pair-clustered bootstrap 95% CIs (`+0.0244`, CI `[-0.0732, +0.1220]`).
- **Rate-Limited NCBI E-Utilities Private Cache (`evidence_review/pubmed_snapshot.py`)**: Fetches, deduplicates, hashes, and version-freezes PubMed abstracts locally in gitignored `private_cache/` (`129/130` resolved; `1` real missing PMID `30947390` recorded; zero raw publisher abstracts committed).
- **Hardened v2 Judge Reliability & 10-Category Failure Taxonomy (`evidence_review/hardened_judge.py`)**: Diagnosed why v1 `contracts.py` converted `UNSUPPORTED` + empty-quote judgments into `MISSING_QUOTE` (`9/24` Gemini, `11/24` Qwen), and added a 10-category taxonomy (`technical_failure` vs. `semantic_uncertainty` vs. `inadequate_evidence`), explicit `UNSUPPORTED` (`NO_SUPPORTING_QUOTE`) recording, and max-1 controlled format-repair retry reporting `first_pass_coverage` separately from `retry_assisted_coverage`.
- **Independent 36-Task Blinded Split (`audit/blind_v2_36_manifest.json`)**: Strictly disjoint from `pilot.json` and v1 `blind24`, with SHA-256 frozen inputs and zero arm/verifier leakage.

## System architecture

![OrphanCure-AI Architecture](./docs/assets/architecture.svg)

---

## Results

![OrphanCure-AI Judge Reliability v1 vs v2](./docs/assets/judge_reliability_results.svg)

### 1. Frozen 50-Pair Paired Audit (Historical Baseline — `MEASURED` Replay)

<!-- metrics -->
| Frozen reports | Full | Historical bypass |
|---|---:|---:|
| Completed | 42 | 41 |
| Partial | 8 | 9 |
| Completed without claims | 16 | 15 |
| Reports with claims | 26 | 26 |
| Claims with a PMID / claims | 59 / 62 | 62 / 66 |
| Proxy F1 on own completions | 0.533 | 0.553 |
| Proxy F1 on joint completions | 0.545 | 0.553 |
| Correct on joint completions | 21 / 41 | 20 / 41 |
<!-- end -->

Only three predictions differed across the 41 joint completions (`21/41` vs `20/41`, exact McNemar `p = 1.00`; pair-clustered 1,000-resample bootstrap delta `+0.0244`, 95% CI `[-0.0732, +0.1220]`). Earlier reports counted unchecked bypass claims as unsupported; the audited explorer separates quote checks from semantic support. Try the [source match](https://orphancure-ai.web.app/#repodb_0f3a4d1dcb0d3feb/full), [evidence gap](https://orphancure-ai.web.app/#repodb_3ab2a1d014ffd529/full), or [incomplete run](https://orphancure-ai.web.app/#repodb_1f67590639394d16/full).

### 2. Historical v1 Blind Multi-LLM Audit (`audit/multi_llm_blind_eval_24.json` — `MEASURED`, `MODEL_ASSISTED`)

Audited **24 blinded claim–citation tasks** (12 pairs × 2 arms, excluding `pilot.json`) with two independent model families (`human_expert_validation: false`):

| Judge / Check (`n=24` blinded tasks) | Valid Coverage | Recorded Labels / Scopes | Non-Recorded (`MISSING_QUOTE` / `QUOTE_MISMATCH`) | Latency P50 / Cost |
| :--- | :---: | :--- | :---: | :--- |
| Deterministic Exact Quote Check | `24/24` abstracts | `20/24` verbatim matched | `4` mismatch | `< 1 ms` (local) |
| Judge A: `gemini-3.5-flash-lite` | **58.3% (`14/24`)** | `14 SUPPORTED` (`12 DIRECT`, `2 BACKGROUND`) | `9` / `1` | `2,656 ms` · `$0.00172` |
| Judge B: `Qwen/Qwen2.5-7B-Instruct` (Colab L4) | **50.0% (`12/24`)** | `12 SUPPORTED` (`9 DIRECT`, `3 BACKGROUND`) | `11` / `1` | `2,976 ms` · `14.68 GB VRAM` |

- **Jointly Evaluable Coverage & Agreement**: Only **`10/24` (`41.7%`)** tasks were jointly evaluable. Among those 10 jointly evaluable cases (NOT all 24), raw `(label, scope)` agreement was **`8/10` (`80.0%`)** with chance-corrected **Cohen's κ = `-0.1111`** (`p_e = 0.82`; label-only κ = `null/undefined` because recorded labels collapsed to 100% `SUPPORTED`).
- **Quote vs. Semantic Divergence**: 5 tasks had verbatim matched quotes yet were labeled `BACKGROUND` rather than `DIRECT` by at least one judge. Unblinded joint `DIRECT SUPPORTED` counts were identical across arms (`4/12` full vs `4/12` no_verifier).

### 3. Hardened v2 Blind Evaluation (`n=36` Independent Tasks — `PARTIAL`: Judge A `MEASURED`, Judge B `NOT_RUN`)

After fixing the v1 `UNSUPPORTED` empty-quote censoring defect in `evidence_review/hardened_judge.py` (while leaving v1 `contracts.py` untouched for backward audit compatibility), we ran Judge A (`gemini-3.5-flash-lite`, `response_json_schema`) on **36 strictly disjoint blinded tasks** (`audit/v2_judge_a_gemini_36.json`):

- **Judge A First-Pass Valid Coverage**: **`36/36` (`100.0%`)** (vs. `14/24 = 58.3%` in v1) · **Retry-Assisted Coverage**: `36/36` (`100.0%`, `0` retries triggered, `+$0.000000`, `0` remaining failures).
- **Judge A Label & Scope Distribution (`n=36`)**: `33 SUPPORTED`, **`2 UNSUPPORTED`** (`1 NO_SUPPORTING_QUOTE`, `1 CONTEXTUAL_QUOTE_MATCH`), **`1 CONTRADICTED`**, `0 INDETERMINATE`; scopes: `18 DIRECT`, `16 BACKGROUND`, `1 NARROWER`, `1 UNCLEAR`.
- **Telemetry**: `returned_model_versions: ["gemini-3.5-flash-lite"]`, `29,587` tokens (`27,340 in + 2,247 out`), P50 `1,268.8 ms`, P95 `2,305.1 ms`, estimated cost `$0.003633` (`ESTIMATED`).
- **Judge B (`Qwen/Qwen2.5-7B-Instruct`, Colab L4)**: **`NOT_RUN`** (self-contained notebook [notebooks/04_orphancure_qwen_judge_v2.ipynb](./notebooks/04_orphancure_qwen_judge_v2.ipynb) and merge script `scripts/finalize_v2_blind_eval.py` ready; awaiting next Colab L4 session).

---

## Failure cases

Full forensic analysis is documented in [docs/judge_reliability_audit.md](./docs/judge_reliability_audit.md):
1. **v1 `MISSING_QUOTE` Censoring (`9/24` Gemini, `11/24` Qwen)**: `evidence_review/contracts.py` rejected any `label != "INDETERMINATE"` with an empty quote, silently discarding legitimate `UNSUPPORTED` judgments and collapsing label prevalence to `p_e = 1.0`.
2. **Negative Cohen's Kappa (`κ = -0.1111`) Despite `8/10` Raw Agreement**: High single-class prevalence (`p_e = 0.82`) meant two `DIRECT` vs `BACKGROUND` disagreements (`2137a6360440`, `6ccac2cfab2d`) drove κ negative.
3. **Real Missing PubMed Record**: `PMID 30947390` returned empty abstract text from NCBI E-utilities (`129/130` cached) and is recorded explicitly as `MISSING_ABSTRACT` / `inadequate_evidence`.

---

## Quickstart

Python 3.11, zero API calls required for replay and unit tests:

```bash
python -m scripts.build_audit
python -m pytest tests/test_evidence_review.py tests/test_hardened_judge.py -v
python -m evidence_review --packet audit/blind.json
python -m app.evaluation.heldout_stats
python -m http.server 8080 --directory build/site
```

Optional local UIs:
- `streamlit run app/main.py` (research UI; see [docs/api_setup.md](./docs/api_setup.md) before enabling live calls)
- `streamlit run app/ui/spot_check.py` (optional human spot-check queue over disagreement cases)

## Reproduce the benchmark

1. **Judge A v2 (`gemini-3.5-flash-lite`)**: `python -m scripts.run_v2_judge_a_gemini` (requires `GEMINI_API_KEY` in gitignored `.env` and local `private_cache/` PubMed snapshot).
2. **Judge B v2 (`Qwen/Qwen2.5-7B-Instruct`, Colab L4)**: Run [notebooks/04_orphancure_qwen_judge_v2.ipynb](./notebooks/04_orphancure_qwen_judge_v2.ipynb) on `private_cache/blind_v2_36_tasks.json`, then merge with `python -m scripts.finalize_v2_blind_eval --judge-b <path>`.

## Engineering decisions & limitations

- **Backward-compatible audit invariance**: `evidence_review/hardened_judge.py` extends the v2 protocol without mutating `evidence_review/contracts.py`, keeping the frozen 50-pair audit hash (`0fb0194c1dc5`) strictly reproducible.
- **No independent human expert validation**: Neither v1 nor v2 includes two independent human biomedical reviewers; outputs are strictly model-assisted (`human_expert_validation: false`).
- **License & privacy hygiene**: Raw PubMed abstracts live exclusively in gitignored `private_cache/`; never submit patient data.

## Roadmap

- Complete Colab L4 execution of Judge B (`04_orphancure_qwen_judge_v2.ipynb`) on the 36-task v2 split and publish the merged 4×4 confusion matrix and pair-clustered CIs.
- Sync updated static explorer bundle to Firebase Hosting (`orphancure-ai.web.app`).

## References and licenses

- Open Targets Platform, NCBI PubMed E-utilities, repoDB historical proxy labels.
- Research and education only. Model statements can be wrong; proxy labels and citation checks do not establish clinical safety or efficacy.
