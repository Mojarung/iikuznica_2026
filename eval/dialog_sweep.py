"""Run complete conversations against the local training fleet and keep their evidence."""

import argparse
import concurrent.futures
import hashlib
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx


def load_cases(path):
    cases = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        family = json.loads(line)
        openings = family.pop("openings", None)
        if openings is None:
            cases.append(family)
            continue
        if len(openings) != 4 or len(set(openings)) != 4:
            raise ValueError(f"Expected four different openings for {family['id']}")
        for index, opening in enumerate(openings, 1):
            cases.append({**family, "id": f"{family['id']}.{index}",
                          "turns": [opening, *family["turns"]]})
    ids = [case["id"] for case in cases]
    if not cases or len(ids) != len(set(ids)):
        raise ValueError("Expected a nonempty dataset with distinct case IDs")
    for case in cases:
        if not case["goal"] or not 3 <= len(case["turns"]) <= 7:
            raise ValueError(f"Missing goal or invalid turn count for {case['id']}")
    return cases


def run_dialog(base, case):
    started = time.monotonic()
    result = {"id": case["id"], "goal": case["goal"], "turns": []}
    with httpx.Client(base_url=base, headers={"X-Demo-Profile": "training"},
                      timeout=60, trust_env=False) as client:
        try:
            selection = {key: case[key] for key in ("vehicle_id", "session_id")}
            dialog = client.post("dialogs", json=selection).raise_for_status().json()
            path = f"dialogs/{dialog['dialog_id']}"
            result["dialog_id"] = dialog["dialog_id"]

            def settled(response):
                state = response.raise_for_status().json()
                deadline = time.monotonic() + 80
                while state.get("pending"):
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Dialog still pending after 80 seconds")
                    time.sleep(.3)
                    state = client.get(path).raise_for_status().json()
                return state

            if case.get("diagnose"):
                dialog = settled(client.post(path + "/diagnose", json={"version": dialog["version"]}))
                result["diagnosis"] = dialog["diagnosis"]
            for question in case["turns"]:
                previous_count = len(dialog["messages"])
                turn_started = time.monotonic()
                response = client.post(path + "/messages", json={
                    "version": dialog["version"], "question": question,
                })
                dialog = settled(response)
                answers = [m for m in dialog["messages"][previous_count:] if m["role"] == "assistant"]
                if not answers:
                    raise ValueError("No answer for current turn")
                result["turns"].append({"question": question, "answers": answers,
                                        "trace_id": response.headers.get("x-trace-id"),
                                        "seconds": round(time.monotonic() - turn_started, 2)})
            persisted = client.get(path).raise_for_status().json()
            result["restored"] = (persisted["messages"] == dialog["messages"] and
                                  persisted["session_id"] == case["session_id"] and
                                  persisted["vehicle_id"] == case["vehicle_id"])
        except (httpx.HTTPError, ValueError, KeyError, TimeoutError) as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
    result["seconds"] = round(time.monotonic() - started, 2)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:8080/api/")
    parser.add_argument("--workers", choices=range(1, 5), default=1, type=int)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if urlsplit(args.url).hostname not in {"localhost", "127.0.0.1", "::1"}:
        parser.error("The benchmark is for the local training stand")
    cases = load_cases(args.dataset)
    if args.limit is not None:
        if args.limit < 1:
            parser.error("--limit must be positive")
        cases = cases[:args.limit]
    base = args.url.rstrip("/") + "/"
    with httpx.Client(trust_env=False, timeout=12) as client:
        ready = client.get(base.rsplit("/api/", 1)[0] + "/ready").raise_for_status().json()
    if ready["status"] != "ok":
        raise RuntimeError(f"Stand not ready: {ready}")
    fingerprint = hashlib.sha256(args.dataset.read_bytes()).hexdigest()
    print("Ready", ready, "cases", len(cases), flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    failed = 0
    with args.output.open("x", encoding="utf-8") as output, concurrent.futures.ThreadPoolExecutor(
        max_workers=args.workers
    ) as pool:
        jobs = [pool.submit(run_dialog, base, case) for case in cases]
        for index, job in enumerate(concurrent.futures.as_completed(jobs), 1):
            record = job.result()
            record.update(dataset_sha256=fingerprint, corpus=ready["corpus"])
            output.write(json.dumps(record, ensure_ascii=False) + "\n")
            output.flush()
            failed += int("error" in record or not record.get("restored"))
            if index < 5 or index % 20 == 0 or "error" in record:
                print(index, record["id"], record["seconds"], record.get("error", ""), flush=True)
    print(f"Finished {len(cases)} conversations; {failed} transport/history failures", flush=True)
    return int(failed > 0)


if __name__ == "__main__":
    sys.exit(main())
