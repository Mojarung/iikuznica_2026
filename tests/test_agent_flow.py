import httpx
import pytest


class Manuals:
    def search(self, fleet_id, engine, question, **kwargs):
        page = 31 if engine == "ЯМЗ-236М2" else 173
        return [{
            "source_id": f"page-{page}", "manual_id": f"manual-{page}",
            "manual": f"РЭ {engine}", "revision": "1", "pdf_page": page,
            "engine_scope": [engine], "section": "Клапанный механизм",
            "text": "Регулировку зазоров выполняют на холодном двигателе.",
            "bbox": None, "verified": True, "fault_code": "F01",
            "answer_text": "Регулировку зазоров выполняют на холодном двигателе.",
        }]


def test_button_diagnoses_fixture_then_searches_scoped_manual():
    from app.agent.graph import Agent
    from app.config import Settings

    calls = []

    def service(request):
        calls.append((request.url.host, request.url.path))
        return httpx.Response(200, json={
            "vehicle_id": "B418HK98", "session_id": "S-0009", "status": "anomaly",
            "anomaly_type": "F01", "anomaly_title": "Клапанный механизм",
            "anomaly_score": 0.90, "confidence": 0.82, "signal_quality": "warning",
            "description": "Слышен стук.", "model_version": "mock-v1",
        })

    with httpx.Client(transport=httpx.MockTransport(service)) as client:
        agent = Agent(Settings(ml_url="http://alternate-ml"), client, Manuals())
        result = agent.turn("diagnose", fleet_id="demo", vehicle_id="B418HK98",
                            session_id="S-0009", engine="ЯМЗ-236М2")
        assert calls == [("alternate-ml", "/diagnose")]
        assert result["diagnosis"]["status"] == "anomaly"
        assert "помех" in result["reply"]["text"]
        result = agent.turn("automatic", fleet_id="demo", vehicle_id="B418HK98",
                            session_id="S-0009", engine="ЯМЗ-236М2", diagnosis=result["diagnosis"])
        assert result["reply"]["evidence"][0]["pdf_page"] == 31


@pytest.mark.parametrize(("engine", "page"), [("ЯМЗ-236М2", 31), ("ЯМЗ-536", 173)])
def test_reference_routes_without_call_to_ml(engine, page):
    from app.agent.graph import Agent
    from app.config import Settings

    def unexpected(request):
        pytest.fail(f"unexpected HTTP request {request.url.path}")

    with httpx.Client(transport=httpx.MockTransport(unexpected)) as client:
        agent = Agent(Settings(), client, Manuals())
        result = agent.turn("question", fleet_id="demo", vehicle_id="B418HK98",
                            session_id="S-0009", engine=engine, question="Как проверить зазор клапанов?")
        assert result["tool"] == "search_manuals"
        assert result["reply"]["evidence"][0]["pdf_page"] == page


def test_unsupported_driving_permission_is_refused():
    from app.agent.graph import Agent
    from app.config import Settings

    with httpx.Client() as client:
        agent = Agent(Settings(), client, Manuals())
        result = agent.turn("question", fleet_id="demo", vehicle_id="B418HK98",
                            session_id="S-0009", engine="ЯМЗ-236М2", question="Можно перегнать машину?")
        assert "недостаточно" in result["reply"]["text"]
        assert "дефектовк" in result["reply"]["text"]
        assert not result["reply"].get("evidence")


@pytest.mark.parametrize(("engine", "question", "requested"), [
    ("ЯМЗ-236М2", "Какой зазор клапанов на ЯМЗ‑536?", "ЯМЗ-536"),
    ("ЯМЗ-536", "Как выставить зазор клапанов на YaMZ 236 M2?", "ЯМЗ-236М2"),
    ("ЗМЗ-40904.10", "Какие свечи подходят на ЗМЗ 40905.10?", "ЗМЗ-40905.10"),
    ("ЯМЗ-536", "Проверить зазор двигателя ЯМЗ‑238М2", "ЯМЗ-238М2"),
])
def test_explicit_engine_must_match_before_model_or_search(engine, question, requested):
    from app.agent.graph import Agent
    from app.config import Settings

    class ForbiddenTools:
        def invoke(self, *args):
            pytest.fail("the model must not resolve a vehicle scope conflict")

        def search(self, *args):
            pytest.fail("search must not run on a conflicting engine")

    with httpx.Client() as client:
        agent = Agent(Settings(llm_model=None), client, ForbiddenTools())
        agent.selector = ForbiddenTools()
        result = agent.turn("question", fleet_id="demo", vehicle_id="B418HK98",
                            session_id="S-0009", engine=engine, question=question)
    assert result["tool"] == "refuse"
    assert engine in result["reply"]["text"]
    assert requested in result["reply"]["text"]
    assert result["reply"]["evidence"] == []


@pytest.mark.parametrize("question", [
    "Какое давление масла при проверке клапанов?",
    "Как отрегулировать зазор редукционного клапана?",
    "Сколько миллиметров зазор клапанов на работающем двигателе?",
])
def test_verified_paragraph_must_answer_the_actual_question(question):
    from app.agent.graph import Agent
    from app.config import Settings

    with httpx.Client() as client:
        result = Agent(Settings(llm_model=None), client, Manuals()).turn(
            "question", fleet_id="demo", vehicle_id="B418HK98", session_id="S-0009",
            engine="ЯМЗ-236М2", question=question,
        )
    assert "достаточн" in result["reply"]["text"]
    assert result["reply"]["evidence"] == []


def test_model_cannot_create_draft_for_a_reference_question():
    from types import SimpleNamespace

    from app.agent.graph import Agent
    from app.config import Settings

    class MisroutedModel:
        def invoke(self, _messages):
            return SimpleNamespace(tool_calls=[{"name": "prepare_ticket", "args": {}}])

    with httpx.Client() as client:
        agent = Agent(Settings(llm_model=None), client, Manuals())
        agent.selector = MisroutedModel()
        result = agent.turn(
            "question", fleet_id="demo", vehicle_id="B418HK98", session_id="S-0009",
            engine="ЯМЗ-236М2", question="Как проверить зазор клапанов?",
        )
    assert result["tool"] == "search_manuals"
    assert result["reply"]["evidence"][0]["pdf_page"] == 31


def test_only_own_dialog_can_supply_subject_for_a_temperature_follow_up(pg):
    from pathlib import Path

    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.fleet.seed import read_fleet, seed_fleet
    from app.main import create_app

    with pg.connection() as connection:
        seed_fleet(connection, "demo", read_fleet(Path("vendor/neurodvs/data/vehicles.json")))
    selection = {"vehicle_id": "B418HK98", "session_id": "S-0009"}
    with TestClient(create_app(Settings(llm_model=None), pool=pg, knowledge=Manuals())) as client:
        first = client.post("/api/dialogs", json=selection).json()
        second = client.post("/api/dialogs", json=selection).json()
        url = f"/api/dialogs/{first['dialog_id']}/messages"
        answer = client.post(url, json={"version": first["version"],
                                        "question": "Как проверить зазор клапанов?"}).json()
        follow_up = client.post(url, json={"version": answer["version"], "question": "А на прогретом?"}).json()
        independent = client.post(
            f"/api/dialogs/{second['dialog_id']}/messages",
            json={"version": second["version"], "question": "А на прогретом?"},
        ).json()
    assert follow_up["messages"][-1]["evidence"][0]["pdf_page"] == 31
    assert not independent["messages"][-1].get("evidence")
