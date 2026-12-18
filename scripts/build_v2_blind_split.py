"""Build the frozen independent 36-task blinded evaluation split (v2).

Strictly disjoint from BOTH `audit/pilot.json` (`audit/blind.json`) AND the
historical 24-task split (`private_cache/blind24/`), backed by the verified
frozen PubMed abstract snapshot (`frozen50_v1-62150e74602c`).

Outputs:
- `private_cache/blind_v2_36_tasks.json` (gitignored): blinded `{pmid, statement, abstract}` payload
  with ZERO arm/model/history/verifier/pair metadata for Judge A (Gemini) and Judge B (Colab Qwen).
- `private_cache/blind_v2_36_key_map.json` (gitignored): private unblinding key for post-hoc
  pair-clustered bootstrap CIs and arm summaries.
- `private_cache/blind_v2_36_deterministic.json` (gitignored): redacted deterministic verbatim
  quote verification against frozen abstracts.
- `audit/blind_v2_36_manifest.json` (committed): redacted public manifest with claim/PMID/abstract
  SHA-256 hashes, prompt version, sampling seed, anonymous task IDs, and disjointness/leakage audits.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from app.evaluation.replay import ARMS, ROOT, key, load
from evidence_review.contracts import fingerprint
from evidence_review.hardened_judge import DISCLAIMER_V2, PROMPT_VERSION
from evidence_review.multi_judge import deterministic_citation_check
from evidence_review.pubmed_snapshot import verify_frozen_snapshot

SAMPLING_SEED = 20261218
MAX_CLAIMS_PER_ARM_PER_PAIR = 3
TARGET_N_TASKS = 36

FORBIDDEN_LEAKAGE_KEYS = frozenset(
    {
        "arm",
        "mode",
        "model",
        "pair_id",
        "drug",
        "disease",
        "proxy",
        "proxy_label",
        "expected_label",
        "predicted_label",
        "verifier",
        "trace",
        "verification_status",
        "history",
        "claim_id",
        "snippet",
    }
)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical_sha256(obj: Any) -> str:
    blob = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def build_v2_blind_36_split(
    *,
    root: Path = ROOT,
    seed: int = SAMPLING_SEED,
    max_per_arm_per_pair: int = MAX_CLAIMS_PER_ARM_PER_PAIR,
    target_n: int = TARGET_N_TASKS,
) -> dict[str, Any]:
    snap_dir = root / "private_cache" / "pubmed_abstracts" / "snapshots" / "frozen50_v1"
    abstracts_path = snap_dir / "abstracts.json"
    provenance_path = snap_dir / "provenance.json"
    verified_snap = verify_frozen_snapshot(abstracts_path, provenance_path)
    abstracts: dict[str, str] = json.loads(abstracts_path.read_text(encoding="utf-8-sig"))

    pairs, _ = load()
    pilot = json.loads((root / "audit" / "pilot.json").read_text(encoding="utf-8"))
    blind_pilot = json.loads((root / "audit" / "blind.json").read_text(encoding="utf-8"))
    key_map_24 = json.loads((root / "private_cache" / "blind24" / "key_map_24.json").read_text(encoding="utf-8"))
    packet_24 = json.loads((root / "private_cache" / "blind24" / "packet_24.json").read_text(encoding="utf-8"))

    pilot_pairs = {p["id"] for p in pairs for m in ARMS if key(p["id"] + m)[:10] in pilot}
    blind24_pairs = {v["pair_id"] for v in key_map_24.values()}
    excluded_pairs = pilot_pairs | blind24_pairs
    excluded_task_ids = set(pilot.keys()) | set(key_map_24.keys())
    excluded_claims = {(v["pair_id"], v["arm"], v["claim_id"]) for v in key_map_24.values()}
    excluded_pmid_stmt = (
        {(str(v["pmid"]), str(v["statement"])) for v in blind_pilot.values()}
        | {(str(v["pmid"]), str(v["statement"])) for v in packet_24.values()}
    )

    selected_records: list[dict[str, Any]] = []
    for pair in sorted(pairs, key=lambda p: p["id"]):
        pid = pair["id"]
        if pid in excluded_pairs:
            continue
        arm_candidates: dict[str, list[dict[str, Any]]] = {}
        for arm in ARMS:
            cands = []
            for claim in sorted(pair[arm]["claims"], key=lambda c: c["id"]):
                cits = claim.get("citations") or []
                if not cits:
                    continue
                pmid = str(cits[0].get("pmid", "")).strip()
                if not pmid.isascii() or not pmid.isdigit() or pmid not in abstracts:
                    continue
                if not abstracts[pmid].strip():
                    continue
                if (pid, arm, claim["id"]) in excluded_claims:
                    continue
                if (pmid, claim["text"]) in excluded_pmid_stmt:
                    continue
                cands.append(
                    {
                        "pair_id": pid,
                        "proxy_label": pair["proxy"],
                        "arm": arm,
                        "claim_id": claim["id"],
                        "pmid": pmid,
                        "statement": claim["text"],
                        "snippet": str(cits[0].get("snippet") or ""),
                        "trace_status": claim.get("trace"),
                    }
                )
            arm_candidates[arm] = cands

        k = min(len(arm_candidates["full"]), len(arm_candidates["no_verifier"]), max_per_arm_per_pair)
        if k == 0:
            continue
        for arm in ARMS:
            selected_records.extend(arm_candidates[arm][:k])

    if len(selected_records) != target_n:
        raise RuntimeError(f"Expected {target_n} tasks, got {len(selected_records)}")

    # Assign anonymous opaque task IDs sorted lexicographically (destroys arm/pair/proxy order)
    tasks_payload: dict[str, dict[str, str]] = {}
    key_map: dict[str, dict[str, Any]] = {}
    snippets_by_task: dict[str, str] = {}
    manifest_tasks: dict[str, dict[str, Any]] = {}

    for rec in selected_records:
        raw_id = f"oc-blind-v2/{seed}/{rec['pair_id']}/{rec['arm']}/{rec['claim_id']}"
        anon_id = _sha256_text(raw_id)[:12]
        if anon_id in tasks_payload or anon_id in excluded_task_ids:
            raise RuntimeError(f"Anonymous task ID collision: {anon_id}")
        abstract_text = abstracts[rec["pmid"]]
        blind_item = {
            "pmid": rec["pmid"],
            "statement": rec["statement"],
            "abstract": abstract_text,
        }
        # Strict leakage check: ONLY pmid, statement, abstract allowed
        if set(blind_item.keys()) != {"pmid", "statement", "abstract"}:
            raise RuntimeError("Blinded task payload keys violated strict schema")
        if FORBIDDEN_LEAKAGE_KEYS & set(blind_item.keys()):
            raise RuntimeError("Leakage detected in blinded task payload")

        tasks_payload[anon_id] = blind_item
        key_map[anon_id] = {
            "pair_id": rec["pair_id"],
            "arm": rec["arm"],
            "proxy_label": rec["proxy_label"],
            "claim_id": rec["claim_id"],
            "pmid": rec["pmid"],
            "trace_status": rec["trace_status"],
        }
        snippets_by_task[anon_id] = rec["snippet"]
        manifest_tasks[anon_id] = {
            "pmid": rec["pmid"],
            "claim_sha256": _sha256_text(rec["statement"]),
            "abstract_sha256": _sha256_text(abstract_text),
            "task_fingerprint": fingerprint(blind_item),
            "abstract_char_len": len(abstract_text),
        }

    # Sort all mappings by anonymous opaque task ID so ordering leaks nothing
    tasks_payload = dict(sorted(tasks_payload.items()))
    key_map = dict(sorted(key_map.items()))
    manifest_tasks = dict(sorted(manifest_tasks.items()))
    deterministic_checks = deterministic_citation_check(tasks_payload, snippets_by_task)

    # Disjointness audit
    selected_pairs = {v["pair_id"] for v in key_map.values()}
    selected_claims = {(v["pair_id"], v["arm"], v["claim_id"]) for v in key_map.values()}
    selected_pmid_stmt = {(v["pmid"], v["statement"]) for v in tasks_payload.values()}
    disjointness_audit = {
        "pilot_pair_overlap": len(selected_pairs & pilot_pairs),
        "blind24_pair_overlap": len(selected_pairs & blind24_pairs),
        "pilot_and_blind24_task_id_overlap": len(set(tasks_payload.keys()) & excluded_task_ids),
        "blind24_claim_overlap": len(selected_claims & excluded_claims),
        "pilot_and_blind24_pmid_statement_overlap": len(selected_pmid_stmt & excluded_pmid_stmt),
        "strictly_disjoint": (
            len(selected_pairs & pilot_pairs) == 0
            and len(selected_pairs & blind24_pairs) == 0
            and len(set(tasks_payload.keys()) & excluded_task_ids) == 0
            and len(selected_claims & excluded_claims) == 0
            and len(selected_pmid_stmt & excluded_pmid_stmt) == 0
        ),
    }
    if not disjointness_audit["strictly_disjoint"]:
        raise RuntimeError(f"Disjointness audit failed: {disjointness_audit}")

    tasks_payload_sha256 = _canonical_sha256(tasks_payload)

    private_tasks_bundle = {
        "schema_version": "blind_v2_tasks_payload",
        "prompt_version": PROMPT_VERSION,
        "sampling_seed": seed,
        "pubmed_snapshot_version": verified_snap["snapshot_version"],
        "pubmed_snapshot_sha256": verified_snap["snapshot_sha256"],
        "tasks_payload_sha256": tasks_payload_sha256,
        "n_tasks": len(tasks_payload),
        "tasks": tasks_payload,
    }

    redacted_manifest = {
        "schema_version": "blind_v2_manifest",
        "evaluation_mode": "MODEL_ASSISTED_MULTI_LLM_BLIND_EVALUATION_V2",
        "human_expert_validation": False,
        "disclaimer": DISCLAIMER_V2,
        "prompt_version": PROMPT_VERSION,
        "sampling_seed": seed,
        "max_claims_per_arm_per_pair": max_per_arm_per_pair,
        "pubmed_snapshot_version": verified_snap["snapshot_version"],
        "pubmed_snapshot_sha256": verified_snap["snapshot_sha256"],
        "tasks_payload_sha256": tasks_payload_sha256,
        "n_tasks": len(manifest_tasks),
        "n_pairs": len(selected_pairs),
        "n_unique_pmids": len({v["pmid"] for v in manifest_tasks.values()}),
        "n_unique_claim_pmid_pairs": len(selected_pmid_stmt),
        "disjointness_audit": disjointness_audit,
        "leakage_audit": {
            "allowed_blind_task_keys": ["abstract", "pmid", "statement"],
            "arm_metadata_in_payload": False,
            "model_or_history_in_payload": False,
            "verifier_status_in_payload": False,
            "raw_abstracts_in_manifest": False,
        },
        "deterministic_quote_summary": {
            "n_quote_matched": sum(1 for v in deterministic_checks.values() if v["quote_matched"]),
            "n_quote_mismatch": sum(1 for v in deterministic_checks.values() if v["status"] == "QUOTE_MISMATCH"),
            "n_no_snippet": sum(1 for v in deterministic_checks.values() if v["status"] == "NO_SNIPPET"),
            "n_no_abstract": sum(1 for v in deterministic_checks.values() if v["status"] == "NO_ABSTRACT"),
        },
        "tasks": manifest_tasks,
    }

    private_dir = root / "private_cache"
    private_dir.mkdir(parents=True, exist_ok=True)
    (private_dir / "blind_v2_36_tasks.json").write_text(
        json.dumps(private_tasks_bundle, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (private_dir / "blind_v2_36_key_map.json").write_text(
        json.dumps(key_map, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (private_dir / "blind_v2_36_deterministic.json").write_text(
        json.dumps(deterministic_checks, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    manifest_path = root / "audit" / "blind_v2_36_manifest.json"
    manifest_path.write_text(
        json.dumps(redacted_manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return {
        "private_tasks_path": str(private_dir / "blind_v2_36_tasks.json"),
        "private_key_map_path": str(private_dir / "blind_v2_36_key_map.json"),
        "private_deterministic_path": str(private_dir / "blind_v2_36_deterministic.json"),
        "manifest_path": str(manifest_path),
        "n_tasks": len(manifest_tasks),
        "n_pairs": len(selected_pairs),
        "tasks_payload_sha256": tasks_payload_sha256,
        "disjointness_audit": disjointness_audit,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=SAMPLING_SEED)
    args = parser.parse_args()
    summary = build_v2_blind_36_split(seed=args.seed)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
