"""Measure exact part-number retrieval on scoped factory-manual windows in a prepared corpus."""
import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from app.config import Settings
from app.knowledge.retrieve import (
    IDENTIFIER_DASHES, PART_IDENTIFIER, Knowledge, eligible_passage, local_fragments,
)


def identifiers(text):
    return set(PART_IDENTIFIER.findall(text.translate(IDENTIFIER_DASHES)))


def cases(directory):
    pages = defaultdict(set)
    for hit in local_fragments(directory):
        if hit.get("conditional_engine_scope") or not eligible_passage(hit, ""):
            continue
        for number in identifiers(hit["text"]):
            for engine in hit["engine_scope"]:
                pages[engine, number].add((hit["manual_id"], hit["pdf_page"]))
    for (engine, number), expected in sorted(pages.items()):
        family = number.partition("-")[0]
        hashed = hashlib.sha256(family.encode()).digest()
        # Revisions of the same part always belong to the same split.
        split = "dev" if hashed[0] % 2 == 0 else "holdout"
        query = ["Где в руководстве упоминается деталь {}?",
                 "На какой странице искать обозначение {}?",
                 "Нужна страница с каталожным номером {}."][hashed[1] % 3].format(number)
        yield split, engine, number, query, expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--split", choices=["dev", "holdout"], required=True)
    parser.add_argument("--mode", choices=["lexical", "hybrid"], default="hybrid")
    args = parser.parse_args()
    knowledge = Knowledge(Settings())
    summary = defaultdict(int)
    with args.output.open("x", encoding="utf-8") as out:
        for split, engine, number, query, expected in cases(args.directory):
            if split != args.split:
                continue
            if knowledge._version("training", engine) != args.directory.name:
                raise RuntimeError("Corpus revision mismatch")
            hits = knowledge.search("training", engine, query, mode=args.mode)
            exact = [number in identifiers(h["text"]) and (h["manual_id"], h["pdf_page"]) in expected
                     for h in hits]
            record = dict(engine=engine, number=number, query=query, top1=bool(exact and exact[0]),
                          top5=any(exact), pages=[[h["manual_id"], h["pdf_page"]] for h in hits])
            print(json.dumps(record, ensure_ascii=False), file=out)
            summary["count"] += 1
            for metric in ("top1", "top5"):
                summary[metric] += record[metric]
    print(dict(summary))


if __name__ == "__main__":
    main()
