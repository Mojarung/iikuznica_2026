"""Check trace citations against the archived PDF revision and text layer."""

import argparse
import hashlib
import json
import unicodedata
from collections import Counter
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from pypdfium2 import PdfDocument


PDF_SYMBOLS = str.maketrans({"\uf0b1": "±", "\uf02d": "-", "\uf0b7": "•",
                             "−": "-", "–": "-", "—": "-", "ё": "е"})
BROKEN_REFERENCES = {"invalid_reference", "original_missing", "revision_mismatch", "page_missing"}


def normalize(value):
    value = value.replace("\r\n", "\n").replace("-\n", "").translate(PDF_SYMBOLS)
    return "".join(char for char in unicodedata.normalize("NFKC", value.casefold())
                   if not char.isspace() and not unicodedata.category(char).startswith("C"))


@lru_cache(maxsize=None)
def revision_ok(path, digest):
    with path.open("rb") as document:
        return hashlib.file_digest(document, "sha256").hexdigest() == digest


@lru_cache(maxsize=None)
def page_text(path, page):
    with PdfDocument(path) as document:
        if not 1 <= page <= len(document):
            return None
        with closing(document[page - 1]) as source, closing(source.get_textpage()) as text:
            return normalize(text.get_text_bounded())


def check(originals, item):
    digest, page = item.get("source_sha256"), item.get("pdf_page")
    if (not isinstance(digest, str) or len(digest) != 64
            or any(char not in "0123456789abcdef" for char in digest) or type(page) is not int):
        return "invalid_reference"
    path = originals / f"{digest}.pdf"
    if not path.is_file():
        return "original_missing"
    if not revision_ok(path, digest):
        return "revision_mismatch"
    text = page_text(path, page)
    if text is None:
        return "page_missing"
    quote = item.get("quote")
    if not isinstance(quote, str) or not normalize(quote):
        return "no_display_quote"
    if normalize(quote) in text:
        return "text_match"
    return "requires_visual_review"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("transcripts", type=Path)
    parser.add_argument("--originals", type=Path, default=Path("prepared/originals"))
    args = parser.parse_args()
    counters = Counter()
    with args.transcripts.open(encoding="utf-8") as results:
        for line in results:
            row = json.loads(line)
            for turn in row["turns"]:
                for answer in turn["answers"]:
                    for item in answer.get("evidence", []):
                        state = check(args.originals, item)
                        counters[state] += 1
                        if state != "text_match":
                            print(json.dumps({
                                "case": row["id"], "question": turn["question"], "state": state,
                                "manual": item.get("manual_id"), "page": item.get("pdf_page"),
                                "quote": item.get("quote", "")[:450], "trace_id": turn.get("trace_id"),
                            }, ensure_ascii=False))
    print(json.dumps({"citation_statuses": dict(counters)}, ensure_ascii=False))
    return int(any(counters[state] for state in BROKEN_REFERENCES))


if __name__ == "__main__":
    raise SystemExit(main())
