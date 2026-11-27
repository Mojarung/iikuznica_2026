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


def test_injection_timing_inspection_records_both_outcomes_and_prepares_one_draft(pg, monkeypatch):
    from app.api import sessions
    from app.fleet.seed import read_fleet, seed_fleet
    from app.main import create_app

    operation = "Совместить метку Е на муфте с меткой Д на указателе начала подачи топлива."
    source = SOURCE | {"manual_id": "yamz-236-rk", "manual": "236.01.01 РК", "pdf_page": 257,
                       "source_id": "timing-257", "text": operation, "quote": operation}
    monkeypatch.setattr(sessions, "timing_source", lambda knowledge, fleet_id: source)
    with pg.connection() as conn:
        seed_fleet(conn, "demo", read_fleet(Path("vendor/neurodvs/data/vehicles.json")))
    with TestClient(create_app(pool=pg, knowledge=object())) as client:
        d = client.post("/api/dialogs", json={"vehicle_id": "M333YK47", "session_id": "S-0005"}).json()
        url = f"/api/dialogs/{d['dialog_id']}"
        with pg.connection() as conn:
            conn.execute("UPDATE dialogs SET diagnosis = %s WHERE dialog_id = %s", (
                Jsonb(DIAGNOSIS | {"anomaly_type": "F08", "signal_quality": "good"}), d["dialog_id"],
            ))
        assert client.post(url + "/ticket", json={"version": d["version"]}).status_code == 422

        def say(question):
            response = client.post(url + "/messages", json={"version": d["version"], "question": question})
            assert response.status_code == 200, response.text
            return response.json()

        d = say("Метки совпали")
        assert d["injection_timing_inspection"] == "match"
        assert d["diagnosis"]["status"] == "anomaly" and d["ticket"] is None
        d = say("Проверил метки, они не совпали. Подготовь заявку на регулировку.")
        ticket = d["ticket"]
        assert d["injection_timing_inspection"] == "mismatch" and ticket["state"] == "draft"
        assert "несовпадение" in ticket["conclusion"] and "5.12.1" in ticket["conclusion"]
        assert ticket["operations"] == [operation] and ticket["references"][0]["pdf_page"] == 257
        assert client.get(url).json()["injection_timing_inspection"] == "mismatch"
        d = say("Метки не совпадают")
        assert d["ticket"]["id"] == ticket["id"] and d["ticket"]["version"] == ticket["version"]
        with pg.connection() as conn:
            assert conn.execute("SELECT count(*) AS count FROM ticket_outbox").fetchone()["count"] == 0

        d = say("Метки совпали")
        assert d["ticket"]["state"] == "canceled"
        assert d["diagnosis"]["status"] == "anomaly"
        assert client.post(url + "/ticket/confirm", json={"version": ticket["version"]}).status_code == 422
        d = say("Результат осмотра: метки не совпали")
        confirmed = client.post(url + "/ticket/confirm", json={"version": d["ticket"]["version"]})
        assert confirmed.status_code == 200 and confirmed.json()["state"] == "queued"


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


def test_suggested_priority_can_be_changed_and_confirmed(ticket_dialog, pg):
    client, url, set_diagnosis = ticket_dialog
    set_diagnosis(DIAGNOSIS | {"anomaly_score": 0.85})
    draft = client.post(url, json={"version": 1}).json()["ticket"]
    assert draft["urgency"] == "high"
    revised = client.patch(url, json={key: draft[key] for key in (
        "version", "conclusion", "operations", "spare_parts",
    )} | {"urgency": "low"})
    assert revised.status_code == 200
    confirmed = client.post(url + "/confirm", json={
        "version": revised.json()["version"], "warning_acknowledged": True, "dialog_version": 1,
    })
    assert confirmed.status_code == 200
    assert confirmed.json()["urgency"] == "low"


@pytest.mark.parametrize(("code", "score", "urgency"), [
    ("F02", 0.51, "high"), ("F03", 0.90, "high"),
    ("F11", 0.849, "low"), ("F11", 0.85, "medium"), ("F01", 0.849, "medium"),
])
def test_urgency_uses_base_criticality_and_at_most_one_step(code, score, urgency):
    from app.tickets.service import suggest_urgency

    assert suggest_urgency(code, score) == urgency


def test_diesel_fault_on_petrol_vehicle_is_model_error_without_manual_search_or_ticket(pg):
    import httpx

    from app.config import Settings
    from app.fleet.seed import read_fleet, seed_fleet
    from app.main import create_app

    fleet = read_fleet(Path("vendor/neurodvs/data/vehicles.json"))
    vehicle = next(vehicle for vehicle in fleet if vehicle.vehicle_id == "Y652CK98")
    session = next(session for session in vehicle.sessions if session.session_id == "S-0132")
    with pg.connection() as conn:
        seed_fleet(conn, "demo", [vehicle])

    class NoManualSearch:
        def search(self, *_args, **_kwargs):
            pytest.fail("A model error cannot start a search for fault evidence")

    def ml(request):
        assert request.url.path == "/diagnose"
        return httpx.Response(200, json=session.model_dump(mode="json", exclude={"checked_at"}))

    with httpx.Client(transport=httpx.MockTransport(ml)) as http:
        app = create_app(Settings(llm_model=None), pool=pg, knowledge=NoManualSearch(), http=http)
        with TestClient(app) as client:
            selection = {"vehicle_id": vehicle.vehicle_id, "session_id": session.session_id}
            dialog = client.post("/api/dialogs", json=selection).json()
            url = f"/api/dialogs/{dialog['dialog_id']}"
            checked = client.post(url + "/diagnose", json={"version": dialog["version"]})
            assert checked.status_code == 200
            result = checked.json()
            warning = result["diagnosis"]["model_conflict"]
            assert "Ошибка модели" in warning and "ЗМЗ-5234.10" in warning and "F08" in warning
            assert "Повторите проверку" in warning and "очную дефектовку" in warning
            assert result["diagnosis"]["anomaly_type"] == "F08" and not result["pending"]
            assert result["messages"] == [{"role": "assistant", "kind": "verdict", "text": warning}]
            assert client.get(url).json()["diagnosis"]["model_conflict"] == warning
            history = client.get("/api/fleet/Y652CK98").json()
            history_check = next(check for check in history["sessions"] if check["session_id"] == "S-0132")
            assert history_check["model_conflict"] == warning
            for path in ("/ticket", "/ticket/confirm"):
                response = client.post(url + path, json={"version": result["version"]})
                assert response.status_code == 422
                assert response.json()["detail"] == warning
            chat = client.post(url + "/messages", json={"version": result["version"], "question": "Создай заявку"}).json()
            assert chat["ticket"] is None and chat["messages"][-1]["text"] == warning
    with pg.connection() as conn:
        for table in ("tickets", "ticket_outbox"):
            assert conn.execute(f"SELECT count(*) AS count FROM {table}").fetchone()["count"] == 0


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
