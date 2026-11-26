"""Summarize observable API checks and list the evidence for manual review."""

import argparse
import hashlib
import json
from pathlib import Path

from eval.dialog_sweep import load_cases

GENERIC_REPLY = (
    "В применимых руководствах не найдено достаточного основания для ответа. "
    "Уточните узел и условия проверки либо передайте машину на дефектовку."
)


def summarize(dataset, results):
    cases = {case["id"]: case for case in load_cases(dataset)}
    fingerprint = hashlib.sha256(dataset.read_bytes()).hexdigest()
    rows = [json.loads(line) for line in results.read_text(encoding="utf-8").splitlines()]
    ids = {row["id"] for row in rows}
    if len(ids) != len(rows) or not ids <= cases.keys():
        raise ValueError("Unexpected or duplicated result IDs")
    if any(row["dataset_sha256"] != fingerprint for row in rows):
        raise ValueError("Results were generated with a different dataset")

    counters = dict(dialogs=len(rows), planned=len(cases), transport_errors=0, history_restored=0,
                    replies=0, application_errors=0, default_refusals=0, dialogs_with_default_refusal=0,
                    wrong_engine_citations=0, first_page_checks=0, first_page_hits=0)
    by_case = []
    for row in rows:
        case = cases[row["id"]]
        counters["transport_errors"] += int("error" in row)
        counters["history_restored"] += int(row.get("restored", False))
        notes = []
        submitted = [turn["question"] for turn in row["turns"]]
        expected = case["turns"][:len(submitted)] if "error" in row else case["turns"]
        if submitted != expected:
            raise ValueError(f"Unexpected turn sequence in {row['id']}")
        for index, turn in enumerate(row["turns"]):
            counters["replies"] += 1
            answers = turn["answers"]
            counters["application_errors"] += int(any(answer.get("kind") == "error" for answer in answers))
            generic = any(answer["text"].startswith(GENERIC_REPLY) for answer in answers)
            counters["default_refusals"] += int(generic)
            evidence = [item for answer in answers for item in answer.get("evidence", [])]
            wrong = [item for item in evidence if case["engine"] not in item["engine_scope"]]
            counters["wrong_engine_citations"] += len(wrong)
            pages = {(item["manual_id"], item["pdf_page"]) for item in evidence}
            if index == 0 and case.get("pages"):
                counters["first_page_checks"] += 1
                counters["first_page_hits"] += int(bool(pages.intersection(map(tuple, case["pages"]))))
            notes.append({"question": turn["question"],
                          "answers": [answer["text"] for answer in answers],
                          "trace_id": turn.get("trace_id"),
                          "was_generic_refusal": generic, "pages": sorted(pages)})
        counters["dialogs_with_default_refusal"] += int(any(turn["was_generic_refusal"] for turn in notes))
        by_case.append({"id": case["id"], "goal": case["goal"], "engine": case["engine"],
                        "manual_verdict": None, "turns": notes})
    return {"checks": counters, "cases_for_manual_review": sorted(by_case, key=lambda row: row["id"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("results", type=Path)
    parser.add_argument("--review", type=Path)
    args = parser.parse_args()
    summary = summarize(args.dataset, args.results)
    print(json.dumps(summary["checks"], ensure_ascii=False, indent=2))
    if args.review:
        args.review.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
