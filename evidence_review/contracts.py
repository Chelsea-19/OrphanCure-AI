"""Bind one proposed judgment to one exact statement and one source snapshot."""
import hashlib
import json
from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Judgment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    label: Literal["SUPPORTED", "UNSUPPORTED", "CONTRADICTED", "INDETERMINATE"]
    quote: str = Field(max_length=500)
    scope: Literal["DIRECT", "BACKGROUND", "NARROWER", "UNCLEAR"]


def fingerprint(value):
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def parse_json(text):
    def unique(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result
    return json.loads(text, object_pairs_hook=unique)


def compile_tasks(packet, abstracts):
    if not isinstance(packet, dict) or not packet:
        raise ValueError("Empty or invalid review packet")
    if not isinstance(abstracts, dict):
        raise ValueError("Expected a PMID to abstract mapping")
    tasks = {}
    for key, claim in packet.items():
        if not key or not isinstance(claim, dict) or set(claim) != {"pmid", "statement"}:
            raise ValueError("Expected masked statement and PMID only")
        pmid, statement = claim["pmid"], claim["statement"]
        if not isinstance(pmid, str) or not pmid.isascii() or not pmid.isdigit():
            raise ValueError("Expected a numeric PMID string")
        if not isinstance(statement, str) or not statement.strip():
            raise ValueError("Missing statement")
        abstract = abstracts.get(pmid, "")
        if not isinstance(abstract, str):
            raise ValueError("Invalid source")
        tasks[key] = {**claim, "abstract": abstract}
    return tasks


def evaluate(tasks, proposed, reviewer):
    if not isinstance(proposed, dict) or proposed.keys() - tasks.keys():
        raise ValueError("Unexpected task IDs")
    rows = {}
    for key, payload in tasks.items():
        row = rows[key] = {"fingerprint": fingerprint(payload), "status": "MISSING_REVIEW"}
        abstract = payload["abstract"]
        if not abstract.strip():
            row["status"] = "NO_ABSTRACT"
            continue
        if key not in proposed:
            continue
        proposal = proposed[key]
        if not isinstance(proposal, dict) or set(proposal) != {"fingerprint", "decision"}:
            row["status"] = "INVALID_FORMAT"
            continue
        if proposal["fingerprint"] != row["fingerprint"]:
            row["status"] = "STALE_INPUT"
            continue
        try:
            decision = Judgment.model_validate(proposal["decision"])
        except ValueError:
            row["status"] = "INVALID_FORMAT"
            continue
        quote = decision.quote.strip()
        if not quote and decision.label != "INDETERMINATE":
            row["status"] = "MISSING_QUOTE"
            continue
        if quote and quote not in abstract:
            row["status"] = "QUOTE_MISMATCH"
            continue
        if decision.label in ("SUPPORTED", "CONTRADICTED") and decision.scope in ("NARROWER", "UNCLEAR"):
            row["status"] = "SCOPE_REVIEW"
            continue
        row.update(status="RECORDED", label=decision.label, scope=decision.scope)
        if quote:
            start = abstract.index(quote)
            row["span"] = [start, start + len(quote)]
    return {"reviewer": reviewer, "rows": rows,
            "statuses": dict(Counter(r["status"] for r in rows.values()))}


VALID_STATUSES = {
    "RECORDED",
    "NO_ABSTRACT",
    "MISSING_REVIEW",
    "INVALID_FORMAT",
    "STALE_INPUT",
    "MISSING_QUOTE",
    "QUOTE_MISMATCH",
    "SCOPE_REVIEW",
}
VALID_LABELS = {"SUPPORTED", "UNSUPPORTED", "CONTRADICTED", "INDETERMINATE"}
VALID_SCOPES = {"DIRECT", "BACKGROUND", "NARROWER", "UNCLEAR"}


def validate_verified_report(report):
    """Validate an already-verified (redacted) report before report-to-report comparison."""
    if not isinstance(report, dict) or not {"reviewer", "rows", "statuses"} <= set(report):
        raise ValueError("Invalid verified report structure")
    if not isinstance(report["reviewer"], str) or not report["reviewer"].strip():
        raise ValueError("Missing reviewer identifier")
    rows = report["rows"]
    if not isinstance(rows, dict) or not rows:
        raise ValueError("Empty or invalid report rows")
    for key, row in rows.items():
        if not isinstance(key, str) or not isinstance(row, dict):
            raise ValueError("Invalid report row")
        if "fingerprint" not in row or not isinstance(row["fingerprint"], str):
            raise ValueError("Missing row fingerprint")
        status = row.get("status")
        if status not in VALID_STATUSES:
            raise ValueError(f"Unknown row status: {status}")
        if status == "RECORDED":
            if row.get("label") not in VALID_LABELS or row.get("scope") not in VALID_SCOPES:
                raise ValueError("Invalid recorded judgment in report")
    return report


def compare(a, b):
    validate_verified_report(a)
    validate_verified_report(b)
    if a["reviewer"] == b["reviewer"]:
        raise ValueError("Use distinct reviewer identifiers")
    if a["rows"].keys() != b["rows"].keys():
        raise ValueError("Packet mismatch")
    disagreements, missing = [], []
    for key, left in a["rows"].items():
        right = b["rows"][key]
        if left["fingerprint"] != right["fingerprint"]:
            raise ValueError("Claim or abstract changed")
        if left["status"] != "RECORDED" or right["status"] != "RECORDED":
            missing.append(key)
        elif (left["label"], left["scope"]) != (right["label"], right["scope"]):
            disagreements.append(key)
    n = len(a["rows"]) - len(missing)
    return {"n_total": len(a["rows"]), "n_joint": n, "unpaired_ids": missing,
            "disagreement_ids": disagreements, "label_scope_agreement": 1 - len(disagreements) / n if n else None}
