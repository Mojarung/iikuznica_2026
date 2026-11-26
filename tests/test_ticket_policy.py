from pathlib import Path

from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
import pytest


DIAGNOSIS = {
    "status": "anomaly", "anomaly_type": "F01", "anomaly_title": "Клапанный механизм",
    "description": "Слышен металлический стук.", "confidence": 0.82, "signal_quality": "warning",
}
QUOTE = "Величина теплового зазора у впускного и выпускного клапанов регулируется в пределах 0,25-0,30 мм."
SOURCE = {
    "source_id": "valve-31", "manual_id": "yamz-236-re", "manual": "236-3902150-Б РЭ", "pdf_page": 31,
    "engine_scope": ["ЯМЗ-236М2"], "fault_code": "F01", "verified": True,
    "text": QUOTE, "answer_text": "Проверить зазор.",
}


@pytest.fixture
def ticket_dialog(pg):
    from app.fleet.seed import read_fleet, seed_fleet
    from app.main import create_app

    with pg.connection() as conn:
        seed_fleet(conn, "demo", read_fleet(Path("vendor/neurodvs/data/vehicles.json")))
    with TestClient(create_app(pool=pg, knowledge=object())) as client:
        created = client.post("/api/dialogs", json={"vehicle_id": "B418HK98", "session_id": "S-0009"})
        assert created.status_code == 201
        dialog_id = created.json()["dialog_id"]

        def set_diagnosis(diagnosis=DIAGNOSIS, evidence=(SOURCE,)):
            with pg.connection() as conn:
                conn.execute(
                    "UPDATE dialogs SET diagnosis = %s, messages = %s WHERE dialog_id = %s",
                    (Jsonb(diagnosis), Jsonb([{"kind": "verdict"}, {"evidence": evidence}]), dialog_id),
                )

        set_diagnosis()
        yield client, f"/api/dialogs/{dialog_id}/ticket", set_diagnosis


def test_warning_needs_explicit_acknowledgement_of_current_dialog(ticket_dialog, pg):
    client, url, _ = ticket_dialog
    ticket = client.post(url, json={"version": 1}).json()["ticket"]
    version = {"version": ticket["version"]}
    for extra in ({}, {"warning_acknowledged": "true"}, {"warning_acknowledged": True, "dialog_version": 2}):
        response = client.post(url + "/confirm", json=version | extra)
        assert response.status_code in (409, 422)
    with pg.connection() as conn:
        assert conn.execute("SELECT count(*) AS count FROM ticket_outbox").fetchone()["count"] == 0
    acknowledged = client.post(url + "/confirm", json=version | {
        "warning_acknowledged": True, "dialog_version": 1,
    })
    assert acknowledged.status_code == 200
    assert acknowledged.json()["state"] == "queued"
    with pg.connection() as conn:
        assert conn.execute("SELECT count(*) AS count FROM ticket_outbox").fetchone()["count"] == 1


@pytest.mark.parametrize("change", [{"confidence": 0.49}, {"signal_quality": "bad", "status": "check_failed"}])
def test_unusable_result_cannot_create_or_confirm_a_ticket(ticket_dialog, pg, change):
    client, url, set_diagnosis = ticket_dialog
    set_diagnosis(DIAGNOSIS | change)
    response = client.post(url, json={"version": 1})
    assert response.status_code == 422
    assert "Повторите запись" in response.json()["detail"]
    set_diagnosis()
    ticket = client.post(url, json={"version": 1}).json()["ticket"]
    set_diagnosis(DIAGNOSIS | change)
    response = client.post(url + "/confirm", json={
        "version": ticket["version"], "warning_acknowledged": True, "dialog_version": 1,
    })
    assert response.status_code == 422
    assert "Повторите запись" in response.json()["detail"]
    with pg.connection() as conn:
        assert conn.execute("SELECT count(*) AS count FROM ticket_outbox").fetchone()["count"] == 0


def test_ticket_operations_use_only_current_scoped_manual_quote(ticket_dialog, pg):
    client, url, set_diagnosis = ticket_dialog
    wrong_engine = SOURCE | {"source_id": "different-engine", "engine_scope": ["ЯМЗ-536"]}
    wrong_node = SOURCE | {"source_id": "different-node", "fault_code": "F02"}
    set_diagnosis(evidence=(wrong_engine, wrong_node, SOURCE | {"verified": False}))
    empty = client.post(url, json={"version": 1}).json()["ticket"]
    assert not empty["operations"] and not empty["references"]

    set_diagnosis()
    checked = client.post(url, json={"version": 1}).json()["ticket"]
    assert checked["version"] > empty["version"]
    assert checked["operations"] == [QUOTE]
    assert checked["references"][0]["pdf_page"] == 31

    set_diagnosis(evidence=(wrong_node,))
    response = client.post(url + "/confirm", json={
        "version": checked["version"], "warning_acknowledged": True, "dialog_version": 1,
    })
    assert response.status_code == 422
    with pg.connection() as conn:
        assert conn.execute("SELECT count(*) AS count FROM ticket_outbox").fetchone()["count"] == 0


@pytest.mark.parametrize("diagnosis", [
    DIAGNOSIS | {"status": "check_failed", "signal_quality": "bad", "confidence": None},
    DIAGNOSIS | {"confidence": 0.49},
])
def test_unusable_verdict_asks_for_new_recording_without_engine_hypothesis(diagnosis):
    from app.agent.evidence import make_verdict

    verdict = make_verdict(diagnosis)["text"]
    assert "Повторите запись" in verdict
    assert diagnosis["anomaly_title"] not in verdict
    if diagnosis["signal_quality"] == "warning":
        assert "помех" in verdict and "0,50" in verdict
