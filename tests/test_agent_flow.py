import httpx
import pytest


class Manuals:
    def search(self, fleet_id, engine, question, **kwargs):
        page = 31 if engine == "ЯМЗ-236М2" else 173
        return [{
            "source_id": f"page-{page}", "manual_id": "yamz-236-re" if page == 31 else "yamz-536-re",
            "manual": f"РЭ {engine}", "revision": "1", "pdf_page": page,
            "engine_scope": [engine], "section": "Клапанный механизм",
            "text": "Регулировку зазоров выполняют на холодном двигателе.",
            "bbox": None, "verified": True, "fault_code": "F01",
            "answer_text": "Регулировку зазоров выполняют на холодном двигателе.",
        }]


def test_read_only_record_question_uses_selected_session_and_keeps_it_in_context(pg):
    from pathlib import Path

    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.fleet.seed import read_fleet, seed_fleet
    from app.main import create_app

    with pg.connection() as conn:
        seed_fleet(conn, "demo", read_fleet(Path("vendor/neurodvs/data/vehicles.json")))

    def unexpected(request):
        pytest.fail(f"reading a stored check must not call {request.url.path}")

    with httpx.Client(transport=httpx.MockTransport(unexpected)) as upstream, TestClient(
        create_app(Settings(), pool=pg, knowledge=Manuals(), http=upstream),
    ) as api:
        dialog = api.post("/api/dialogs", json={"vehicle_id": "E069PP47", "session_id": "S-0134"}).raise_for_status().json()
        url = f"/api/dialogs/{dialog['dialog_id']}/messages"
        for question in ("Что в открытой проверке, аномалию отметили?", "А какая у модели уверенность?"):
            dialog = api.post(url, json={"version": dialog["version"], "question": question}).raise_for_status().json()
            reply = dialog["messages"][-1]["text"]
            assert "S-0134" in reply and "0,74" in reply and "норма" in reply
            assert dialog["diagnosis"] is None and dialog["ticket"] is None


def test_record_followup_can_resolve_an_implicit_reference_after_reopening_the_dialog(pg):
    import json
    from pathlib import Path

    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.fleet.seed import read_fleet, seed_fleet
    from app.main import create_app

    with pg.connection() as conn:
        seed_fleet(conn, "demo", read_fleet(Path("vendor/neurodvs/data/vehicles.json")))
    question = "Есть ли в ней уверенность числом?"

    def complete(request):
        assert request.url.path == "/api/chat"
        data = json.loads(request.content)
        assert json.loads(data["messages"][1]["content"]) == {"question": question, "previous_source": "record"}
        assert set(data["format"]["properties"]["action"]["enum"]) == {
            "record", "previous_record", "inference", "physical_reading", "current_condition", "manual", "mixed", "social", "other",
        }
        return httpx.Response(200, json={"message": {"content": '{"action":"record"}'}})

    with httpx.Client(transport=httpx.MockTransport(complete)) as upstream, TestClient(
        create_app(Settings(dialog_context_model="fixture"), pool=pg, knowledge=Manuals(), http=upstream),
    ) as api:
        dialog = api.post("/api/dialogs", json={"vehicle_id": "E069PP47", "session_id": "S-0134"}).raise_for_status().json()
        path = f"/api/dialogs/{dialog['dialog_id']}"
        dialog = api.post(path + "/messages", json={
            "version": dialog["version"], "question": "Что в открытой проверке, аномалию отметили?",
        }).raise_for_status().json()
        reopened = api.get(path).raise_for_status().json()
        answer = api.post(path + "/messages", json={
            "version": reopened["version"], "question": question,
        }).raise_for_status().json()
        assert reopened["messages"][-1]["record_session_id"] == "S-0134"
        assert answer["messages"][-1]["record_session_id"] == "S-0134"
        assert "0,74" in answer["messages"][-1]["text"]


