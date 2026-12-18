"""Pair-clustered bootstrap uncertainty and pre-specified held-out review metrics."""

from __future__ import annotations

import json
import math
import random
from typing import Any, Callable, Sequence

from app.evaluation.replay import ARMS, load, score


def _percentile(sorted_vals: Sequence[float], q: float) -> float:
    if not sorted_vals:
        raise ValueError("Empty bootstrap distribution")
    pos = q * (len(sorted_vals) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - lo
    return float(sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo]))


def pair_clustered_bootstrap(
    pair_records: Sequence[Any],
    metric_fn: Callable[[Sequence[Any]], float | None],
    *,
    n_boot: int = 1000,
    seed: int = 42,
    alpha: float = 0.05,
) -> dict[str, Any]:
    """Estimate uncertainty by resampling whole drug-disease pairs (clusters) with replacement."""
    if n_boot < 1 or not 0 < alpha < 1:
        raise ValueError("Invalid bootstrap parameters")
    point = metric_fn(pair_records)
    if not pair_records or point is None:
        return {
            "point": point,
            "ci_low": None,
            "ci_high": None,
            "n_clusters": len(pair_records),
            "n_valid_bootstraps": 0,
        }
    rng = random.Random(seed)
    n = len(pair_records)
    samples: list[float] = []
    for _ in range(n_boot):
        draw = [pair_records[rng.randrange(n)] for _ in range(n)]
        val = metric_fn(draw)
        if val is not None and math.isfinite(val):
            samples.append(float(val))
    samples.sort()
    if not samples:
        return {
            "point": round(float(point), 4),
            "ci_low": None,
            "ci_high": None,
            "n_clusters": n,
            "n_valid_bootstraps": 0,
        }
    return {
        "point": round(float(point), 4),
        "ci_low": round(_percentile(samples, alpha / 2), 4),
        "ci_high": round(_percentile(samples, 1 - alpha / 2), 4),
        "n_clusters": n,
        "n_valid_bootstraps": len(samples),
    }


def summarize_heldout_review(
    pair_records: Sequence[dict[str, Any]],
    *,
    n_boot: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """Summarize held-out dual-review outcomes using pre-specified primary metrics.

    Each pair record has:
      - pair_id: str
      - complete: bool
      - abstained: bool
      - claims: list of dicts with:
          - quote_matched: bool
          - recorded: bool
          - supported: bool | None
          - disagreed: bool
    """
    n_pairs = len(pair_records)
    incomplete_runs = sum(1 for p in pair_records if not p.get("complete", False))
    abstentions = sum(1 for p in pair_records if p.get("abstained", False))
    zero_claim_pairs = sum(1 for p in pair_records if p.get("complete", False) and not p.get("claims"))
    all_claims = [c for p in pair_records for c in p.get("claims", [])]

    def _coverage(records: Sequence[dict[str, Any]]) -> float | None:
        claims = [c for p in records for c in p.get("claims", [])]
        if not claims:
            return None
        return sum(1 for c in claims if c.get("recorded")) / len(claims)

    def _supported_rate(records: Sequence[dict[str, Any]]) -> float | None:
        recorded = [c for p in records for c in p.get("claims", []) if c.get("recorded")]
        if not recorded:
            return None
        return sum(1 for c in recorded if c.get("supported") is True) / len(recorded)

    def _quote_match_rate(records: Sequence[dict[str, Any]]) -> float | None:
        claims = [c for p in records for c in p.get("claims", [])]
        if not claims:
            return None
        return sum(1 for c in claims if c.get("quote_matched")) / len(claims)

    def _disagreement_rate(records: Sequence[dict[str, Any]]) -> float | None:
        recorded = [c for p in records for c in p.get("claims", []) if c.get("recorded")]
        if not recorded:
            return None
        return sum(1 for c in recorded if c.get("disagreed")) / len(recorded)

    return {
        "n_pairs": n_pairs,
        "n_claims": len(all_claims),
        "incomplete_runs": incomplete_runs,
        "abstentions": abstentions,
        "zero_claim_pairs": zero_claim_pairs,
        "primary_metrics": {
            "judgment_coverage": pair_clustered_bootstrap(pair_records, _coverage, n_boot=n_boot, seed=seed),
            "reviewer_supported_rate": pair_clustered_bootstrap(
                pair_records, _supported_rate, n_boot=n_boot, seed=seed + 1
            ),
        },
        "secondary_metrics": {
            "quote_match_rate": pair_clustered_bootstrap(
                pair_records, _quote_match_rate, n_boot=n_boot, seed=seed + 2
            ),
            "disagreement_rate": pair_clustered_bootstrap(
                pair_records, _disagreement_rate, n_boot=n_boot, seed=seed + 3
            ),
        },
    }


def summarize_frozen_50_with_clustered_ci(
    pairs: list[dict[str, Any]] | None = None,
    *,
    n_boot: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    """Compute real pair-clustered 95% bootstrap CIs on the frozen 50-pair OrphanCure snapshot."""
    if pairs is None:
        pairs, _ = load()
    common = [p for p in pairs if all(p[m]["complete"] for m in ARMS)]

    def _paired_acc_delta(draw: Sequence[dict[str, Any]]) -> float | None:
        if not draw:
            return None
        full_hits = sum(1 for p in draw if p["full"]["label"] == p["proxy"])
        bypass_hits = sum(1 for p in draw if p["no_verifier"]["label"] == p["proxy"])
        return (full_hits - bypass_hits) / len(draw)

    out: dict[str, Any] = {
        "n_pairs_total": len(pairs),
        "n_pairs_joint_complete": len(common),
        "paired_accuracy_delta_full_minus_bypass": pair_clustered_bootstrap(
            common, _paired_acc_delta, n_boot=n_boot, seed=seed
        ),
        "arms": {},
    }
    for idx, arm in enumerate(ARMS):
        out["arms"][arm] = {
            "proxy_f1_all_completed": pair_clustered_bootstrap(
                pairs, lambda d, m=arm: score(d, m)["f1"], n_boot=n_boot, seed=seed + 10 + idx
            ),
            "proxy_f1_joint_completed": pair_clustered_bootstrap(
                common, lambda d, m=arm: score(d, m)["f1"], n_boot=n_boot, seed=seed + 20 + idx
            ),
            "claim_presence_rate": pair_clustered_bootstrap(
                pairs,
                lambda d, m=arm: sum(1 for p in d if p[m]["claims"]) / len(d) if d else None,
                n_boot=n_boot,
                seed=seed + 30 + idx,
            ),
        }
    return out


if __name__ == "__main__":
    print(json.dumps(summarize_frozen_50_with_clustered_ci(), indent=2))
