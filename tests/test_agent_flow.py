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
