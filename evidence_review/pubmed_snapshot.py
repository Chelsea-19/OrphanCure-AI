"""Fetch, cache, deduplicate, rate-limit, and SHA-256 freeze PubMed abstracts via NCBI E-utilities.

Raw abstracts are saved ONLY into a local gitignored private cache directory to respect
publisher/NLM data reuse terms and avoid uploading restricted full abstract dumps to GitHub.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

EFETCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
LICENSE_NOTICE = (
    "PubMed abstracts retrieved via NCBI E-utilities for local research verification. "
    "Respect NLM/publisher terms: keep raw abstract snapshots in gitignored private_cache/ "
    "and publish only redacted spans, provenance hashes, and aggregate metrics."
)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical_sha256(obj: Any) -> str:
    blob = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def normalize_pmids(pmids: Iterable[str | int]) -> list[str]:
    """Deduplicate and sort valid numeric PMIDs."""
    cleaned: set[str] = set()
    for raw in pmids:
        val = str(raw).strip()
        if not val:
            continue
        if not val.isascii() or not val.isdigit():
            raise ValueError(f"Invalid non-numeric PMID: {raw!r}")
        cleaned.add(val)
    return sorted(cleaned)


def parse_efetch_xml(xml_bytes: bytes) -> dict[str, dict[str, Any]]:
    """Parse PubMed efetch XML into {pmid: {title, abstract, pub_year, journal}}."""
    root = ET.fromstring(xml_bytes)
    parsed: dict[str, dict[str, Any]] = {}
    for article in root.findall(".//PubmedArticle"):
        pmid_el = article.find(".//MedlineCitation/PMID")
        if pmid_el is None or not (pmid_el.text and pmid_el.text.strip().isdigit()):
            continue
        pmid = pmid_el.text.strip()
        title_el = article.find(".//Article/ArticleTitle")
        title = "".join(title_el.itertext()).strip() if title_el is not None else ""
        parts: list[str] = []
        for ab_el in article.findall(".//Article/Abstract/AbstractText"):
            segment = "".join(ab_el.itertext()).strip()
            if not segment:
                continue
            label = (ab_el.attrib.get("Label") or "").strip()
            parts.append(f"{label}: {segment}" if label else segment)
        abstract = "\n".join(parts).strip()
        year_el = article.find(".//Article/Journal/JournalIssue/PubDate/Year")
        if year_el is None:
            year_el = article.find(".//Article/Journal/JournalIssue/PubDate/MedlineDate")
        pub_year = (year_el.text or "").strip()[:4] if year_el is not None else ""
        journal_el = article.find(".//Article/Journal/Title")
        journal = (journal_el.text or "").strip() if journal_el is not None else ""
        parsed[pmid] = {
            "pmid": pmid,
            "title": title,
            "abstract": abstract,
            "pub_year": pub_year,
            "journal": journal,
        }
    return parsed


def _default_http_fetch(url: str, timeout: float) -> bytes:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "OrphanCureEvidenceReview/2.0 (NCBI-Eutils-Polite-Client)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_pubmed_snapshot(
    pmids: Sequence[str | int],
    *,
    cache_dir: Path,
    snapshot_name: str = "default",
    api_key: str | None = None,
    email: str | None = None,
    tool: str = "OrphanCureEvidenceReview",
    min_interval_sec: float | None = None,
    batch_size: int = 20,
    timeout: float = 20.0,
    http_fetch: Callable[[str, float], bytes] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Fetch PubMed abstracts with local cache, dedup, NCBI rate limiting, missing logs, and SHA-256 freeze."""
    unique_pmids = normalize_pmids(pmids)
    if not unique_pmids:
        raise ValueError("Provide at least one numeric PMID")
    if batch_size < 1 or batch_size > 200:
        raise ValueError("batch_size must be between 1 and 200")

    key = api_key if api_key is not None else os.environ.get("NCBI_API_KEY", "").strip()
    contact_email = email if email is not None else os.environ.get("PUBMED_EMAIL", "").strip()
    interval = (
        min_interval_sec
        if min_interval_sec is not None
        else (0.12 if key else 0.36)  # <= 10 req/s with key, <= 3 req/s without key
    )
    fetcher = http_fetch or _default_http_fetch

    items_dir = cache_dir / "items"
    snapshots_dir = cache_dir / "snapshots" / snapshot_name
    items_dir.mkdir(parents=True, exist_ok=True)
    snapshots_dir.mkdir(parents=True, exist_ok=True)

    cached_records: dict[str, dict[str, Any]] = {}
    to_fetch: list[str] = []
    for pmid in unique_pmids:
        item_file = items_dir / f"{pmid}.json"
        if item_file.exists():
            cached_records[pmid] = json.loads(item_file.read_text(encoding="utf-8"))
        else:
            to_fetch.append(pmid)

    http_calls = 0
    fetch_errors: list[dict[str, str]] = []
    last_call_at = 0.0

    for offset in range(0, len(to_fetch), batch_size):
        batch = to_fetch[offset : offset + batch_size]
        if http_calls > 0 and interval > 0:
            elapsed = time.monotonic() - last_call_at
            if elapsed < interval:
                sleep_fn(interval - elapsed)
        params = {
            "db": "pubmed",
            "id": ",".join(batch),
            "retmode": "xml",
            "tool": tool,
        }
        if contact_email:
            params["email"] = contact_email
        if key:
            params["api_key"] = key
        url = f"{EFETCH_URL}?{urllib.parse.urlencode(params)}"
        last_call_at = time.monotonic()
        http_calls += 1
        try:
            xml_bytes = fetcher(url, timeout)
            fetched_map = parse_efetch_xml(xml_bytes)
        except Exception as exc:
            fetch_errors.append({"batch": ",".join(batch), "error": type(exc).__name__})
            fetched_map = {}

        now_iso = datetime.now(timezone.utc).isoformat()
        for pmid in batch:
            rec = fetched_map.get(
                pmid,
                {"pmid": pmid, "title": "", "abstract": "", "pub_year": "", "journal": ""},
            )
            rec["fetched_at_utc"] = now_iso
            rec["abstract_sha256"] = _sha256_text(rec["abstract"]) if rec["abstract"] else None
            (items_dir / f"{pmid}.json").write_text(
                json.dumps(rec, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            cached_records[pmid] = rec

    abstracts_map: dict[str, str] = {}
    per_pmid_sha256: dict[str, str] = {}
    missing_pmids: list[str] = []

    for pmid in unique_pmids:
        rec = cached_records.get(pmid, {})
        abstract = str(rec.get("abstract") or "").strip()
        if abstract:
            abstracts_map[pmid] = abstract
            per_pmid_sha256[pmid] = _sha256_text(abstract)
        else:
            missing_pmids.append(pmid)

    snapshot_sha256 = _canonical_sha256(abstracts_map)
    snapshot_version = f"{snapshot_name}-{snapshot_sha256[:12]}"
    provenance = {
        "snapshot_version": snapshot_version,
        "snapshot_name": snapshot_name,
        "source": "NCBI E-utilities efetch (PubMed)",
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "n_requested": len(unique_pmids),
        "n_found": len(abstracts_map),
        "n_missing": len(missing_pmids),
        "n_from_cache": len(unique_pmids) - len(to_fetch),
        "n_fetched_network": len(to_fetch),
        "http_calls": http_calls,
        "missing_pmids": missing_pmids,
        "fetch_errors": fetch_errors,
        "per_pmid_sha256": per_pmid_sha256,
        "snapshot_sha256": snapshot_sha256,
        "license_notice": LICENSE_NOTICE,
    }

    abstracts_path = snapshots_dir / "abstracts.json"
    provenance_path = snapshots_dir / "provenance.json"
    abstracts_path.write_text(
        json.dumps(abstracts_map, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    provenance_path.write_text(
        json.dumps(provenance, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return {
        "abstracts_path": str(abstracts_path),
        "provenance_path": str(provenance_path),
        "provenance": provenance,
    }


def verify_frozen_snapshot(abstracts_path: Path, provenance_path: Path) -> dict[str, Any]:
    """Verify that a frozen abstracts.json still matches its provenance SHA-256 hashes."""
    abstracts = json.loads(abstracts_path.read_text(encoding="utf-8-sig"))
    prov = json.loads(provenance_path.read_text(encoding="utf-8-sig"))
    actual_snapshot_hash = _canonical_sha256(abstracts)
    if actual_snapshot_hash != prov["snapshot_sha256"]:
        raise ValueError("Frozen abstract snapshot SHA-256 mismatch (drift detected)")
    for pmid, expected_hash in prov["per_pmid_sha256"].items():
        if pmid not in abstracts or _sha256_text(abstracts[pmid]) != expected_hash:
            raise ValueError(f"Abstract hash mismatch for PMID {pmid}")
    return {
        "verified": True,
        "snapshot_version": prov["snapshot_version"],
        "snapshot_sha256": actual_snapshot_hash,
        "n_found": len(abstracts),
        "n_missing": len(prov.get("missing_pmids", [])),
    }


def collect_pmids_from_packet(packet_path: Path) -> list[str]:
    packet = json.loads(packet_path.read_text(encoding="utf-8-sig"))
    return normalize_pmids(row["pmid"] for row in packet.values() if row.get("pmid"))


def collect_pmids_from_frozen_50() -> list[str]:
    from app.evaluation.replay import ARMS, load

    pairs, _ = load()
    pmids: list[str] = []
    for pair in pairs:
        for arm in ARMS:
            for claim in pair[arm]["claims"]:
                for cit in claim.get("citations", []):
                    pid = str(cit.get("pmid", "")).strip()
                    if pid.isascii() and pid.isdigit():
                        pmids.append(pid)
    return normalize_pmids(pmids)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", type=Path, help="Packet JSON containing {task_id: {pmid, statement}}")
    parser.add_argument("--frozen-50", action="store_true", help="Collect all cited PMIDs from the frozen 50-pair benchmark")
    parser.add_argument("--cache-dir", type=Path, default=Path("private_cache/pubmed_abstracts"))
    parser.add_argument("--snapshot-name", default="blind_v1")
    parser.add_argument("--verify", action="store_true", help="Verify an existing frozen snapshot instead of fetching")
    args = parser.parse_args()

    if args.verify:
        snap_dir = args.cache_dir / "snapshots" / args.snapshot_name
        print(json.dumps(verify_frozen_snapshot(snap_dir / "abstracts.json", snap_dir / "provenance.json"), indent=2))
        return

    pmids: list[str] = []
    if args.packet:
        pmids.extend(collect_pmids_from_packet(args.packet))
    if args.frozen_50:
        pmids.extend(collect_pmids_from_frozen_50())
    if not pmids:
        parser.error("Specify --packet and/or --frozen-50")

    result = fetch_pubmed_snapshot(pmids, cache_dir=args.cache_dir, snapshot_name=args.snapshot_name)
    print(json.dumps(result["provenance"], indent=2))


if __name__ == "__main__":
    main()
