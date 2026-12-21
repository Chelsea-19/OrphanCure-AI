# OrphanCure-AI

[SciFact development baseline and citation checks](docs/API.md) · [Install v1.2.0](https://github.com/Chelsea-19/OrphanCure-AI/releases/download/v1.2.0/orphancure_evidence-1.2.0-py3-none-any.whl)

**Biomedical evidence RAG & blind Multi-LLM citation audit platform** linking drug-repurposing claims to Open Targets and PubMed records—separating verbatim quote matching, abstract semantic support, and repoDB proxy agreement, backed by a frozen 50-pair audit, a local rate-limited NCBI E-utilities cache (`129/130` abstracts resolved), and a hardened 10-category judge reliability suite.

[Live Gemini review (invite only)](https://orphancure-lywqa2qzfa-as.a.run.app/) · [Public Evidence Explorer (Firebase)](https://orphancure-ai.web.app/) · [GitHub Pages Mirror](https://chelsea-19.github.io/OrphanCure-AI/) · [Judge Reliability Audit](./docs/judge_reliability_audit.md) · [Evaluation Protocol](./docs/audit.md) · [![CI](https://github.com/Chelsea-19/OrphanCure-AI/actions/workflows/verify.yml/badge.svg)](https://github.com/Chelsea-19/OrphanCure-AI/actions)

---

## Offline quick check

[Run in Google Colab](https://colab.research.google.com/github/Chelsea-19/OrphanCure-AI/blob/main/examples/quickstart.ipynb) · [Report a reproduction](https://github.com/Chelsea-19/OrphanCure-AI/issues/new?template=reproduction.md)

Check an offline citation judgment against an exact source snapshot using the v2 validator. Run from the repository root with Python 3.11.

```sh
python -m pip install .
evidence-check examples/input.jsonl
```

Use licensed text. Offsets are Python indices with an exclusive end. A match verifies wording only.

[Input example](examples/input.jsonl) · [Releases](https://github.com/Chelsea-19/OrphanCure-AI/releases) · [Contribute](CONTRIBUTING.md)

Import `check` from `evidence_review.batch` and pass a dictionary matching the example. The command reads JSON Lines from a path or stdin. Empty input or malformed records exit 1. Inspect each result for domain failures. The wheel covers offline checks. The demo assets stay in the source repository.

## Try a live review

Select one of six claims from the frozen audit and a linked PMID. The [Cloud Run agent](https://orphancure-lywqa2qzfa-as.a.run.app/) retrieves an open abstract from Europe PMC, checks identity and license, requests a fresh Gemini judgment, and checks scope and verbatim spans with the v2 validator. It may retry once for a repairable error. A quotation match establishes wording only. This single-model demonstration does not update the frozen benchmark. [Runtime and access](live/README.md)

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

### 3. Hardened v2 Dual-LLM Blind Evaluation (`n=36` Strictly Disjoint Tasks — `MEASURED`, `MODEL_ASSISTED`)

After fixing the v1 `UNSUPPORTED` empty-quote censoring defect in `evidence_review/hardened_judge.py` (while leaving v1 `contracts.py` untouched for backward audit compatibility), we ran **both** Judge A (`gemini-3.5-flash-lite`) and Judge B (`Qwen/Qwen2.5-7B-Instruct@a09a3545`, Colab L4 BF16) on **36 strictly disjoint blinded tasks** (`10` pairs, zero overlap with `pilot.json` and v1 `blind24`; merged redacted report in [audit/multi_llm_blind_eval_v2_36.json](./audit/multi_llm_blind_eval_v2_36.json)):

| Judge (`n=36` independent tasks) | First-Pass Valid | Retry-Assisted Valid (max 1) | Labels (`SUP` / `UNSUP` / `CON` / `IND`) | Remaining Technical Failures | Latency P50 / Resource |
| :--- | :---: | :---: | :---: | :--- | :--- |
| Judge A: `gemini-3.5-flash-lite` | **36/36 (100.0%)** | 36/36 (100.0%, `0` retries) | `33 / 2 / 1 / 0` | `0` (`0 MISSING_QUOTE`) | `1,268.8 ms` · `$0.003633` |
| Judge B: `Qwen/Qwen2.5-7B-Instruct` (L4 BF16) | **23/36 (63.9%)** | 23/36 (63.9%, `0/13` recovered) | `20 / 3 / 0 / 0` | `7 INVALID_JSON`, `6 QUOTE_MISMATCH` (`0 MISSING_QUOTE`) | `3,919.0 ms` · `14,767.2 MB VRAM` |

- **Elimination of `MISSING_QUOTE` Censoring**: Both judges dropped to **`0/36` `MISSING_QUOTE`** (down from `9/24` and `11/24` in v1), expanding **jointly evaluable coverage from `41.7%` (`10/24`) to `63.9%` (`23/36`)** (pair-clustered 95% CI `[46.9%, 83.3%]`).
- **Dual-Judge Agreement on Jointly Evaluable Subset (`n=23/36`, `10` pair clusters)**:
  - **Raw Label Agreement**: **`78.3%` (`18/23`)** (95% CI `[56.5%, 96.0%]`), **Label Cohen's κ = `+0.0650`** (`p_e = 0.7675`, 95% CI `[-0.1619, +0.3030]` — no longer degenerate `null`).
  - **Raw `(Label, Scope)` Agreement**: **`52.2%` (`12/23`)** (95% CI `[30.0%, 71.4%]`), **`(Label, Scope)` Cohen's κ = `+0.2792`** (`p_e = 0.3365`, 95% CI **`[+0.0751, +0.5140]`**, statistically above chance).
  - **Disagreement Queue**: `11` disagreements surfaced for optional human spot-checking ([app/ui/spot_check.py](./app/ui/spot_check.py)); post-hoc unblinding again showed identical arm counts (**`3/18` vs `3/18`** joint `DIRECT SUPPORTED`, **`9/18` vs `9/18`** joint `SUPPORTED`).
- **Honest Finding on Greedy Retry**: Under deterministic greedy decoding (`do_sample=False`), max-1 text-feedback format-repair retry on `Qwen2.5-7B-Instruct` recovered **`0/13`** technical failures (`12,093` additional retry tokens) — demonstrating that grammar-constrained JSON decoding is needed rather than plain-text retry prompts.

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

- Add grammar-constrained JSON decoding (e.g., Outlines / vLLM structured outputs) for open-source Judge B to eliminate the `7/36` `INVALID_JSON` failures.
- Sync updated static explorer bundle to Firebase Hosting (`orphancure-ai.web.app`).

## References and licenses

- Open Targets Platform, NCBI PubMed E-utilities, repoDB historical proxy labels.
- Research and education only. Model statements can be wrong; proxy labels and citation checks do not establish clinical safety or efficacy.
