"""Publish a small, deterministic projection of the frozen reports."""
import argparse
import json
from pathlib import Path
from shutil import copyfile

from app.evaluation.replay import ARMS, REV, ROOT, digest, key, load, packet, require, summarize

AUDIT = ROOT / "audit"
SITE = ROOT / "build/site"


def render(summary):
    a, b = (summary[m] for m in ARMS)
    lines = ["| Frozen reports | Full | Historical bypass |", "|---|---:|---:|"]
    for title, fmt in [
        ("Completed", "{all[n]}"), ("Partial", "{partial}"), ("Completed without claims", "{empty}"),
        ("Reports with claims", "{withClaims}"), ("Claims with a PMID / claims", "{cited} / {claims}"),
        ("Proxy F1 on own completions", "{all[f1]:.3f}"), ("Proxy F1 on joint completions", "{paired[f1]:.3f}"),
        ("Correct on joint completions", "{paired[correct]} / {paired[n]}"),
    ]:
        lines.append(f"| {title} | {fmt.format(**a)} | {fmt.format(**b)} |")
    return "\n".join(lines)


def build(refresh=False):
    pairs, manifest = load()
    tasks = packet(pairs)
    pilot = json.loads((AUDIT / "pilot.json").read_text(encoding="utf8"))
    require(tasks.keys() == pilot.keys(), "Review packet changed")
    for task, (pmid, label, note) in pilot.items():
        require(pmid == tasks[task]["pmid"] and note and
                label in {"SUPPORTED", "UNSUPPORTED", "CONTRADICTED", "INDETERMINATE"}, task)
    for pair in pairs:
        for mode in ARMS:
            task = key(pair["id"] + mode)[:10]
            if task in pilot:
                pair[mode]["claims"][0]["pilot"] = pilot[task]
    summary = summarize(pairs)
    readme = ROOT / "README.md"
    before, after = readme.read_text(encoding="utf8").split("<!-- metrics -->")
    updated = before + "<!-- metrics -->\n" + render(summary) + "\n<!-- end -->" + after.split("<!-- end -->")[1]
    files = {readme: updated}
    for name, obj in [("manifest", manifest), ("summary", summary), ("blind", tasks)]:
        files[AUDIT / f"{name}.json"] = json.dumps(obj, indent=2, sort_keys=True) + "\n"
    for path, text in files.items():
        if refresh:
            path.write_text(text, encoding="utf8", newline="\n")
        require(path.read_text(encoding="utf8") == text, f"Unexpected drift in {path.name}")
    SITE.mkdir(exist_ok=True, parents=True)
    data = dict(source=REV, summary=summary, pairs=pairs)
    payload = json.dumps(data, separators=(",", ":"))
    for f in ("index.html", "style.css", "app.js"):
        copyfile(ROOT / "showcase" / f, SITE / f)
    (SITE / "data.js").write_text("const audit = " + payload + ";", encoding="utf8")
    (SITE / "audit.json").write_text(payload, encoding="utf8")
    for name in ("summary", "blind", "manifest"):
        copyfile(AUDIT / f"{name}.json", SITE / f"{name}.json")
    release = digest(payload + "".join((SITE / f).read_text(encoding="utf8") for f in ("index.html","style.css","app.js")))
    (SITE / "health.json").write_text(json.dumps(dict(status="ok", revision=release[:12], source=REV,
                                                     pairs=len(pairs), reports=len(manifest)-2)), encoding="utf8")
    print(render(summary))
    print(release[:12])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="Explicitly refresh reviewed metrics and input hashes")
    build(parser.parse_args().refresh)
