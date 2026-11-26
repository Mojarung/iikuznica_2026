import hashlib
import json
from pathlib import Path

import pytest

from eval.dialog_sweep import load_cases
from eval.summarize_dialogs import GENERIC_REPLY, summarize


EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"


def test_working_dialogs_expand_to_checked_fleet_sessions():
    cases = load_cases(EVAL_DIR / "dialog_working.jsonl")
    fleet_path = EVAL_DIR.parent / "vendor/neurodvs/data/vehicles.json"
    vehicles = json.loads(fleet_path.read_text(encoding="utf-8"))["vehicles"]
    sessions = {
        (vehicle["vehicle_id"], session["session_id"]): vehicle["engine_model"]
        for vehicle in vehicles for session in vehicle["sessions"]
    }
    assert len(cases) == 200
    assert sum(len(case["turns"]) for case in cases) >= 600
    for case in cases:
        assert sessions[(case["vehicle_id"], case["session_id"])] == case["engine"]


def test_summary_flags_wrong_engine_and_leaves_semantic_review_open(tmp_path):
    dataset = tmp_path / "dataset.jsonl"
    result_path = tmp_path / "result.jsonl"
    case = {
        "id": "controls", "engine": "ЯМЗ-536", "goal": "Verify the answer",
        "pages": [["yamz-536-re", 173]], "turns": ["Допуск?", "Когда?", "Где страница?"],
    }
    dataset.write_text(json.dumps(case) + "\n", encoding="utf-8")
    evidence = {"manual_id": "yamz-236-re", "pdf_page": 31, "engine_scope": ["ЯМЗ-236М2"]}
    row = {
        "id": "controls", "dataset_sha256": hashlib.sha256(dataset.read_bytes()).hexdigest(),
        "restored": True, "turns": [
            {"question": "Допуск?", "answers": [{"text": "0,25 мм", "evidence": [evidence]}]},
            {"question": "Когда?", "answers": [{"text": GENERIC_REPLY}]},
            {"question": "Где страница?", "answers": [{"kind": "error", "text": "Поиск недоступен"}]},
        ],
    }
    result_path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    result = summarize(dataset, result_path)
    assert result["checks"]["wrong_engine_citations"] == 1
    assert result["checks"]["first_page_hits"] == 0
    assert result["checks"]["application_errors"] == 1
    assert result["checks"]["dialogs_with_default_refusal"] == 1
    assert result["cases_for_manual_review"][0]["manual_verdict"] is None

    row["turns"][1]["question"] = "Другая реплика"
    result_path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unexpected turn sequence"):
        summarize(dataset, result_path)
