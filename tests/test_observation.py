import json
from pathlib import Path

import pytest
import httpx

from app.agent.graph import Agent
from app.api import sessions as sessions_api
from app.config import Settings
from app.integrations import observation
from app.integrations.observation import UNKNOWN_DESCRIPTION, public_history, public_observation


@pytest.fixture(scope="module")
def sessions():
    data = Path("vendor/neurodvs/data/vehicles.json").read_text(encoding="utf-8")
    return {session["session_id"]: session for vehicle in json.loads(data)["vehicles"]
            for session in vehicle["sessions"]}


@pytest.mark.parametrize("session_id", ["S-0043", "S-0113", "S-0195"])
def test_unreviewed_mock_text_stays_out_of_answers_and_saved_view(sessions, session_id):
    raw = sessions[session_id]
    sanitized = public_observation(raw)
    assert sanitized["description"] == UNKNOWN_DESCRIPTION
    assert sanitized["status"] == raw["status"]
    assert sanitized["anomaly_type"] == raw["anomaly_type"]

    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=raw))
    with httpx.Client(transport=transport) as client:
        agent = Agent(Settings(llm_model=None, reader_model=None), client, None)
        result = agent.turn("diagnose", engine="ЯМЗ-236М2", session_id=session_id, vehicle_id=raw["vehicle_id"])
    assert raw["description"] not in result["reply"]["text"]
    assert result["diagnosis"]["status"] == raw["status"]

    historic = f"По записи {session_id}: {raw['description']}."
    messages = [{"role": "assistant", "text": historic}, {"role": "user", "text": historic}]
    visible = public_history(messages, raw)
    assert raw["description"] not in visible[0]["text"]
    assert visible[1] == messages[1]
    assert messages[0]["text"] == historic


def test_normal_mock_observation_survives_and_unknown_title_is_replaced(sessions, monkeypatch):
    raw = sessions["S-0083"]
    reviewed = (raw["status"], raw["anomaly_type"], raw["description"])
    monkeypatch.setattr(observation, "reviewed_descriptions", lambda: frozenset({reviewed}))
    assert public_observation(raw) == raw
    new_producer = raw | {"model_version": "new-model", "anomaly_title": "Внешнее описание"}
    result = public_observation(new_producer)
    assert result["anomaly_title"] == raw["anomaly_title"]
    assert result["description"] == UNKNOWN_DESCRIPTION


@pytest.mark.parametrize("session_id, updates, expected, absent", [
    ("S-0005", {}, ("код сигнала F08", "Оценка отклонения — 0,76", "Уверенность модели — 0,73"), ()),
    ("S-0001", {"anomaly_score": 0, "confidence": 0},
     ("Оценка отклонения — 0,00", "Уверенность модели — 0,00"), ("код сигнала",)),
    ("S-0003", {}, ("Численная уверенность отсутствует",), ("Оценка отклонения", "код сигнала")),
])
def test_selected_record_summary_uses_available_structured_fields(sessions, session_id, updates, expected, absent):
    row = {"session_id": session_id, "engine": "ЯМЗ-236М2", "fuel": "дизель", "messages": [],
           "diagnosis": sessions[session_id] | updates}
    reply = sessions_api.selected_record_reply(None, row, "Что получилось по выбранной проверке?")
    for value in expected:
        assert value in reply["text"]
    for value in absent:
        assert value not in reply["text"]
    assert reply["record_session_id"] == session_id


def test_failed_record_explains_a_reviewed_reason_and_hides_it_if_review_is_revoked(sessions, monkeypatch):
    raw = sessions["S-0003"]
    row = {"session_id": raw["session_id"], "vehicle_id": raw["vehicle_id"], "engine": "ЯМЗ-236М2",
           "fuel": "дизель", "fleet_id": "demo", "dialog_id": "dialog", "version": 1,
           "pending": False, "messages": [], "diagnosis": None}
    monkeypatch.setattr(sessions_api, "selected_record_fixture", lambda *args: raw)
    monkeypatch.setattr(sessions_api.service, "get", lambda *args: None)
    question = "Каково качество выбранного замера?"
    monkeypatch.setattr(observation, "reviewed_descriptions", lambda: frozenset())
    assert raw["description"] not in sessions_api.selected_record_reply(None, row, question)["text"]
    reviewed = frozenset({(raw["status"], "", raw["description"])})
    monkeypatch.setattr(observation, "reviewed_descriptions", lambda: reviewed)
    reply = sessions_api.selected_record_reply(None, row, question)
    assert raw["description"] in reply["text"]
    row["messages"] = [{"role": "assistant", **reply}]
    monkeypatch.setattr(observation, "reviewed_descriptions", lambda: frozenset())
    assert raw["description"] not in sessions_api.dialog_response(None, row)["messages"][0]["text"]