@pytest.mark.parametrize("question, previous", [
    ("Что по РК?", {"kind": "history", "record_session_id": "S-0134"}),
    ("А по руководству?", {"kind": "history", "record_session_id": "S-0134"}),
    ("Какая уверенность у S-0157?", {"kind": "history", "record_session_id": "S-0134"}),
    ("А что по ней?", {"kind": "evidence", "evidence": [{"source_id": "manual"}]}),
    ("А что по ней?", {"kind": "history", "record_session_id": "S-0135"}),
])
def test_record_followup_respects_explicit_switches_and_most_recent_source(question, previous):
    from app.agent.graph import Agent
    from app.api.sessions import record_followup_action
    from app.config import Settings

    def unexpected(request):
        pytest.fail(f"record history must not override the source for {question}")

    row = {"engine": "ЗМЗ-5234.10", "session_id": "S-0134", "messages": [
        {"role": "assistant", "kind": "history", "record_session_id": "S-0134"},
        {"role": "assistant", **previous},
    ]}
    with httpx.Client(transport=httpx.MockTransport(unexpected)) as upstream:
        assert record_followup_action(Agent(Settings(dialog_context_model="fixture"), upstream, Manuals()),
                                      row, question) is None


@pytest.mark.parametrize("manual_part, accepted", [
    ("какой привод у насоса по РК", True),
    ("какой привод у насоса", False),
    ("какой привод у насоса по РЭ", False),
])
def test_mixed_record_question_keeps_exact_manual_scope(manual_part, accepted):
    import json

    from app.agent.graph import Agent
    from app.api.sessions import record_followup_action
    from app.config import Settings

    def complete(request):
        data = json.loads(request.content)
        if data["format"]["title"] == "RecordFollowup":
            content = {"action": "mixed"}
        else:
            content = {"question": manual_part}
        return httpx.Response(200, json={"message": {"content": json.dumps(content)}})

    row = {"engine": "ЗМЗ-5234.10", "session_id": "S-0134", "messages": []}
    question = "Какая уверенность записи и какой привод у насоса по РК?"
    with httpx.Client(transport=httpx.MockTransport(complete)) as upstream:
        agent = Agent(Settings(dialog_context_model="fixture"), upstream, Manuals())
        assert record_followup_action(agent, row, question) == (("mixed", manual_part) if accepted else None)
        result = agent.choose({"intent": "question", "manual_lookup_only": True,
                               "question": "Подготовь заявку", "engine": "ЗМЗ-5234.10"})
        assert result["tool"] == "search_manuals"


def test_split_mixed_question_keeps_the_selected_record():
    from app.agent.graph import Agent
    from app.api.sessions import record_followup_action
    from app.config import Settings

    def unexpected(request):
        pytest.fail(f"an already selected record should not need a model call: {request.url.path}")

    row = {"engine": "ЗМЗ-5234.10", "session_id": "S-0134", "messages": [
        {"role": "assistant", "kind": "history", "record_session_id": "S-0134"},
    ]}
    with httpx.Client(transport=httpx.MockTransport(unexpected)) as upstream:
        agent = Agent(Settings(dialog_context_model="fixture"), upstream, Manuals())
        assert record_followup_action(agent, row, "Какая у неё уверенность и какой привод у насоса по РК?") == (
            "mixed", "какой привод у насоса по РК",
        )


def test_refusal_does_not_attach_an_unrelated_page_from_the_same_engine():
    from app.agent.evidence import NO_EVIDENCE
    from app.agent.graph import Agent
    from app.config import Settings

    class UnrelatedManuals(Manuals):
        def search(self, *args, **kwargs):
            page, = super().search(*args, **kwargs)
            return [page | {"verified": False, "fault_code": None, "answer_text": ""}]

    with httpx.Client() as client:
        result = Agent(Settings(), client, UnrelatedManuals()).turn(
            "question", fleet_id="demo", vehicle_id="B418HK98", session_id="S-0009",
            engine="ЯМЗ-536", question="Как отремонтировать подшипник генератора?",
        )
    assert result["reply"]["text"] == NO_EVIDENCE
    assert result["reply"]["evidence"] == []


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


