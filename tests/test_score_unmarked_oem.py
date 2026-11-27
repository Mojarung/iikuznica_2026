import json

import pytest

from eval.photo.score_unmarked_oem import MANIFEST, score


@pytest.fixture
def paired_report():
    manifest = json.loads(MANIFEST.read_text())
    rows = []
    for source in manifest.values():
        for case in source["cases"]:
            frame = case["id"]
            common = {
                "id": frame, "input_sha256": case["jpeg_sha256"], "model": "fixture",
                "model_digest": "fixture-digest", "ollama_version": "fixture-version",
            }
            rows.append(common | {
                "variant": "baseline",
                "observation": {
                    "view": "local",
                    "part": "possible_water_pump" if frame == "honda-other-coolant" else "unknown",
                    "trace": "possible_moisture" if frame == "gm-reflection" else "unclear",
                },
            })
            outcome = (
                {"error": "ReadTimeout"} if frame == "jlr-drop" else {
                    "observation": {
                        "view": "detail_visible",
                        "mark": "droplet_shape" if frame == "gm-reflection" else case["acceptable_marks"][-1],
                    },
                }
            )
            rows.append(common | {"variant": "cues"} | outcome)
    return manifest, rows


def test_counts_quality_and_false_positives_separately(paired_report):
    summary = score(*paired_report)
    total = summary["total"]
    assert total["schema"] == {
        "baseline": {"valid": 6, "attempted": 6, "errors": {}},
        "cues": {"valid": 5, "attempted": 6, "errors": {"ReadTimeout": 1}},
    }
    assert total["cues_match"] == {"matched": 4, "valid": 5, "eligible": 6}
    assert total["baseline_moisture_on_reflection"]["matched"] == 1
    assert total["baseline_pump_on_other_component"] == {"matched": 1, "valid": 2, "eligible": 2}
    assert total["cues_droplet_on_reflection"]["matched"] == 1

    assert len(summary["series"]) == 4
    assert summary["series"]["MC-11030636-0001.pdf"]["cues_match"]["eligible"] == 2
    assert summary["series"]["MC-10219483-0001.pdf"]["cues_match"] == {
        "matched": 1, "valid": 1, "eligible": 2,
    }


def test_rejects_incomplete_duplicate_or_mismatched_pairs(paired_report):
    manifest, rows = paired_report
    with pytest.raises(ValueError, match="Incomplete report"):
        score(manifest, rows[:-1])
    with pytest.raises(ValueError, match="Unexpected or duplicate"):
        score(manifest, rows + [rows[-1]])
    changed = rows[0] | {"input_sha256": "wrong"}
    with pytest.raises(ValueError, match="Input hash differs"):
        score(manifest, [changed, *rows[1:]])
