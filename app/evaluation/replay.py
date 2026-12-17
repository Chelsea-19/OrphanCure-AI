"""Rebuild the public benchmark from committed reports, without the LLM or raw caches."""

import csv
import hashlib
import json
import re
from collections import Counter
from math import comb
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "eval_results/full_pipeline_scaled_50"
REV = "f0d7fd63b517a88cfcddb8b14456b8bb7c72f30e"
ARMS = ("full", "no_verifier")
LABELS = ("positive", "negative_or_failed")


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def key(value):
    return digest("oc-v2/" + value)


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def read_arm(folder, mode, manifest):
    def read(path):
        text = path.read_text(encoding="utf-8")
        manifest[path.relative_to(folder).as_posix()] = digest(text)
        return text

    rows = {}
    for row in csv.DictReader(read(folder / f"per_pair_results_{mode}.csv").splitlines()):
        pid = row["pair_id"]
        require(re.fullmatch("repodb_[a-f0-9]{16}", pid) and pid not in rows, f"Invalid or duplicate ID {pid}")
        require(row["mode"] == mode and row["expected_label"] in LABELS, pid)
        complete = row["status"] == "completed"
        require(complete or row["status"] == "partial_success", pid)
        require(row["predicted_label"] in LABELS if complete else not row["predicted_label"], pid)
        report = read(folder / "reports" / mode / f"{pid}.md")
        for field, value in (("Drug", row["drug_name"]), ("Disease", row["disease_name"]),
                             ("Mode", mode), ("Status", row["status"])):
            require(f"- {field}: {value}" in report.splitlines(), f"{pid} {field}")
        require(report.splitlines()[0].endswith(pid), pid)
        body = json.loads(report.split("```json\n", 1)[1].split("\n```")[0])
        sections = body.get("sections", {})
        require(bool(sections) == complete, f"{pid} completion mismatch")
        claims = sections.get("10_claim_evidence_table", {}).get("claims", [])
        entries = sections.get("11_provenance_appendix", {}).get("entries", [])
        refs = {e["claim_id"]: e["paper_evidence"] for e in entries}
        require(len(claims) == int(row["n_claims"]) == len(entries) == len(refs), pid)
        require({c["claim_id"] for c in claims} == refs.keys(), pid)
        items = []
        for c in claims:
            status = c["verification_status"]
            require(status in ("VERIFIED", "PARTIALLY_VERIFIED", "UNVERIFIED"), pid)
            if mode == "no_verifier":
                require(status == "UNVERIFIED", pid)
            citations = refs[c["claim_id"]]
            require(len(citations) == c["citation_count"], pid)
            items.append(dict(id=c["claim_id"], text=c["statement"], trace=status if mode == "full" else "SKIPPED",
                              citations=[dict(pmid=e["pmid"], snippet=e["snippet"],
                                              check=e["verification"] if mode == "full" else "SKIPPED",
                                              error=e.get("error")) for e in citations]))
        require(sum(c["trace"] == "VERIFIED" for c in items) == int(row["n_verified_claims"]), pid)
        run = dict(complete=complete, label=row["predicted_label"] or None, error=row["error_message"],
                   retrieved=sections.get("5_literature_evidence_summary", {}).get("total_retrieved"),
                   targets=int(row["n_opentargets_evidence_items"]), claims=items,
                   reruns=body.get("metadata", {}).get("reruns"), seconds=round(float(row["runtime_seconds"]), 2))
        rows[pid] = (dict(id=pid, drug=row["drug_name"], disease=row["disease_name"], proxy=row["expected_label"]), run)
    return rows


def score(pairs, mode):
    counts = Counter()
    for p in pairs:
        run = p[mode]
        if run["complete"]:
            counts[("t" if p["proxy"] == run["label"] else "f") + ("p" if run["label"] == "positive" else "n")] += 1
    tp, tn, fp, fn = [counts[k] for k in ("tp", "tn", "fp", "fn")]
    return dict(n=sum(counts.values()), correct=tp + tn, tp=tp, tn=tn, fp=fp, fn=fn,
                f1=2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None)


def summarize(pairs):
    common = [p for p in pairs if all(p[m]["complete"] for m in ARMS)]
    summary = dict(total=len(pairs), joint=len(common),
                   bothClaims=sum(all(p[m]["claims"] for m in ARMS) for p in pairs))
    wins = []
    for m in ARMS:
        runs = [p[m] for p in pairs]
        claims = [c for r in runs for c in r["claims"]]
        summary[m] = dict(all=score(pairs, m), paired=score(common, m), claims=len(claims),
                          cited=sum(any(str(e["pmid"]).isdigit() for e in c["citations"]) for c in claims),
                          withClaims=sum(bool(r["claims"]) for r in runs),
                          empty=sum(r["complete"] and not r["claims"] for r in runs),
                          partial=sum(not r["complete"] for r in runs), trace=dict(Counter(c["trace"] for c in claims)))
        wins.append(sum(p[m]["label"] == p["proxy"] and p[ARMS[0]]["label"] != p[ARMS[1]]["label"] for p in common))
    n = sum(wins)
    summary["wins"] = wins
    summary["exactP"] = round(min(1, 2 * sum(comb(n, k) for k in range(min(wins) + 1)) / 2**n), 5)
    return summary


def packet(pairs):
    eligible = [p for p in pairs if all(p[m]["complete"] and p[m]["claims"] for m in ARMS)]
    tasks = {}
    for pair in sorted(eligible, key=lambda p: key(p["id"]))[:3]:
        for m in ARMS:
            c = pair[m]["claims"][0]
            task = key(pair["id"] + m)[:10]
            tasks[task] = dict(statement=c["text"], pmid=c["citations"][0]["pmid"] if c["citations"] else None)
    return dict(sorted(tasks.items()))


def load(folder=DATA):
    manifest = {}
    arms = {m: read_arm(folder, m, manifest) for m in ARMS}
    require(arms["full"].keys() == arms["no_verifier"].keys(), "Unpaired IDs")
    pairs = []
    for pid, (identity, run) in arms["full"].items():
        other, bypass = arms["no_verifier"][pid]
        require(identity == other, f"Label or entity drift {pid}")
        pairs.append(dict(**identity, full=run, no_verifier=bypass))
    require(len(pairs) == 50, "Expected frozen 50-pair sample")
    return pairs, manifest