def test_compound_valve_timing_displays_the_three_verified_contexts_without_adding_repair_operations():
    from app.agent.graph import Agent
    from app.config import Settings
    from app.knowledge.catalog import VISUALLY_VERIFIED, YAMZ_236_VALVE_PAGES

    class ValveManuals:
        def search(self, fleet_id, engine, question, **kwargs):
            return [{"source_id": str(page), "manual_id": manual, "pdf_page": page,
                     "engine_scope": [engine], "verified": True, "fault_code": proof.fault_code,
                     "answer_text": proof.answer}
                    for manual, page in reversed(YAMZ_236_VALVE_PAGES)
                    for proof in [VISUALLY_VERIFIED[manual, page]]]

    with httpx.Client() as client:
        agent = Agent(Settings(llm_model=None), client, ValveManuals())
        context = dict(fleet_id="demo", vehicle_id="B418HK98", session_id="S-0009", engine="ЯМЗ-236М2")
        reply = agent.turn("question", **context,
                           question="Какой тепловой зазор клапанов и когда его проверять?")["reply"]
        automatic = agent.turn("automatic", **context, diagnosis={"anomaly_type": "F01"})["reply"]
    assert [(hit["manual_id"], hit["pdf_page"]) for hit in reply["evidence"]] == list(YAMZ_236_VALVE_PAGES)
    assert "недостаточно" not in reply["text"].lower()
    assert reply["text"].count("противоречат") == 1
    assert "менее чем через 15 минут" in reply["text"]
    assert reply["text"].count("не ранее чем через 15 минут") == 2
    assert "не подтверждает остывание" in reply["text"] and "производителя" in reply["text"]
    assert [(hit["pdf_page"], hit["fault_code"]) for hit in automatic["evidence"]] == [(31, "F01")]
    assert "на холодном двигателе" in automatic["text"] and "15 минут" not in automatic["text"]


def test_compound_sensor_excerpt_requires_both_placement_and_measurement():
    from app.agent.evidence import ranked_excerpts

    question = "Где на коллекторе установлен датчик и какие параметры он передает контроллеру?"
    location = "Датчик размещен на впускном коллекторе."
    purpose = "Датчик предназначен для измерения контроллером давления и температуры воздуха:"
    hit = {"source_id": "sensor", "manual_id": "yamz-536-re", "pdf_page": 30,
           "engine_scope": ["ЯМЗ-536"], "text": f"{location}\n{purpose}"}
    ranked, _ = ranked_excerpts("ЯМЗ-536", question, [hit])
    assert ranked[0][2]["evidence"][0]["quote"] == f"{location}\n{purpose}"
    assert not ranked_excerpts("ЯМЗ-536", question, [hit | {"text": location}])[0]


def test_position_excerpt_preserves_the_requested_equipment_variant():
    from app.agent.evidence import ReferenceChoice, cited_excerpt

    engine = "ЯМЗ-536"
    question = "Механизм без дистанционной втулки. В какое отверстие установить фиксатор?"
    passages = [dict(source_id="assembly", manual_id="yamz-536-rk", pdf_page=40, engine_scope=[engine],
                     text="При наличии дистанционной втулки фиксатор устанавливают в нижнее отверстие.\n"
                          "При отсутствии дистанционной втулки фиксатор устанавливают в верхнее отверстие.")]
    assert cited_excerpt(engine, question, passages, ReferenceChoice(passage=1, start_line=1, end_line=1)) is None
    assert "верхнее отверстие" in cited_excerpt(
        engine, question, passages, ReferenceChoice(passage=1, start_line=2, end_line=2),
    )["text"]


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
    ("ЯМЗ-236М2", "Какой тепловой зазор клапанов на 536-м?", "ЯМЗ-536"),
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


