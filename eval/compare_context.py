"""Compare locally hosted pipeline variants on the same ordered dialogue cases."""

import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from eval.dialog_sweep import run_dialog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--variant", action="append", required=True, metavar="LABEL=LOCAL_URL")
    args = parser.parse_args()
    variants = {}
    for option in args.variant:
        label, separator, url = option.partition("=")
        if not separator or not label or urlsplit(url).hostname not in {"127.0.0.1", "::1", "localhost"}:
            parser.error("Use LABEL=http://127.0.0.1:PORT/api/ for each variant")
        variants[label] = url
    with args.output.open("x", encoding="utf-8") as output:
        for line in args.dataset.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            case = json.loads(line)
            for label, url in variants.items():
                result = run_dialog(url, case)
                answer = result["turns"][-1]["answers"] if result["turns"] else []
                pages = [[item["manual_id"], item["pdf_page"]]
                         for reply in answer for item in reply.get("evidence", [])]
                hit = len(result["turns"]) == len(case["turns"]) and any(
                    page in case["pages"] for page in pages
                )
                result.update(variant=label, expected_pages=case["pages"], last_page_hit=hit)
                output.write(json.dumps(result, ensure_ascii=False) + "\n")
                output.flush()
                print(f"{case['id']} {label} page_hit={hit} {result.get('error', '')}", flush=True)


if __name__ == "__main__":
    main()
