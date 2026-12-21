# SciFact development baseline and citation checks

Python 3.11 or 3.12. Install the release and check the CLI.

```sh
python -m pip install https://github.com/Chelsea-19/OrphanCure-AI/releases/download/v1.2.0/orphancure_evidence-1.2.0-py3-none-any.whl
evidence-check --help
```

### External evidence baseline

Download the [SciFact release](https://scifact.s3-us-west-2.amazonaws.com/release/latest/data.tar.gz) from [AllenAI](https://github.com/allenai/scifact). Follow the upstream data terms. From a checkout install `python -m pip install ".[scifact]"` and run `python -m evidence_review.scifact data.tar.gz`. The loader checks the archive SHA-256 before reading. Only [aggregates](scifact-dev.json) are included.

| Dev measurement | Result |
|---|---:|
| At least one annotated document in top five, evidence claims only | 167/188 |
| Top sentence in annotated rationale, given gold document | 99/209 |
| Copied snippets matched / deliberately corrupted snippets rejected | 209/209 each |
| Polarity macro F1 given gold document vs training majority | 0.4200 vs 0.3977 |
| Abstained on claims without / with annotated evidence | 83/112 and 74/188 |

TF-IDF indexes the public corpus. Logistic regression fits train annotations for polarity (564 pairs) and evidence presence (top five similarities). The latter abstains on 157/300 claims. Absence of annotation cannot establish falsity. Gold documents make sentence and polarity scores conditional. Quote checks use a fixed contextual decision and a synthetic suffix. They cannot establish entailment. Development labels are external human annotations. This is a classical baseline, with no live Gemini run, independent rare-disease adjudication or clinical validation.