@pytest.mark.parametrize("question", [
    "Не проводи диагностику, какой зазор клапанов?",
    "Почему нельзя повторить диагностику?",
    "Проведи диагностику? Нет, только какой зазор клапанов?",
])
def test_discussing_diagnosis_does_not_call_mock_ml(question):
    from app.agent.graph import Agent
    from app.config import Settings

    def unexpected(_request):
        pytest.fail("this question does not authorize a diagnostic run")

    with httpx.Client(transport=httpx.MockTransport(unexpected)) as client:
        result = Agent(Settings(llm_model=None), client, Manuals()).turn(
            "question", fleet_id="demo", vehicle_id="B418HK98", session_id="S-0009",
            engine="ЯМЗ-236М2", question=question,
        )
    assert result["tool"] == "search_manuals"


def test_history_is_only_selected_for_comparisons_of_vehicle_diagnoses():
    from app.api.sessions import history_reply

    result = history_reply(
        None, {"diagnosis": {"status": "anomaly"}, "engine": "ЯМЗ-236М2"},
        "Сравни зазоры клапанов ЯМЗ-236М2 и ЯМЗ-536",
    )
    assert result is None


@pytest.mark.parametrize(("start_line", "end_line", "expected"), [(2, 2, True), (3, 3, False), (2, 9, False)])
def test_extractive_answer_uses_real_lines_and_the_requested_measurement(start_line, end_line, expected):
    from types import SimpleNamespace

    from app.agent.graph import Agent
    from app.config import Settings

    class TextManual:
        def search(self, *args):
            return [{
                "source_id": "cooling", "manual_id": "manual-31", "manual": "РЭ ЯМЗ-236М2",
                "pdf_page": 4, "engine_scope": ["ЯМЗ-236М2"], "quality": "text_layer",
                "text": "Система смазки\nМасляный насос шестерёнчатый, двухсекционный.\n"
                        "Номинальное давление масла при 2300 об/мин — 400 кПа.",
            }]

    class Picker:
        def invoke(self, _messages, **_kwargs):
            return SimpleNamespace(passage=1, start_line=start_line, end_line=end_line)

    with httpx.Client() as client:
        agent = Agent(Settings(llm_model=None), client, TextManual())
        agent.citation_picker = Picker()
        result = agent.turn(
            "question", fleet_id="demo", vehicle_id="B418HK98", session_id="S-0009",
            engine="ЯМЗ-236М2", question="Как устроен масляный насос?",
        )["reply"]
    assert ("Масляный насос шестерёнчатый" in result["text"]) is expected
    assert "400" not in result["text"]
    if expected:
        assert result["evidence"][0]["quoted_lines"] == [2, 2]


def test_unreviewed_pressure_at_wrong_conditions_is_never_an_answer():
    from app.agent.evidence import ReferenceChoice, cited_excerpt

    evidence = [{"source_id": "oil", "text": "Номинальное давление масла при 2300 об/мин — 400 кПа."}]
    assert cited_excerpt(
        "ЯМЗ-236М2", "Какое минимальное давление масла на холостом ходу?", evidence,
        ReferenceChoice(passage=1, start_line=1, end_line=1),
    ) is None


