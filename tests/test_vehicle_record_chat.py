from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api.sessions import previous_vehicle_record
from app.config import Settings
from app.fleet.seed import Session, Vehicle, seed_fleet
from app.main import create_app


def vehicle_with_checks(vehicle_id, checks):
    sessions = [
        Session(vehicle_id=vehicle_id, session_id=sid, checked_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=i),
                status="anomaly", anomaly_type=code, anomaly_title=code, anomaly_score=score, confidence=confidence,
                signal_quality=quality, description="", model_version="test")
        for i, (sid, code, score, confidence, quality) in enumerate(checks)
    ]
    return Vehicle(vehicle_id=vehicle_id, garage_no="test", make="test", model=None, vehicle_type="автобус",
                   engine_model="ЗМЗ-5234.10", fuel="бензин", sessions=sessions)


@pytest.fixture
def fleet(pg):
    vehicles = [
        vehicle_with_checks("bus-a", [
            ("S-9001", "F05", 0.59, 0.53, "warning"), ("S-9002", "F06", 0.72, 0.81, "good"),
            ("S-9003", "F05", 0.76, 0.84, "good"), ("S-9004", "F08", 0.82, 0.89, "good"),
        ]),
        vehicle_with_checks("bus-b", [("S-9011", "F05", 0.88, 0.71, "good")]),
    ]
    with pg.connection() as conn:
        seed_fleet(conn, "demo", vehicles)
        # Same vehicle and identifier in another fleet, different facts.
        seed_fleet(conn, "training", [vehicle_with_checks("bus-a", [("S-9011", "F05", 0.91, 0.96, "good")])])
    return pg


@pytest.fixture
def chat(fleet):
    with TestClient(create_app(Settings(reader_provider="ollama", dialog_context_model=None),
                               pool=fleet, knowledge=object())) as client:
        yield client


def ask(client, dialog, question):
    return client.post(f"/api/dialogs/{dialog['dialog_id']}/messages", json={
        "version": dialog["version"], "question": question,
    }).raise_for_status().json()


def test_named_records_are_scoped_and_do_not_switch_the_open_check(chat):
    selection = {"vehicle_id": "bus-a", "session_id": "S-9003"}
    dialog = chat.post("/api/dialogs", json=selection).raise_for_status().json()
    result = ask(chat, dialog, "Для сменщика выпиши данные s-9001, S-9011 и S-9003.")
    reply = result["messages"][-1]
    assert result["session_id"] == selection["session_id"] and result["diagnosis"] is None
    assert reply["history_session_ids"] == ["S-9001", "S-9011", "S-9003"]
    first, foreign, last, *_ = reply["text"].split("\n\n")
    assert "S-9001" in first and "0,59" in first and "0,53" in first and "помехами" in first
    assert "отсутствует" in foreign and "bus-b" not in foreign and "0,96" not in foreign
    assert "S-9003" in last and "0,76" in last and "0,84" in last and "хорошее" in last


def test_incompatible_fault_keeps_its_boundary_with_no_language_model(chat):
    dialog = chat.post("/api/dialogs", json={"vehicle_id": "bus-a", "session_id": "S-9004"}).json()
    for question in ("Объясни результат S-9004.", "И что же вышло из строя?"):
        dialog = ask(chat, dialog, question)
        reply = dialog["messages"][-1]
        assert reply["record_conflict"] and reply["record_session_id"] == "S-9004"
        assert "Причина поломки не установлена" in reply["text"]
        assert "0,89" in reply["text"] and not dialog["ticket"]


def test_previous_lookup_filters_by_subject_before_taking_latest(fleet):
    row = dict(fleet_id="demo", vehicle_id="bus-a", session_id="S-9003",
               checked_at=datetime(2026, 1, 3, tzinfo=UTC), engine="ЗМЗ-5234.10", fuel="бензин")
    with fleet.connection() as conn:
        match = previous_vehicle_record(conn, row, "Какая прошлая запись указывала на генератор?")
        assert match["history_session_ids"] == ["S-9001"]
        first = dict(row, session_id="S-9001", checked_at=datetime(2026, 1, 1, tzinfo=UTC))
        assert "предыдущей проверки нет" in previous_vehicle_record(conn, first, "До этого был генератор?")["text"]


def test_explicit_open_check_overrides_last_history_lookup(chat):
    dialog = chat.post("/api/dialogs", json={"vehicle_id": "bus-a", "session_id": "S-9003"}).json()
    historical = ask(chat, dialog, "Покажи S-9001.")
    assert "0,53" in historical["messages"][-1]["text"]
    current = ask(chat, historical, "Какая уверенность в выбранной проверке?")
    reply = current["messages"][-1]
    assert reply["record_session_id"] == "S-9003" and "0,84" in reply["text"]
