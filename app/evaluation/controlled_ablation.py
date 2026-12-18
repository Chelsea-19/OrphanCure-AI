"""Controlled same-draft citation ablation, separate end-to-end retry logging, and blinded review queues."""

from __future__ import annotations

import copy
import hashlib
import json
import random
from collections import Counter
from typing import Any, Callable

from app.evaluation.claim_metrics import measure_claims
from app.evaluation.replay import ARMS
from app.models.state import UnifiedRunState
from app.verification.evidence_verifier import EvidenceVerifier
from evidence_review.contracts import compare, validate_verified_report


def canonical_digest(payload: Any) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def build_controlled_ablation_manifest(
    *,
    draft_claims: list[dict[str, Any]],
    candidate_papers: list[dict[str, Any]],
    config_snapshot: dict[str, Any],
    pair_id: str,
) -> dict[str, Any]:
    """Freeze identical draft claims, candidate papers, and config before toggling only citation checks."""
    if not pair_id or not isinstance(pair_id, str):
        raise ValueError("pair_id must be a non-empty string")
    frozen_input = {
        "pair_id": pair_id,
        "draft_claims": draft_claims,
        "candidate_papers": candidate_papers,
        "config_snapshot": config_snapshot,
    }
    input_sha256 = canonical_digest(frozen_input)
    return {
        "experiment_type": "same_draft_citation_ablation",
        "pair_id": pair_id,
        "input_sha256": input_sha256,
        "arms": {
            "citation_check_on": {
                "input_sha256": input_sha256,
                "verify_citations": True,
                "allow_retries": False,
            },
            "citation_check_off": {
                "input_sha256": input_sha256,
                "verify_citations": False,
                "allow_retries": False,
            },
        },
    }


