"""Offline SciFact evidence baseline. Only aggregate metrics leave the evaluator."""
import hashlib
import json
from pathlib import Path
import sys
import tarfile

from .hardened_judge import evaluate_v2_attempt

SHA = "11c621288d41ac144d29b13b0f8503b3820b7d6e8b1f6ff24dff335c196d76be"


def load(path):
    if hashlib.sha256(Path(path).read_bytes()).hexdigest() != SHA:
        raise ValueError("Unexpected archive digest")
    with tarfile.open(path) as archive:
        return [[json.loads(line) for line in archive.extractfile("data/" + name + ".jsonl")]
                for name in ("corpus", "claims_train", "claims_dev")]


def evaluate(path):
    import numpy as np
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import balanced_accuracy_score, f1_score

    corpus, train, dev = load(path)
    docs = {str(r["doc_id"]): r for r in corpus}
    ids = list(docs)
    vectorizer = TfidfVectorizer(stop_words="english", sublinear_tf=True)
    matrix = vectorizer.fit_transform(d["title"] + " " + " ".join(d["abstract"]) for d in corpus)
    rank, top, exact, rejected = [], [], [], []
    train_pairs = {(r["claim"].casefold(), doc) for r in train for doc in r["evidence"]}

    def pairs(rows, test):
        examples, labels = [], []
        for row in rows:
            if not row["evidence"]:
                continue
            query = vectorizer.transform([row["claim"]])
            if test:
                idx = np.argsort(-(matrix @ query.T).toarray().ravel(), kind="stable")
                rank.append(min(i + 1 for i, j in enumerate(idx) if ids[j] in row["evidence"]))
            for doc, annotations in row["evidence"].items():
                sentences = docs[doc]["abstract"]
                gold = {i for a in annotations for i in a["sentences"]}
                polarities = {a["label"] for a in annotations}
                if len(polarities) != 1:
                    raise ValueError("Conflicting labels")
                k = int((vectorizer.transform(sentences) @ query.T).toarray().argmax())
                if test:
                    top.append(k in gold)
                    task = dict(statement=row["claim"], abstract=" ".join(sentences), source_id=doc)
                    decision = dict(label="UNSUPPORTED", scope="UNCLEAR", quote=sentences[k][:480])
                    exact.append(evaluate_v2_attempt(task, parsed_decision=decision)["quote_status"] == "CONTEXTUAL_QUOTE_MATCH")
                    decision["quote"] += " [corrupted]"
                    rejected.append(evaluate_v2_attempt(task, parsed_decision=decision)["failure_category"] == "QUOTE_MISMATCH")
                    if (row["claim"].casefold(), doc) in train_pairs:
                        continue
                examples.append(row["claim"] + " [SEP] " + sentences[k])
                labels.append(next(iter(polarities)))
        return examples, labels

    x, y = pairs(train, False)
    z, target = pairs(dev, True)
    features = TfidfVectorizer(ngram_range=(1, 2), min_df=2)
    model = LogisticRegression(class_weight="balanced", random_state=0).fit(features.fit_transform(x), y)
    predictions = model.predict(features.transform(z))
    majority = [max(set(y), key=y.count)] * len(z)
    def confidence(rows):
        scores = (vectorizer.transform(r["claim"] for r in rows) @ matrix.T).toarray()
        return np.sort(scores, axis=1)[:, -5:]

    detector = LogisticRegression(class_weight="balanced", random_state=0).fit(
        confidence(train), [bool(r["evidence"]) for r in train])
    has_evidence = np.array([bool(r["evidence"]) for r in dev])
    abstain = ~detector.predict(confidence(dev))
    return dict(abstentions=int(abstain.sum()), no_evidence_abstained=int((abstain & ~has_evidence).sum()),
                evidence_abstained=int((abstain & has_evidence).sum()), archive_sha256=SHA, dev_claims=len(dev), evidence_claims=len(rank),
                no_evidence_excluded=len(dev)-len(rank), hits_at_5=sum(i <= 5 for i in rank),
                gold_document_pairs=len(top), rationale_top1=sum(top), exact_matches=sum(exact),
                corrupt_rejections=sum(rejected), train_pairs=len(x), evaluated_pairs=len(z),
                same_claim_document_excluded=len(top)-len(z),
                polarity_macro_f1=round(float(f1_score(target, predictions, average="macro")), 4),
                majority_macro_f1=round(float(f1_score(target, majority, average="macro")), 4),
                polarity_balanced_accuracy=round(float(balanced_accuracy_score(target, predictions)), 4))


if __name__ == "__main__":
    print(json.dumps(evaluate(sys.argv[1]), indent=2))

