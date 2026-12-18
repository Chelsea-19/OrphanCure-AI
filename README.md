# OrphanCure AI

[**Explore the evidence**](https://orphancure-ai.web.app/) · [GitHub Pages mirror](https://chelsea-19.github.io/OrphanCure-AI/) · [Evaluation protocol](docs/audit.md) · [Machine-readable results](audit/summary.json) · [CI](https://github.com/Chelsea-19/OrphanCure-AI/actions)

**Can we tell when a biomedical agent has enough evidence to answer?** OrphanCure links generated claims to PubMed records and separates three questions. Did a quote match? Does the abstract support the statement? Did the prediction agree with a historical repoDB label?

Try the [source match](https://orphancure-ai.web.app/#repodb_0f3a4d1dcb0d3feb/full), [evidence gap](https://orphancure-ai.web.app/#repodb_3ab2a1d014ffd529/full) or [incomplete run](https://orphancure-ai.web.app/#repodb_1f67590639394d16/full). Switch arms, inspect a claim, then follow its PMID or open the original report. The explorer runs on Google Cloud with Firebase Hosting and replays frozen outputs without a model key. [Check the deployed version](https://orphancure-ai.web.app/health.json).

## What the comparison shows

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

The full arm agrees with the proxy on one more shared pair, with slightly lower positive-class F1. Only three predictions differ (2 vs 1, two-sided exact McNemar p = 1.00). This small selected sample provides no clear evidence of a gain.

**Correction.** The historical bypass skipped verification, quality scoring after synthesis and retries. Earlier reports counted default unverified claims as unsupported. The old 100% figure cannot measure hallucinations. Of 62 full-arm claims, 48 matched all attached quotes, seven matched partially and seven remained unverified. All 66 bypass claims were unchecked. Semantic support across the cohort remains unknown.

An [AI review pilot](audit/pilot.json) examined the first cited abstract for six claims across three pairs. It illustrates scope errors and has no human adjudication. The original 20-pair run was a smoke test. The 50-pair run above is frozen. The 100-pair scaffold is unrun.

## Inside the system

- [Pipeline](app/orchestrator/pipeline.py) resolves entities and retrieves target and literature evidence before synthesis. Open Targets supplies target context. PrimeKG features belong to the separate graph benchmark.
- [Quality gate](app/orchestrator/quality_gate.py) scores the draft, schedules bounded retries and refreshes synthesis after retrieval changes. Future bypass runs retain the gate and skip the quote check.
- [Evidence verifier](app/verification/evidence_verifier.py) checks PMIDs and snippets without mutating draft claims. Missing trace evidence triggers abstention in the checked arm.
- [Evaluation](app/evaluation/claim_metrics.py) separates trace status, citation coverage and explicit support labels. [Replay](app/evaluation/replay.py) validates identities, tracks missingness and computes paired results from the original reports.
- [Independent evidence review](evidence_review/contracts.py) binds each claim + PMID + abstract snapshot via SHA-256 fingerprint, verifies verbatim quotes and evidence scope (`DIRECT` / `BACKGROUND` / `NARROWER` / `UNCLEAR`), computes dual-reviewer agreement, and supports verified report comparison (`--compare-reports`) plus opt-in stateless Gemini Interactions review (`store=False`) with token, latency, failure-rate, and cost telemetry.
- [PubMed E-utilities snapshot fetcher](evidence_review/pubmed_snapshot.py) fetches, deduplicates, rate-limits, logs missing PMIDs, and SHA-256 freezes abstracts into gitignored `private_cache/` (respecting NLM/publisher reuse terms; raw abstracts are never committed).
- [Model-assisted Multi-LLM Blind Evaluation](evidence_review/multi_judge.py) pairs Judge A (Gemini) and Judge B (open-source Qwen via [notebooks/03_orphancure_qwen_judge.ipynb](notebooks/03_orphancure_qwen_judge.ipynb)) with deterministic quote checks, computing Cohen's Kappa, Evidence Coverage, Abstention Rate, single-judge stability, and an optional local spot-check UI ([app/ui/spot_check.py](app/ui/spot_check.py)). Explicitly labeled **model-assisted evaluation — not human expert validation**.
- [Controlled ablation & uncertainty](app/evaluation/controlled_ablation.py) forks identical frozen drafts for citation-check ablation separately from end-to-end retry experiments, generates arm-masked dual-reviewer packets with disagreement queues, and computes pair-clustered bootstrap 95% CIs ([heldout_stats.py](app/evaluation/heldout_stats.py)).
- [LLM provider telemetry](app/services/llm_provider.py) records requested and returned model versions, enforces explicit call/cost budgets and timeouts, categorizes failures, and forbids silent fallback to substitute models by default.

The table describes the archived system. On the frozen 50-pair snapshot, pair-clustered bootstrap (1,000 resamples across the 41 joint completions) gives a paired accuracy difference (`full - no_verifier`) of `+0.0244` (95% CI `[-0.0732, +0.1220]`), confirming the historical sample cannot establish a significant gain. Live Gemini re-evaluation remains unrun without explicit credentials (`GEMINI_API_KEY`).

## Reproduce

Python 3.11, no API calls or dependencies required for replay. Run from the repository root.

```sh
python -m scripts.build_audit
python -m evidence_review --packet audit/blind.json
python -m app.evaluation.heldout_stats
python -m http.server 8080 --directory build/site
```

Open [localhost](http://localhost:8080). For development, install dependencies in a virtual environment and run the checks.

```sh
python -m pip install -r requirements-dev.txt
python -m pytest
```

The optional research UI runs with `streamlit run app/main.py`. See [API setup](docs/api_setup.md) before enabling live synthesis. Live retrieval and generation can incur costs. Never submit patient data. The two release directories and pre-audit reports are historical snapshots. The root application and evidence explorer are maintained here.

Research and education only. Model statements can be wrong. Proxy labels and citation checks do not establish safety or efficacy.