@pytest.mark.parametrize(("first", "repair"), [("missing", False), ("plausible", False), ("plausible", True)])
def test_critical_norm_retries_once_under_the_same_manual_scope(first, repair, monkeypatch):
    from app.agent.graph import Agent
    from app.config import Settings

    engine = "ЯМЗ-236М2"
    question = "Какой предел давления масла на холостом ходу?"
    common = {"engine_scope": [engine], "manual_id": "yamz-236-re", "quality": "text_layer",
              "section": "Проверка давления масла"}
    wrong = common | {"source_id": "other-mode", "pdf_page": 19,
                      "text": "На номинальном режиме давление масла не ниже 400 кПа."}
    correct = common | {"source_id": "actual-mode", "pdf_page": 20,
                        "text": "На холостом ходу давление масла не ниже 100 кПа."}
    calls = []

    class ScopedSearch:
        def search(self, fleet, model, text, *, limit=5, manual_ids):
            calls.append((fleet, model, text, limit, manual_ids))
            if limit == 5:
                return [wrong] if first == "plausible" else []
            return [wrong, correct] if repair else [wrong]

    def select(_state, _question, candidates, **_kwargs):
        if candidates:
            hit = candidates[0]
            return {"kind": "evidence", "text": hit["text"], "evidence": [hit | {"quote": hit["text"]}]}
        return None

    agent = Agent(Settings(llm_model=None, reader_model=None), None, ScopedSearch())
    monkeypatch.setattr(agent, "pick_excerpt", select)
    scope = ["yamz-236-re"]
    result = agent.search({"intent": "question", "fleet_id": "demo", "engine": engine,
                           "question": question, "context_manual_ids": scope})["reply"]
    assert calls == [("demo", engine, question, 5, scope), ("demo", engine, question, 12, scope)]
    assert "400 кПа" not in result["text"]
    if repair:
        assert "100 кПа" in result["text"] and result["evidence"][0]["pdf_page"] == 20
    else:
        assert result["evidence"] == [] and "236-3902150-Б РЭ" in result["text"]


def test_request_to_drive_to_another_bay_requires_the_actual_oil_check():
    from app.agent.limitations import limitation_for

    result = limitation_for("После стоянки виден подтёк масла. Можно машине самостоятельно поехать в соседний бокс?")
    assert result and all(term in result for term in ("недостаточно", "уровень масла", "ответственному механику"))


def test_location_reply_selects_scoped_lines_from_a_lower_ranked_page_without_llm():
    from app.agent.graph import Agent
    from app.config import Settings

    def page(name, number, text, engine="ЗМЗ-40904.10"):
        return dict(source_id=name, manual_id="zmz-4090-re-rk", manual="РЭ ЗМЗ",
                    pdf_page=number, engine_scope=[engine], quality="text_layer", text=text)

    class Manuscript:
        def search(self, *_):
            return [
                page("distractor", 24, "Датчик расхода воздуха и фильтр приведены в перечне деталей."),
                page("wrong-engine", 81, "ДМРВ находится перед воздушным фильтром.", "ЗМЗ-40905.10"),
                page("answer", 82, "Система управления\n1. ДМРВ измеряет массовый расход воздуха.\n"
                     "ДМРВ располагается на входе впускного тракта после воздушного фильтра.\n"
                     "2. Датчик кислорода расположен в выпускном тракте."),
            ]

    with httpx.Client() as client:
        result = Agent(Settings(llm_model=None), client, Manuscript()).turn(
            "question", fleet_id="demo", vehicle_id="A", session_id="S",
            engine="ЗМЗ-40904.10", question="Где искать ДМРВ относительно корпуса воздушного фильтра?",
        )["reply"]
    proof = result["evidence"][0]
    assert proof["source_id"] == "answer"
    assert proof["quoted_lines"] == [3, 3]
    assert "после воздушного фильтра" in result["text"]
    assert "выпускном тракте" not in result["text"]


def test_reviewed_fact_is_bound_to_its_subject_and_engine():
    from app.agent.evidence import make_reply

    fact = {
        "source_id": "rated-temp", "engine_scope": ["ЯМЗ-236М2"], "verified": True,
        "answer_text": "Для работающего двигателя температура охлаждающей жидкости 75–100 °С.",
        "topics": ["температур", "охлаждающ"],
    }
    reply = make_reply("ЯМЗ-236М2", [fact], "Какова температура охлаждающей жидкости?")
    assert reply["evidence"] == [fact] and "75–100 °С" in reply["text"]
    assert not make_reply("ЯМЗ-536", [fact], "Какова температура охлаждающей жидкости?")["evidence"]
    assert not make_reply("ЯМЗ-236М2", [fact], "Какова температура масла?")["evidence"]


