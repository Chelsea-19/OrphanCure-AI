"""Separate trace checks from independently supplied support labels."""

from collections import Counter

TRACE = ("VERIFIED", "PARTIALLY_VERIFIED", "UNVERIFIED")
SUPPORT = ("SUPPORTED", "UNSUPPORTED", "CONTRADICTED", "INDETERMINATE")


def _label(value):
    return str(getattr(value, "value", value) or "").upper()


def measure_claims(claims, *, skipped=False):
    """A claim can have an exact quote and still be contradicted by its source."""
    trace, review = Counter(), Counter()
    cited = 0
    for claim in claims:
        status = _label(claim.get("verification_status"))
        # Older exports sometimes stored an explicit support decision in this field.
        decision = _label(claim.get("support_label")) or (status if status in SUPPORT else "")
        if decision and decision not in SUPPORT:
            raise ValueError(f"Invalid support label: {decision}")
        review[decision or "UNREVIEWED"] += 1
        if skipped:
            trace["SKIPPED"] += 1
        else:
            trace[status if status in TRACE else "UNKNOWN"] += 1
        refs = (claim.get("provenance") or {}).get("paper_evidence") or []
        cited += any(str(e.get("pmid") or "").isdigit() for e in refs)

    n = len(claims)
    decided = sum(review[k] for k in SUPPORT[:3])
    return {
        "claim_schema": "v2",
        "n_claims": n,
        **{f"n_{k.lower()}_claims": trace[k] for k in (*TRACE, "SKIPPED", "UNKNOWN")},
        **{f"n_{k.lower()}_claims": review[k] for k in (*SUPPORT, "UNREVIEWED")},
        "n_cited_claims": cited,
        "citation_coverage": cited / n if n else None,
        "citation_verified_rate": trace["VERIFIED"] / n if n and not skipped else None,
        "unsupported_claim_rate": review["UNSUPPORTED"] / decided if decided else None,
    }
