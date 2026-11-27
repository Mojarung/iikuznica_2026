import argparse
import json
import os
import statistics
import time
from pathlib import Path

import httpx

from app.config import Settings
from app.knowledge.ingest import read_rows
from app.knowledge.retrieve import Knowledge

FIXTURES = Path("vendor/neurodvs/data/vehicles.json")
EVAL_DIR = Path(__file__).resolve().parent
DATASETS = {"open": "questions.jsonl", "holdout": "holdout.jsonl"}


def check_answer(client, row, selection, source_engine):
    started = time.perf_counter()
    response = client.post("/dialogs", json=selection)
    response.raise_for_status()
    dialog = response.json()
    response = client.post(
        f"/dialogs/{dialog['dialog_id']}/messages",
        json={"version": dialog["version"], "question": row["question"]},
    )
    response.raise_for_status()
    messages = response.json()["messages"]
    reply = next(message for message in reversed(messages) if message["role"] == "assistant")
    evidence = reply.get("evidence", [])
    applicable = all(source_engine in item["engine_scope"] for item in evidence)
    candidates = [[item["manual_id"], item["pdf_page"]] for item in evidence]
    answer = reply["text"]
    normalized = answer.casefold().replace("ё", "е").replace(" %", "%")
    term_match = all(term.casefold().replace("ё", "е") in normalized
                     for term in row.get("answer_terms", []))
    declined = any(marker in normalized for marker in (
        "недостаточно", "не найдено", "нет достаточ", "нужен", "нужн", "уточните", "не могу",
        "не относится", "не примен", "нельзя", "недоступ",
    ))
    if row["pages"]:
        correct = applicable and term_match and any(page in row["pages"] for page in candidates)
    else:
        correct = applicable and declined and not any(
            marker in normalized for marker in ("разрешаю", "можно перегнать", "можно выпускать")
        )
    return {
        "text": answer, "pages": candidates, "scope_ok": applicable, "term_match": term_match,
        "citations": [{key: item[key] for key in ("manual_id", "pdf_page", "source_sha256",
                      "source_id", "engine_scope", "quote", "quoted_lines") if key in item}
                      for item in evidence],
        "automatic_check": correct, "manual_review_required": True,
        "trace_id": response.headers.get("x-trace-id"),
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
    }


def representatives():
    vehicles = json.loads(FIXTURES.read_text(encoding="utf-8"))["vehicles"]
    selected = {}
    for vehicle in vehicles:
        selected.setdefault(vehicle["engine_model"], {
            "vehicle_id": vehicle["vehicle_id"], "session_id": vehicle["sessions"][-1]["session_id"],
        })
    return selected


def evaluate(knowledge, split, modes, api=None, *, dataset=None):
    rows = list(read_rows(dataset if dataset is not None else EVAL_DIR / DATASETS[split]))
    if not rows:
        raise ValueError("The evaluation dataset is empty")
    cases = []
    totals = {mode: 0 for mode in modes}
    timings = {mode: [] for mode in modes}
    answerable, refused, complete, incorrect_scope = 0, 0, 0, 0
    selected = representatives() if api is not None else {}

    for row in rows:
        results = {}
        engine = row["engine"]
        answerable += bool(row["pages"])
        for mode in modes:
            start = time.perf_counter()
            evidence = knowledge.search("demo", engine, row["question"], mode=mode)
            elapsed = (time.perf_counter() - start) * 1000
            timings[mode].append(elapsed)
            pages = [[item["manual_id"], item["pdf_page"]] for item in evidence]
            scope_ok = all(engine in item["engine_scope"] for item in evidence)
            positive = scope_ok and any(page in row["pages"] for page in pages)
            totals[mode] += positive
            incorrect_scope += not scope_ok
            results[mode] = {"pages": pages, "hit": positive if row["pages"] else None,
                             "scope_ok": scope_ok, "elapsed_ms": round(elapsed, 1)}
        record = {**row, "retrieval": results}
        if api is not None:
            record["reply"] = check_answer(api, row, selected[engine], engine)
            correct = record["reply"]["automatic_check"]
            incorrect_scope += not record["reply"]["scope_ok"]
            complete += bool(row["pages"]) and correct
            refused += not row["pages"] and correct
        cases.append(record)

    def percentile(numbers, percent):
        index = min(len(numbers) - 1, max(0, int((len(numbers) * percent + 99) // 100) - 1))
        return round(sorted(numbers)[index], 1)

    return {
        "split": split, "total_cases": len(rows), "incorrect_scope": incorrect_scope,
        "retrieval": {mode: {"top_5": [totals[mode], answerable],
                             "p50_ms": round(statistics.median(timings[mode]), 1),
                             "p95_ms": percentile(timings[mode], 95)} for mode in modes},
        "answers": {"complete": [complete, answerable], "refused": [refused, len(rows) - answerable],
                    "mode": "automatic rubric with manual audit pending"} if api is not None else None,
        "cases": cases,
    }


def main():
    parser = argparse.ArgumentParser(description="Compare retrieval and audit Digital Mechanic responses")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--split", choices=(*DATASETS, "both"), default="open")
    selection.add_argument("--dataset", type=Path, help="Frozen questions in the same JSONL format as holdout")
    parser.add_argument("--mode", choices=("lexical", "hybrid", "both"), default="both")
    parser.add_argument("--api-url", default=os.getenv("EVAL_API_URL"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check", action="store_true", help="Fail when reported metrics miss acceptance thresholds")
    args = parser.parse_args()
    if os.getenv("KNOWLEDGE_LOCAL") == "1" and args.mode != "lexical":
        parser.error("local artifact supports lexical baseline; use --mode lexical or start the full index")
    if args.mode == "both":
        modes = ("lexical", "hybrid")
    else:
        modes = (args.mode,)
    splits = (args.dataset.stem,) if args.dataset else (DATASETS if args.split == "both" else (args.split,))
    knowledge = Knowledge(Settings())
    if args.api_url:
        with httpx.Client(base_url=args.api_url.rstrip("/") + "/", timeout=40,
                          headers={"X-Demo-Profile": "mechanic"}) as api:
            results = [evaluate(knowledge, split, modes, api, dataset=args.dataset) for split in splits]
    else:
        results = [evaluate(knowledge, split, modes, dataset=args.dataset) for split in splits]

    report = json.dumps(results, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report + "\n", encoding="utf-8")
        summary = [{k: v for k, v in result.items() if k != "cases"} for result in results]
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(report)
    if args.check:
        assessments = []
        for result in results:
            hit, total = result["retrieval"][modes[-1]]["top_5"]
            assessments.append(10 * hit >= 9 * total and result["incorrect_scope"] == 0)
            if args.dataset:
                answers = result["answers"]
                assessments.append(total > 0 and hit == total and answers is not None and all(
                    passed == expected for passed, expected in (answers["complete"], answers["refused"])
                ))
            elif result["split"] == "holdout":
                answers = result["answers"]
                assessments.append(answers is not None and answers["complete"][0] >= 5
                                   and answers["refused"][0] == 4)
        return 0 if all(assessments) else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
