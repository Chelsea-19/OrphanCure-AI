"""Check an offline citation judgment against an exact source snapshot using the v2 validator."""
import argparse
import json
import math
import sys

from .hardened_judge import evaluate_v2_attempt


def check(data):
    task = {k: data[k] for k in ("statement", "abstract", "pmid")}
    if not all(isinstance(x, str) for x in task.values()) or not task["statement"].strip():
        raise ValueError("invalid task")
    if not task["pmid"].isascii() or not task["pmid"].isdigit():
        raise ValueError("invalid PMID")
    return evaluate_v2_attempt(task, parsed_decision=data["decision"])


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate key")
    return obj


def finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite number")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", nargs="?", type=argparse.FileType("r", encoding="utf-8-sig"), default=sys.stdin)
    args = parser.parse_args()
    failed = False
    count = 0
    for count, line in enumerate(args.file, 1):
        try:
            data = json.loads(line, object_pairs_hook=unique, parse_constant=finite, parse_float=finite)
            if not isinstance(data, dict):
                raise ValueError("expected object")
            result = check(data)
            print(json.dumps({"line": count, "result": result}, allow_nan=False))
        except (KeyError, ValueError, TypeError, IndexError, OverflowError, RecursionError):
            failed = True
            print(json.dumps({"line": count, "error": "invalid_input"}))
    return int(failed or not count)


if __name__ == "__main__":
    sys.exit(main())
