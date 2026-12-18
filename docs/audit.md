# Evidence audit protocol

[Explorer](https://orphancure-ai.web.app/) · [Frozen inputs](https://github.com/Chelsea-19/OrphanCure-AI/tree/f0d7fd63b517a88cfcddb8b14456b8bb7c72f30e/eval_results/full_pipeline_scaled_50) · [Audit data](../audit/summary.json)

## What is measured?

| Unit | Observation | Limit |
|---|---|---|
| Drug–disease pair | Completion, label, positive-class F1 | Historical approval or failure is an imperfect proxy. A failed trial can have other explanations. |
| Claim | A numeric PMID attached, any quote status, or a skipped check | A citation can be present and irrelevant. |
| Claim and first abstract | Does the abstract support the statement at its stated scope? | Only six such links received an AI reading. |
| Patient outcome | Unmeasured | No clinical inference is warranted. |

The earlier 20-pair smoke run and unrun 100-pair scaffold are excluded. The [selector](../app/evaluation/scaled_selection.py) favors evidence-rich pairs and attempts label and split balance. These are selected cases spanning indications, not an independent rare-disease test population. The frozen sample includes both development and evaluation workflows in the project. No threshold was optimized here.

## Reconstructing the comparison

1. Hash both CSVs and 100 referenced reports after newline normalization. Use only the IDs from the CSVs. Extra files in the folders are outside the cohort. Check ID uniqueness, identical drug, disease and proxy, completion, report headers, claim counts and provenance links. Stop on drift.
2. Retain all 50 IDs. Count incomplete reports separately from completed reports with no claims. The latter still have predictions. Compute each arm's own positive F1 as 2TP / (2TP + FP + FN), then repeat on the intersection of completed IDs. Neither calculation imputes failures as negatives. Raw confusion counts are in the [summary](../audit/summary.json).
3. Of the 41 common completions, 19 are correct in both arms, 19 wrong in both, two correct only in full and one correct only in bypass. The exact two-sided McNemar test conditions on those three disagreements. A p-value of 1 is compatible with substantial uncertainty and does not establish equivalence.
4. Only 25 pairs have claims in both reports. The claim texts and counts can differ within a pair. Do not pair by claim position for a treatment-effect estimate. The historical bypass also removed the quality gate and retry path. Generation and retrieval were not held fixed.

## Correction and prospective contract

Legacy exports grouped `UNVERIFIED` with unsupported or contradicted claims. They also included partial runs in the completion pool. Historical CSVs are retained for reproduction. Disregard legacy unsupported-rate comparisons and figures, including those in the release archives.

- **Trace.** Verified means every attached quote passed the pipeline's normalized text check against its retrieved abstract. Partial and unverified describe weaker or missing matches. Bypassed checks are skipped. The browser replays archived statuses and snippets. It does not re-fetch the original retrieval corpus.
- **Support.** A separate decision can be supported, unsupported, contradicted or indeterminate. Absent decisions remain unreviewed. An unsupported rate requires explicit decisions. The denominator excludes unreviewed and indeterminate claims. Contradictions have their own count. The pilot evaluates individual citation links and is never promoted to whole-claim labels.
- **Missingness.** Zero claims imply undefined rates. Future summaries use completed rows for report means and count completed abstentions separately. Missing quote evidence can cause an abstention even when a model proposed a confident label. This change can cost coverage.
- **Control.** The new bypass preserves the same quality gate and retry budget, using the draft citation score. A checked run replaces that score with quote matches. Changed scores can still change downstream retries. For an isolated verifier study, freeze the same drafts, paper corpus and model configuration before branching. Record both verification outcomes and separate blinded support judgments. No new model benchmark is implied here.

## Abstract review pilot

Within the 25 eligible pairs, rank IDs by SHA-256 of `oc-v2/` plus pair ID and take the first three. Choose claim one and citation one in both arms. This favors prominent claims and excludes incomplete reports. The [masked packet](../audit/blind.json) omits the arm, generated status, score and proxy. Masking is procedural. The recipe is public, and a reviewer could infer the arm. A single AI reviewer read the cited abstracts separately from the logged quote checks.

| Decision | Rule |
|---|---|
| Supported | The abstract explicitly states the scoped assertion, including any uncertainty. Background statements qualify as textual support only. |
| Unsupported | The abstract is available but provides no relevant basis for the statement. |
| Contradicted | The abstract explicitly reports an incompatible result under comparable conditions. |
| Indeterminate | The evidence is ambiguous, unavailable or narrower than the assertion. |

[Recorded readings](../audit/pilot.json) contain three supported and three indeterminate judgments across six links to four abstracts. Follow the two [observational](https://pubmed.ncbi.nlm.nih.gov/41346006/) [cohorts](https://pubmed.ncbi.nlm.nih.gov/36305673/), the [case series](https://pubmed.ncbi.nlm.nih.gov/29516155/) and the [cell-line study](https://pubmed.ncbi.nlm.nih.gov/35346827/). The same case series supports a cautious possibility more clearly than a claim about multiple series and individual responses. The cell-line study illustrates a scope mismatch. No full-text or independent expert review was performed. Inter-reviewer disagreement is unmeasured. No cohort-wide support rate is estimated.

## Reproducible release

Run `python -m scripts.build_audit` from the repository root. CI compares the input manifest, masked tasks, metrics and README with the rebuild, then exercises both viewports and all 100 report views. Use `--refresh` only when reviewing a deliberate snapshot update, including source revision and pilot readings.

The public surface contains only a static projection of previously published records. It accepts no uploads or patient prompts and makes no calls to a model. The case hash stays in the browser. `health.json` records build identity, input revision and coverage. It reports static availability only. `audit.json` provides the same data as the interactive page.

The [primary deployment](https://orphancure-ai.web.app/) uses Firebase Hosting in Google Cloud project `orphancure-ai`. The [GitHub Pages mirror](https://chelsea-19.github.io/OrphanCure-AI/) publishes on successful main builds. To publish the same tested bundle to Firebase, run `firebase deploy --only hosting --project orphancure-ai` after building. The CLI login stays outside the repository. Compare [primary health](https://orphancure-ai.web.app/health.json) and [mirror health](https://chelsea-19.github.io/OrphanCure-AI/health.json) for the same release revision and run `node showcase/smoke.cjs` with `SITE_URL` set to each origin. Reverting the code and rebuilding restores an earlier release.