@pytest.mark.parametrize(("question", "answered"), [
    ("Какое давление масла у прогретого двигателя на номинальных оборотах?", True),
    ("Какое давление масла у прогретого двигателя на холостом ходу?", False),
    ("Какое давление масла у холодного двигателя на номинальных оборотах?", False),
    ("Какое давление масла у прогретого двигателя?", False),
    ("Какое давление масла у прогретого двигателя на номинальных и холостых оборотах?", False),
])
def test_structured_norm_requires_its_verified_conditions(question, answered):
    from app.agent.evidence import make_reply

    fact = {
        "source_id": "rated-pressure", "engine_scope": ["ЯМЗ-236М2"], "verified": True,
        "topics": ["давлен", "масл"],
        "norm": {"parameter": "Давление масла", "minimum": "410", "maximum": "620", "unit": "кПа",
                 "condition": "прогретый двигатель, номинальные обороты",
                 "requires": ["прогрет", "номинальн"], "excludes": ["холост", "холодн"]},
    }
    reply = make_reply("ЯМЗ-236М2", [fact], question)
    assert ("410–620 кПа" in reply["text"]) is answered
    if answered:
        assert fact["norm"]["condition"] in reply["text"]
        assert reply["evidence"][0]["source_id"] == "rated-pressure"


def test_yamz_236_manual_discrepancy_has_engine_and_question_scope():
    from app.agent.yamz_236 import comparison_topic

    oil = "Почему давление масла в РЭ 400–700, а в РК 400–730 кПа?"
    assert comparison_topic("ЯМЗ-236М2", oil) == "oil_pressure"
    assert comparison_topic("ЯМЗ-536", oil) is None
    assert comparison_topic("ЯМЗ-236М2", "Почему упало давление масла?") is None
    assert comparison_topic("ЯМЗ-236М2", "Чем различается затяжка крышек коренных подшипников?") == "main_bearing_torque"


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


def test_conversation_persists_without_replacing_the_previous_manual_topic(pg):
    import json
    from pathlib import Path

    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.fleet.seed import read_fleet, seed_fleet
    from app.main import create_app

    technical_question = "Как проверить зазор клапанов?"
    thanks = "Спасибо, теперь понятно."
    source_question = "Покажи страницу из предыдущего ответа."

    def respond(request):
        model_request = json.loads(request.content)
        payload = model_request["messages"][-1]["content"]
        if "action" in model_request["format"]["properties"]:
            answer = {"action": "thanks" if payload == thanks else "request"}
        else:
            context = json.loads(payload)
            assert context["question"] == source_question
            assert context["previous_topics_newest_first"][0]["question"] == technical_question
            answer = {"mode": "source", "anchor": 1}
        return httpx.Response(200, json={"message": {"content": json.dumps(answer)}})

    with pg.connection() as connection:
        seed_fleet(connection, "demo", read_fleet(Path("vendor/neurodvs/data/vehicles.json")))
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        app = create_app(Settings(dialog_context_model="fixture"), pool=pg, knowledge=Manuals(), http=http)
        with TestClient(app) as client:
            selection = {"vehicle_id": "B418HK98", "session_id": "S-0009"}
            state = client.post("/api/dialogs", json=selection).raise_for_status().json()
            url = f"/api/dialogs/{state['dialog_id']}"
            for question in (technical_question, thanks, source_question):
                state = client.post(url + "/messages", json={
                    "version": state["version"], "question": question,
                }).raise_for_status().json()
            restored = client.get(url).raise_for_status().json()
    assert restored["messages"] == state["messages"]
    assistant = [msg for msg in restored["messages"] if msg["role"] == "assistant"]
    assert assistant[1]["kind"] == "conversation"
    assert assistant[1]["evidence"] == []
    assert assistant[2]["evidence"][0]["source_id"] == assistant[0]["evidence"][0]["source_id"]


