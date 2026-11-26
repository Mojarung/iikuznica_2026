"""Compare local readers using one snapshot of the retrieved evidence."""
import argparse
import hashlib
import json
from pathlib import Path

import httpx

from app.agent.quote_reader import read_quotes, reader_fragments
from app.config import Settings
from app.knowledge.ingest import read_rows
from app.knowledge.retrieve import Knowledge


def freeze(dataset, knowledge):
    cases = []
    for row in read_rows(dataset):
        engine = row["engine"]
        hits = knowledge.search("demo", engine, row["question"])
        extras = knowledge.page_passages("demo", engine, hits)
        unique = {hit["source_id"]: hit for hit in [*hits, *extras]}
        cases.append({**row, "fragments": reader_fragments(engine, unique.values())})
    return cases


def compare(snapshot, models, base_url, output):
    results = []
    with httpx.Client(trust_env=False) as client:
        for model in models:
            for row in snapshot:
                record = {"model": model, "id": row["id"]}
                try:
                    reply, details = read_quotes(client, base_url, model, row["engine"],
                                                 row["question"], row["fragments"], timeout=100)
                    record.update(details, reply=reply)
                except (httpx.HTTPError, ValueError, KeyError) as error:
                    record.update(error=f"{type(error).__name__}: {error}")
                results.append(record)
                output.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
                print(model, row["id"], record.get("elapsed_ms"), bool(record.get("reply")),
                      record.get("error", ""), flush=True)


def warmup(base_url, model):
    with httpx.Client(trust_env=False) as client:
        response = client.post(f"{base_url.rstrip('/')}/api/generate", timeout=240, json={
            "model": model, "keep_alive": "10m", "options": {"num_ctx": 8192},
        })
        response.raise_for_status()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--sha256")
    parser.add_argument("--warmup", action="store_true")
    parser.add_argument("models", nargs="+")
    args = parser.parse_args()
    digest = hashlib.sha256(args.dataset.read_bytes()).hexdigest()
    if args.sha256 and digest != args.sha256.lower():
        parser.error("Dataset hash mismatch")
    if args.snapshot.exists():
        frozen = json.loads(args.snapshot.read_text(encoding="utf-8"))
        if frozen["dataset_sha256"] != digest:
            parser.error("Snapshot belongs to another dataset")
    else:
        frozen = {"dataset_sha256": digest, "cases": freeze(args.dataset, Knowledge(Settings()))}
        args.snapshot.write_text(json.dumps(frozen, ensure_ascii=False, indent=2), encoding="utf-8")
    print("snapshot_sha256", hashlib.sha256(args.snapshot.read_bytes()).hexdigest(), flush=True)
    if args.warmup:
        for model in args.models:
            warmup(args.base_url, model)
            partial = args.output.with_suffix(f".{model.replace(':', '-')}.json")
            compare(frozen["cases"], [model], args.base_url, partial)
        return
    compare(frozen["cases"], args.models, args.base_url, args.output)


if __name__ == "__main__":
    main()
