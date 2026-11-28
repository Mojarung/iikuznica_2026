"""Run the sealed text-context cases through fresh localhost training dialogs."""

import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from eval.dialog_sweep import run_dialog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--url", required=True)
    args = parser.parse_args()
    base = args.url.rstrip("/") + "/"
    location = urlsplit(base)
    if (location.hostname not in {"127.0.0.1", "localhost", "::1"}
            or location.scheme != "http" or location.path != "/api/"
            or location.username or location.query or location.fragment):
        parser.error("Use a localhost training API URL ending in /api/")

    content = args.dataset.read_bytes()
    cases = [json.loads(line) for line in content.splitlines() if line.strip()]
    if not cases or len(cases) != len({case["id"] for case in cases}):
        parser.error("Expected a nonempty dataset with distinct IDs")
    for case in cases:
        if len(case["turns"]) not in {1, 3} or len(case["turns"]) != len(case["expected_turns"]):
            parser.error(f"Invalid turn or expectation count in {case['id']}")

    with httpx.Client(trust_env=False, timeout=12) as client:
        ready = client.get(base.removesuffix("api/") + "ready").raise_for_status().json()
    if ready["status"] != "ok":
        raise RuntimeError(f"Stand not ready: {ready}")

    fingerprint = hashlib.sha256(content).hexdigest()
    failures = 0
    with args.output.open("x", encoding="utf-8") as output:
        for case in cases:
            run = run_dialog(base, case)
            run.update(dataset_sha256=fingerprint, corpus=ready["corpus"])
            failed = (
                "error" in run
                or not run.get("restored")
                or len(run["turns"]) != len(case["turns"])
                or any(answer.get("kind") == "error" for turn in run["turns"] for answer in turn["answers"])
            )
            failures += failed
            output.write(json.dumps(run, ensure_ascii=False) + "\n")
            output.flush()
            print(case["id"], run["seconds"], "failed" if failed else "captured", flush=True)
    return int(failures > 0)


if __name__ == "__main__":
    raise SystemExit(main())
