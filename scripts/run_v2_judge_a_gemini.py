"""Run hardened v2 Judge A (Gemini) on the frozen 36-task blinded split.

Reads `private_cache/blind_v2_36_tasks.json`, verifies its SHA-256 against
`audit/blind_v2_36_manifest.json`, runs `gemini-3.5-flash-lite` via `generate_content`
with `response_json_schema` + max-1 controlled format-repair retry, and writes the
redacted artifact to `audit/v2_judge_a_gemini_36.json`.

NEVER prints `GEMINI_API_KEY` or raw PubMed abstract text.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from evidence_review.hardened_judge import run_gemini_judge_v2


def _canonical_sha256(obj: Any) -> str:
    blob = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tasks",
        type=Path,
        default=Path("private_cache/blind_v2_36_tasks.json"),
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("audit/blind_v2_36_manifest.json"),
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("audit/v2_judge_a_gemini_36.json"),
    )
    parser.add_argument("--model", default="gemini-3.5-flash-lite")
    parser.add_argument("--max-cost-usd", type=float, default=0.15)
    parser.add_argument("--max-retries", type=int, default=1)
    parser.add_argument("--min-interval-sec", type=float, default=4.5)
    args = parser.parse_args()

    bundle = json.loads(args.tasks.read_text(encoding="utf-8-sig"))
    manifest = json.loads(args.manifest.read_text(encoding="utf-8-sig"))
    tasks = bundle["tasks"]
    actual_sha = _canonical_sha256(tasks)
    if actual_sha != manifest["tasks_payload_sha256"]:
        raise ValueError("Tasks payload SHA-256 does not match audit/blind_v2_36_manifest.json")

    report = run_gemini_judge_v2(
        tasks,
        model=args.model,
        max_cost_usd=args.max_cost_usd,
        max_retries=args.max_retries,
        min_interval_sec=args.min_interval_sec,
    )
    report["split_manifest"] = {
        "manifest_path": args.manifest.as_posix(),
        "tasks_payload_sha256": actual_sha,
        "pubmed_snapshot_version": manifest["pubmed_snapshot_version"],
        "sampling_seed": manifest["sampling_seed"],
        "n_tasks": manifest["n_tasks"],
        "n_pairs": manifest["n_pairs"],
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")

    print(
        json.dumps(
            {
                "saved": args.out.as_posix(),
                "reviewer": report["reviewer"],
                "summary": report["summary"],
                "telemetry": report["telemetry"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