def run_same_draft_citation_ablation(
    frozen_state: UnifiedRunState,
    *,
    pair_id: str,
    config_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fork one frozen UnifiedRunState into two arms differing solely in citation verification."""
    cfg = config_snapshot or {}
    draft_dump = [c.model_dump(mode="json") for c in frozen_state.draft_claims]
    papers_dump = [p.model_dump(mode="json") for p in frozen_state.papers]
    manifest = build_controlled_ablation_manifest(
        draft_claims=draft_dump,
        candidate_papers=papers_dump,
        config_snapshot=cfg,
        pair_id=pair_id,
    )

    on_state = copy.deepcopy(frozen_state)
    EvidenceVerifier(on_state).verify_all()
    on_claims = [c.model_dump(mode="json") for c in on_state.verified_claims]

    # Off arm does NOT mark unverified claims as UNSUPPORTED; it records SKIPPED explicitly.
    off_state = copy.deepcopy(frozen_state)
    off_claims = [
        {
            **c.model_dump(mode="json"),
            "verification_status": "SKIPPED",
        }
        for c in off_state.draft_claims
    ]

    return {
        "experiment_type": "same_draft_citation_ablation",
        "pair_id": pair_id,
        "input_sha256": manifest["input_sha256"],
        "manifest": manifest,
        "arms": {
            "citation_check_on": {
                "verify_citations": True,
                "n_claims": len(on_claims),
                "trace_statuses": dict(Counter(c["verification_status"] for c in on_claims)),
                "metrics": measure_claims(on_claims),
                "verification_summary": on_state.final_report.get("verification_summary", {}),
                "risk_flags": list(on_state.final_report.get("risk_flags", [])),
            },
            "citation_check_off": {
                "verify_citations": False,
                "n_claims": len(off_claims),
                "trace_statuses": dict(Counter(c["verification_status"] for c in off_claims)),
                "metrics": {
                    "n_claims": len(off_claims),
                    "n_skipped_claims": len(off_claims),
                    "citation_verified_rate": None,
                    "unsupported_claim_rate": None,
                },
                "verification_summary": {"status": "Skipped"},
                "risk_flags": [],
            },
        },
    }


def run_end_to_end_retry_experiment(
    *,
    pair_id: str,
    verify_citations: bool,
    max_reruns: int,
    step_fn: Callable[[int, bool], dict[str, Any]],
) -> dict[str, Any]:
    """Run an end-to-end retry experiment kept strictly separate from same-draft citation ablations.

    step_fn(attempt_index, verify_citations) returns a dict with keys:
      - gate_decision: "pass" | "rerun" | "abstain" | "error"
      - raw_output: Any
      - abstained: bool (optional)
    """
    if max_reruns < 0:
        raise ValueError("max_reruns must be non-negative")
    attempts = []
    final_decision = "error"
    abstained = False
    for attempt in range(max_reruns + 1):
        out = step_fn(attempt, verify_citations)
        decision = out.get("gate_decision", "error")
        abstained = bool(out.get("abstained", decision == "abstain"))
        attempts.append(
            {
                "attempt": attempt,
                "gate_decision": decision,
                "abstained": abstained,
                "raw_output": out.get("raw_output"),
            }
        )
        final_decision = decision
        if decision != "rerun":
            break
    else:
        final_decision = "max_reruns_reached"

    return {
        "experiment_type": "end_to_end_retry",
        "pair_id": pair_id,
        "verify_citations": verify_citations,
        "max_reruns": max_reruns,
        "retries_used": max(0, len(attempts) - 1),
        "final_decision": final_decision,
        "abstained": abstained,
        "attempts": attempts,
    }


def assert_separate_experiments(exp_a: dict[str, Any], exp_b: dict[str, Any]) -> None:
    """Guard against merging same-draft citation ablation and end-to-end retry experiments."""
    t_a, t_b = exp_a.get("experiment_type"), exp_b.get("experiment_type")
    if t_a != t_b:
        raise ValueError(f"Cannot combine distinct experiment types: {t_a!r} vs {t_b!r}")


def build_blinded_review_packet(
    pairs: list[dict[str, Any]],
    *,
    sample_seed: int = 42,
    max_pairs: int = 10,
    exclude_task_ids: set[str] | None = None,
) -> tuple[dict[str, dict[str, str]], dict[str, dict[str, Any]]]:
    """Build a fresh arm-masked review packet for two independent reviewers plus a separate key map.

    The returned reviewer packet contains ONLY numeric PMID and claim statement—never arm,
    pair_id, or proxy label—and excludes previously exposed pilot task IDs when supplied.
    """
    if max_pairs < 1:
        raise ValueError("max_pairs must be positive")
    excluded = set(exclude_task_ids or set())
    eligible = [
        p
        for p in pairs
        if all(
            p[m]["complete"]
            and any(
                any(str(cit.get("pmid", "")).isdigit() for cit in claim.get("citations", []))
                for claim in p[m]["claims"]
            )
            for m in ARMS
        )
    ]
    rng = random.Random(sample_seed)
    ordered = sorted(eligible, key=lambda p: p["id"])
    rng.shuffle(ordered)

    packet: dict[str, dict[str, str]] = {}
    key_map: dict[str, dict[str, Any]] = {}
    selected_pairs = 0
    for pair in ordered:
        if selected_pairs >= max_pairs:
            break
        pair_entries = []
        skip_pair = False
        for mode in ARMS:
            claim = next(
                c
                for c in pair[mode]["claims"]
                if any(str(cit.get("pmid", "")).isdigit() for cit in c.get("citations", []))
            )
            pmid = next(
                str(cit["pmid"])
                for cit in claim["citations"]
                if str(cit.get("pmid", "")).isdigit()
            )
            legacy_id = canonical_digest("oc-v2/" + pair["id"] + mode)[:10]
            task_id = canonical_digest(f"blind-v3/{sample_seed}/{pair['id']}/{mode}/{claim['id']}")[:12]
            if legacy_id in excluded or task_id in excluded:
                skip_pair = True
                break
            pair_entries.append((task_id, pmid, claim["text"], mode, claim["id"]))
        if skip_pair:
            continue
        for task_id, pmid, statement, mode, claim_id in pair_entries:
            packet[task_id] = {"pmid": pmid, "statement": statement}
            key_map[task_id] = {
                "pair_id": pair["id"],
                "arm": mode,
                "claim_id": claim_id,
                "pmid": pmid,
            }
        selected_pairs += 1

    return dict(sorted(packet.items())), dict(sorted(key_map.items()))


def build_disagreement_queue(
    report_a: dict[str, Any],
    report_b: dict[str, Any],
) -> dict[str, Any]:
    """Build an adjudication queue from two verified (human or model) evidence_review reports."""
    validate_verified_report(report_a)
    validate_verified_report(report_b)
    summary = compare(report_a, report_b)
    disagreements = []
    for task_id in summary["disagreement_ids"]:
        left = report_a["rows"][task_id]
        right = report_b["rows"][task_id]
        disagreements.append(
            {
                "task_id": task_id,
                "fingerprint": left["fingerprint"],
                "reviewer_a": {
                    "id": report_a["reviewer"],
                    "label": left["label"],
                    "scope": left["scope"],
                    "span": left.get("span"),
                },
                "reviewer_b": {
                    "id": report_b["reviewer"],
                    "label": right["label"],
                    "scope": right["scope"],
                    "span": right.get("span"),
                },
                "adjudication_status": "PENDING",
            }
        )

    unpaired = []
    for task_id in summary["unpaired_ids"]:
        left = report_a["rows"][task_id]
        right = report_b["rows"][task_id]
        unpaired.append(
            {
                "task_id": task_id,
                "fingerprint": left["fingerprint"],
                "status_a": left["status"],
                "status_b": right["status"],
            }
        )

    return {
        "reviewers": [report_a["reviewer"], report_b["reviewer"]],
        "comparison": summary,
        "disagreement_queue": disagreements,
        "unpaired_queue": unpaired,
    }
