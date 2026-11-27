"""Score an existing baseline+cues JSONL for the unmarked OEM frames."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from pydantic import ValidationError

from eval.photo.vision_eval import VARIANTS


MANIFEST = Path(__file__).with_name("unmarked-oem-cases.json")
PROTOCOLS = ("baseline", "cues")
DRY = {"dry_target", "dry_other_surface"}
OTHER = {"dry_other_surface", "wet_other_component"}


def counts(rows, variant, roles, matches):
    eligible = [row for row in rows if row["variant"] == variant and row["case"]["role"] in roles]
    valid = [row for row in eligible if row["observation"] is not None]
    return {
        "matched": sum(matches(row["observation"], row["case"]) for row in valid),
        "valid": len(valid),
        "eligible": len(eligible),
    }


def summarize(rows):
    def schema(variant):
        attempts = [row for row in rows if row["variant"] == variant]
        errors = Counter(row["error"] for row in attempts if row["error"])
        return {"valid": len(attempts) - sum(errors.values()), "attempted": len(attempts), "errors": dict(errors)}

    return {
        "schema": {variant: schema(variant) for variant in PROTOCOLS},
        "cues_match": counts(rows, "cues", {row["case"]["role"] for row in rows},
                             lambda observation, case: observation["mark"] in case["acceptable_marks"]),
        "baseline_moisture_on_dry": counts(rows, "baseline", DRY,
                                           lambda observation, _: observation["trace"] == "possible_moisture"),
        "baseline_moisture_on_reflection": counts(rows, "baseline", {"reflection_control"},
                                                  lambda observation, _: observation["trace"] == "possible_moisture"),
        "baseline_pump_on_other_component": counts(rows, "baseline", OTHER,
                                                    lambda observation, _: observation["part"] == "possible_water_pump"),
        "baseline_moisture_on_wet_pump": counts(rows, "baseline", {"wet_target"},
                                                lambda observation, _: observation["trace"] == "possible_moisture"),
        "cues_droplet_on_reflection": counts(rows, "cues", {"reflection_control"},
                                             lambda observation, _: observation["mark"] == "droplet_shape"),
    }


def score(manifest, report):
    cases = {}
    for source in manifest.values():
        for case in source["cases"]:
            if case["id"] in cases:
                raise ValueError(f"Duplicate manifest frame: {case['id']}")
            cases[case["id"]] = (source["file"], source["publisher"], case)

    expected = {(frame, variant) for frame in cases for variant in PROTOCOLS}
    captured = {}
    runs = set()
    for row in report:
        key = (row["id"], row["variant"])
        if key not in expected or key in captured:
            raise ValueError(f"Unexpected or duplicate frame and variant: {key}")
        series, publisher, case = cases[row["id"]]
        if row["input_sha256"] != case["jpeg_sha256"]:
            raise ValueError(f"Input hash differs for {key}")
        runs.add((row["model"], row["model_digest"], row["ollama_version"]))
        error = row.get("error")
        observation = None
        if not error:
            try:
                observation = VARIANTS[row["variant"]][1].model_validate(row.get("observation")).model_dump()
            except ValidationError:
                error = "ValidationError"
        captured[key] = {
            "series": series, "publisher": publisher, "case": case,
            "variant": row["variant"], "observation": observation, "error": error,
        }
    if missing := expected - captured.keys():
        raise ValueError(f"Incomplete report: {sorted(missing)}")
    if len(runs) != 1:
        raise ValueError("The report must use one model digest and one Ollama version")
    model, digest, version = runs.pop()
    rows = list(captured.values())
    by_series = defaultdict(list)
    for row in rows:
        by_series[row["series"]].append(row)
    return {
        "model": model, "model_digest": digest, "ollama_version": version,
        "frames": len(cases), "total": summarize(rows),
        "series": {
            series: {"publisher": selected[0]["publisher"], **summarize(selected)}
            for series, selected in sorted(by_series.items())
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    with args.report.open() as report:
        result = score(manifest, (json.loads(line) for line in report))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