def test_reopen_resumes_interrupted_automatic_search_without_another_ml_call(pg, monkeypatch):
    from pathlib import Path

    from fastapi.testclient import TestClient

    from app.api import sessions as routes
    from app.config import Settings
    from app.fleet.seed import read_fleet, seed_fleet
    from app.main import create_app

    fleet = read_fleet(Path("vendor/neurodvs/data/vehicles.json"))
    with pg.connection() as connection:
        seed_fleet(connection, "demo", fleet)
    saved_session = next(s for v in fleet for s in v.sessions if s.session_id == "S-0009")
    calls = []

    def ml(request):
        calls.append(request.url.path)
        return httpx.Response(200, json=saved_session.model_dump(mode="json", exclude={"checked_at"}))

    original_task = routes.automatic_evidence
    monkeypatch.setattr(routes, "automatic_evidence", lambda *_: None)
    with httpx.Client(transport=httpx.MockTransport(ml)) as http:
        with TestClient(create_app(Settings(llm_model=None), pool=pg, knowledge=Manuals(), http=http)) as client:
            dialog = client.post("/api/dialogs", json={"vehicle_id": "B418HK98", "session_id": "S-0009"}).json()
            url = f"/api/dialogs/{dialog['dialog_id']}"
            initial = client.post(url + "/diagnose", json={"version": dialog["version"]}).json()
        assert initial["pending"] and initial["diagnosis"]["status"] == "anomaly"
        monkeypatch.setattr(routes, "automatic_evidence", original_task)
        with pg.connection() as connection:
            connection.execute("UPDATE dialogs SET updated_at = now() - interval '1 minute' WHERE dialog_id = %s",
                               (dialog["dialog_id"],))
        with TestClient(create_app(Settings(llm_model=None), pool=pg, knowledge=Manuals(), http=http)) as client:
            client.get(url).raise_for_status()
            restored = client.get(url).json()
    assert not restored["pending"]
    assert restored["messages"][-1]["evidence"][0]["pdf_page"] == 31
    assert calls == ["/diagnose"]


def test_instrument_reading_in_selected_acoustic_record_does_not_open_a_manual(monkeypatch):
    import json

    from app.agent.graph import Agent
    from app.api.sessions import record_followup_action, selected_record_reply
    from app.config import Settings

    from pathlib import Path
    from app.fleet.seed import read_fleet

    record = next(session for vehicle in read_fleet(Path("vendor/neurodvs/data/vehicles.json"))
                  for session in vehicle.sessions if session.session_id == "S-0083")
    monkeypatch.setattr("app.api.sessions.selected_record_fixture",
                        lambda conn, row: record.model_dump(mode="json"))
    question = "Какое напряжение на клеммах фактически намерили в открытой проверке?"
    row = {"engine": "ЯМЗ-536", "messages": [{"role": "assistant", "kind": "evidence", "evidence": [{}]}],
           "session_id": "S-0083", "fuel": "дизель", "diagnosis": None}

    def classify(request):
        data = json.loads(request.content)
        assert data["format"]["title"] == "RecordFollowup"
        return httpx.Response(200, json={"message": {"content": '{"action":"physical_reading"}'}})

    with httpx.Client(transport=httpx.MockTransport(classify)) as upstream:
        agent = Agent(Settings(dialog_context_model="fixture"), upstream, None)
        action, manual = record_followup_action(agent, row, question)
        assert manual is None
        reply = selected_record_reply(None, row, question, contextual_action=action)
        assert reply["record_session_id"] == row["session_id"]
        assert "протокола замера" in reply["text"]
        assert "Уверенность модели — 0,88" in reply["text"]
        assert not reply.get("evidence")
