import json

import httpx
import pytest

from app.agent.dialog_context import ComparisonBinding, Topic, checked_followup, literals, topics_from_history
from app.agent.evidence import VALVE_CLEARANCE
from app.agent import graph as agent_graph
from app.agent.graph import Agent
from app.config import Settings


SOURCE = {
    "source_id": "page-173", "manual_id": "yamz-536-re", "pdf_page": 173,
    "engine_scope": ["ЯМЗ-536"], "section": "Регулировка тепловых зазоров клапанов",
}
HISTORY = [
    {"role": "user", "text": "Как регулируют зазоры клапанов?"},
    {"role": "assistant", "kind": "evidence", "evidence": [SOURCE]},
    {"role": "user", "text": "Спасибо."},
    {"role": "assistant", "text": "Обращайтесь."},
    {"role": "user", "kind": "photo", "text": "Снимок"},
]


def same_measurement(*_):
    return ComparisonBinding(relation="applies", reading=1)


def test_numeric_follow_up_compares_the_reported_value_against_the_cited_range():
    source = SOURCE | {"quote": "Зазор между электродами свечи 0,70–0,85 мм."}
    topic = Topic("Какой зазор свечи указан?", [source], None)
    answer, evidence = checked_followup("В записи 1,00 мм. Это внутри диапазона?", topic, same_measurement)
    assert "1,00 мм выше указанного верхнего предела" in answer
    assert evidence == [source]
    assert checked_followup("В записи 1,00 см. Это внутри диапазона?", topic, same_measurement) is None


@pytest.mark.parametrize("reading", ["-0,75", "−0,75", "− 0,75", "минус 0,75"])
def test_negative_measurement_is_not_compared_as_positive(reading):
    source = SOURCE | {"quote": "Зазор между электродами свечи 0,70–0,85 мм."}
    topic = Topic("Какой зазор свечи указан?", [source], None)
    answer, evidence = checked_followup(f"Повторный замер {reading} мм. Это внутри диапазона?", topic, same_measurement)
    assert "-0,75 мм ниже указанного минимума" in answer
    assert evidence == [source]


def test_measured_interval_is_not_compared_as_one_signed_value():
    source = SOURCE | {"quote": "Зазор между электродами свечи 0,70–0,85 мм."}
    topic = Topic("Какой зазор свечи указан?", [source], None)
    assert checked_followup("Получилось 0,60 - 0,80 мм. Это внутри диапазона?", topic, same_measurement) is None


def test_comparison_requires_binding_even_when_units_match():
    source = SOURCE | {"quote": "Ресурс после капитального ремонта не менее 80% от ресурса нового двигателя."}
    topic = Topic("Какой ресурс нужен после ремонта?", [source], None)
    question = "КПД 79 процентов соответствует минимуму?"
    assert checked_followup(question, topic) is None
    def classify(current, previous, norm):
        assert current == "КПД [замер 1] процентов соответствует минимуму?"
        assert previous == topic.question
        assert norm == "Ресурс после капитального ремонта не менее [предел]% от ресурса нового двигателя."
        return ComparisonBinding(relation="different_parameter", reading=0)
    answer, evidence = checked_followup(question, topic, classify)
    assert "другому параметру" in answer
    assert "Ресурс после капитального ремонта не менее 80%" in answer
    assert evidence == [source]


def test_comparison_selects_corrected_reading_and_keeps_other_conditions_visible():
    source = SOURCE | {"quote": "Для проверки уровня масла ждать не ранее чем через 15 минут после остановки. "
                                "Перед пуском рекомендуется выдержка 8 часов."}
    topic = Topic("Когда проверять масло?", [source], None)
    question = "Поправка: до остановки прошло 14 минут, после неё 16 минут. Этого достаточно?"
    def classify(current, _, norm):
        assert current == "Поправка: до остановки прошло [замер 1] минут, после неё [замер 2] минут. Этого достаточно?"
        assert "8 часов" in norm and "15 минут" not in norm
        return ComparisonBinding(relation="applies", reading=2)
    answer, _ = checked_followup(question, topic, classify)
    assert "16 мин соответствует указанному минимуму" in answer


def test_followup_can_refer_to_an_earlier_measurement_without_repeating_the_number():
    source = SOURCE | {"quote": "Зазор между электродами свечи 0,70–0,85 мм."}
    original = "Какой допустимый зазор свечи?"
    topic, = topics_from_history([
        {"role": "user", "text": original},
        {"role": "assistant", "evidence": [source]},
        {"role": "user", "text": "Щуп показал 0,78 мм. Это входит в диапазон?"},
        {"role": "assistant", "context_question": original, "evidence": [source]},
    ], "ЯМЗ-536")
    question = "Уточню, это толщина изолятора. Она входит в эти пределы?"

    def classify(current, previous, _, *, prior_readings):
        assert current == question
        assert previous == original
        assert "Щуп показал [замер 1] мм" in prior_readings
        return ComparisonBinding(relation="different_parameter", reading=0)

    answer, evidence = checked_followup(question, topic, classify)
    assert "другому параметру" in answer
    assert evidence == [source]
    assert checked_followup(
        "Открой исходную строку.", topic,
        lambda *_, **__: ComparisonBinding(relation="applies", reading=1),
    ) is None


def test_source_request_does_not_reopen_a_page_for_the_previous_subject():
    state = {
        "intent": "question", "engine": "ЯМЗ-536", "question": "Где открыть указание про этот конденсат?",
        "dialog_messages": HISTORY[:2] + [
            {"role": "user", "text": "Теперь вопрос про конденсат из дренажа насоса."},
            {"role": "assistant", "text": "Нет подтверждённой страницы.", "evidence": []},
        ],
    }
    reply = Agent(Settings(), None, None).choose(state)["reply"]
    assert reply["evidence"] == []


def context_agent(decision):
    def complete(request):
        assert request.url.path == "/api/chat"
        data = json.loads(request.content)
        assert data["options"]["num_ctx"] == 8192
        if "action" in data["format"]["properties"]:
            return httpx.Response(200, json={"message": {"content": '{"action":"request"}'}})
        payload = json.loads(data["messages"][1]["content"])
        assert payload["previous_topics_newest_first"][0]["question"] == HISTORY[0]["text"]
        return httpx.Response(200, json={"message": {"content": json.dumps(decision)}})

    return Agent(Settings(dialog_context_model="fixture"), httpx.Client(transport=httpx.MockTransport(complete)), None)


@pytest.mark.parametrize(("question", "action", "reply"), [
    ("Привет!", "greeting", "Здравствуйте!"),
    ("Спасибо за помощь.", "thanks", "Пожалуйста."),
    ("Что умеет этот чат?", "capability", "Помогу найти норму"),
    ("Пока, до завтра.", "farewell", "До связи."),
])
def test_standalone_conversation_is_answered_without_manual_lookup(question, action, reply):
    def complete(request):
        data = json.loads(request.content)
        assert data["format"]["required"] == ["action"]
        assert data["messages"][1]["content"] == question
        return httpx.Response(200, json={"message": {"content": json.dumps({"action": action})}})

    with httpx.Client(transport=httpx.MockTransport(complete)) as client:
        agent = Agent(Settings(dialog_context_model="fixture"), client, None)
        result = agent.turn("question", engine="ЯМЗ-536", question=question)
    assert result["reply"]["kind"] == "conversation"
    assert result["reply"]["text"].startswith(reply)
    assert result["reply"]["evidence"] == []


@pytest.mark.parametrize("content", ['{"action":"request"}', '{"action":"search"}'])
def test_conversation_gate_keeps_a_technical_request_verbatim(content):
    question = "Спасибо. Какой допустим тепловой зазор в мм?"

    def complete(request):
        data = json.loads(request.content)
        assert data["messages"][1]["content"] == question
        return httpx.Response(200, json={"message": {"content": content}})

    with httpx.Client(transport=httpx.MockTransport(complete)) as client:
        agent = Agent(Settings(dialog_context_model="fixture"), client, None)
        route = agent.choose({"intent": "question", "engine": "ЯМЗ-536", "question": question})
    assert route["tool"] == "search_manuals"
    assert route["search_question"] == question


def test_context_source_uses_scoped_history_across_chat_and_photo():
    agent = context_agent({"mode": "source", "anchor": 1})
    result = agent.turn("question", engine="ЯМЗ-536", question="Где это указано?", dialog_messages=HISTORY)
    assert result["reply"]["evidence"] == [SOURCE]
    assert result["reply"]["context_question"] == HISTORY[0]["text"]
    assert topics_from_history(HISTORY, "ЯМЗ-236М2") == []


def test_history_keeps_the_three_most_recent_distinct_manual_topics():
    turns = [
        (173, "Как проверяют зазоры?"),
        (160, "Как снять ремень?"),
        (162, "Где у помпы дренаж?"),
        (141, "Как устроена система охлаждения?"),
        (162, "А что означает влага у дренажа?"),
    ]
    messages = []
    for page, question in turns:
        source = SOURCE | {"source_id": f"page-{page}", "pdf_page": page}
        messages.extend([
            {"role": "user", "text": question},
            {"role": "assistant", "kind": "evidence", "evidence": [source]},
        ])

    topics = topics_from_history(messages, "ЯМЗ-536")
    assert [topic.evidence[0]["pdf_page"] for topic in topics] == [162, 141, 160]
    assert topics[0].question == turns[-1][1]


@pytest.mark.parametrize("source_id", ["thermostat", "shared-table"])
def test_source_request_recovers_an_earlier_excerpt_on_the_same_page(source_id):
    plug_question = "Какой зазор между электродами свечи зажигания?"
    engine = "ЗМЗ-40904.10"
    plug = {"source_id": "shared-table", "manual_id": "zmz-4090-re-rk", "pdf_page": 25,
            "engine_scope": [engine], "quote": "Зазор между электродами свечи 0,70–0,85 мм."}
    thermostat = plug | {"source_id": source_id, "quote": "Температура открытия основного клапана 82 ± 2 °С."}
    messages = [
        {"role": "user", "text": plug_question},
        {"role": "assistant", "kind": "evidence", "evidence": [plug]},
        {"role": "user", "text": "При какой температуре открывается основной клапан термостата?"},
        {"role": "assistant", "kind": "evidence", "evidence": [thermostat]},
    ]

    with httpx.Client() as client:
        agent = Agent(Settings(reader_model="", dialog_context_model="", llm_model=""), client, None)
        result = agent.turn("question", engine=engine, question="Покажи цитату про зазор между электродами свечи.",
                            dialog_messages=messages)

    assert result["reply"]["evidence"] == [plug]
    assert result["reply"]["context_question"] == plug_question


def test_timing_followup_preserves_the_earlier_valve_range_on_the_same_page():
    question = "Какие тепловые зазоры клапанов?"
    timing = "Регулировать на холодном двигателе."
    ranges = "Для впускных клапанов 0,30–0,40 мм, для выпускных клапанов 0,40–0,50 мм."
    evidence = SOURCE | {"quote": timing + " " + ranges}
    messages = [
        {"role": "user", "text": question},
        {"role": "assistant", "kind": "evidence", "evidence": [evidence]},
        {"role": "user", "text": "А при этом двигатель холодный?"},
        {"role": "assistant", "kind": "evidence", "context_question": question,
         "evidence": [evidence | {"quote": timing}]},
    ]
    topic, = topics_from_history(messages, "ЯМЗ-536")
    assert ranges in topic.evidence[0]["quote"]


def test_cooling_comparison_accepts_the_pdf_degree_glyph_and_answers_directly():
    question = "Какая рабочая температура охлаждающей жидкости?"
    evidence = SOURCE | {"quote": "Температура охлаждающей жидкости должна быть в пределах 75-100ºС."}
    messages = [{"role": "user", "text": question},
                {"role": "assistant", "kind": "evidence", "evidence": [evidence]}]
    topic, = topics_from_history(messages, "ЯМЗ-536")
    text, sources = checked_followup("А 80 градусов внутри этого диапазона?", topic, same_measurement)
    assert "80 °С" in text and "входит в указанный диапазон" in text and sources == [evidence]


def test_known_valve_temperature_follow_up_does_not_need_model_rewrite(monkeypatch):
    def unexpected(*args):
        pytest.fail("A known subject can use its existing lookup")

    monkeypatch.setattr(agent_graph, "decide", unexpected)
    agent = Agent(Settings(dialog_context_model="fixture"), None, None)
    result = agent.choose({
        "intent": "question", "engine": "ЯМЗ-536", "question": "А на прогретом?",
        "previous_subject": VALVE_CLEARANCE, "dialog_messages": HISTORY,
    })
    assert result["tool"] == "search_manuals"
    assert result["search_question"].startswith("Проверка и регулировка теплового зазора клапанов")


@pytest.mark.parametrize(
    ("query", "accepted"),
    [
        ("Допускается ли при 0,34 мм оставить тепловой зазор клапанов?", True),
        ("Допускается ли при 0,35 мм оставить тепловой зазор клапанов?", False),
        ("Допускается ли при 0,34 мм оставить тепловой зазор клапанов ЯМЗ-236М2?", False),
    ],
)
def test_follow_up_keeps_user_numeric_values_and_engine(query, accepted):
    agent = context_agent({"mode": "follow_up", "anchor": 1, "query": query})
    question = "А 0,34 мм допускается?"
    result = agent.route_with_context({
        "engine": "ЯМЗ-536", "question": question, "dialog_messages": HISTORY,
    })
    assert result["search_question"] == (query if accepted else question)
    assert result["context_evidence"] == [SOURCE]


def test_prior_page_compensates_for_a_follow_up_without_new_search_terms():
    question = "А после остановки когда можно регулировать?"
    agent = context_agent({"mode": "follow_up", "anchor": 1, "query": question})
    result = agent.route_with_context({
        "engine": "ЯМЗ-536", "question": question, "dialog_messages": HISTORY,
    })
    assert result["context_evidence"] == [SOURCE]


def test_unknown_anchor_cannot_reuse_a_source():
    agent = context_agent({"mode": "source", "anchor": 2})
    assert agent.route_with_context({
        "engine": "ЯМЗ-536", "question": "Открой страницу", "dialog_messages": HISTORY,
    }) is None


def test_source_request_keeps_only_the_requested_manual_type():
    agent = context_agent({"mode": "source", "anchor": 1})
    state = {"engine": "ЯМЗ-536", "question": "Открой страницу из РК", "dialog_messages": HISTORY}
    assert agent.route_with_context(state) is None

    repair_source = SOURCE | {"source_id": "repair-page", "manual_id": "yamz-536-rk", "pdf_page": 327}
    history = [HISTORY[0], HISTORY[1] | {"evidence": [SOURCE, repair_source]}]
    route = agent.route_with_context(state | {"dialog_messages": history})
    assert route["reply"]["evidence"] == [repair_source]


def test_follow_up_rewrite_preserves_the_requested_manual_type():
    question = "А 0,34 мм по РК допускается?"
    agent = context_agent({
        "mode": "follow_up", "anchor": 1, "query": "А для зазора клапанов 0,34 мм допускается?",
    })
    result = agent.route_with_context({
        "engine": "ЯМЗ-536", "question": question, "dialog_messages": HISTORY,
    })
    assert result["search_question"] == question
    assert result["context_evidence"] == []


def test_dialog_recovers_the_explicit_manual_from_older_messages():
    history = [HISTORY[0] | {"text": "Как регулируют зазоры клапанов по РК?"}, HISTORY[1]]
    topic = topics_from_history(history, "ЯМЗ-536")[0]
    assert "yamz-536-rk" in topic.manual_ids
    assert "yamz-536-re" not in topic.manual_ids


@pytest.mark.parametrize("override", [False, True])
def test_linked_question_uses_saved_manual_scope_until_the_user_overrides_it(override):
    repair = SOURCE | {"source_id": "repair-page", "manual_id": "yamz-536-rk", "pdf_page": 327}
    history = [HISTORY[0], HISTORY[1] | {"evidence": [SOURCE, repair], "context_manual_ids": ["yamz-536-rk"]}]
    question = "Покажи страницу именно из РЭ" if override else "Открой прежнюю страницу"
    agent = context_agent({"mode": "source", "anchor": 1})
    response = agent.turn("question", engine="ЯМЗ-536", question=question, dialog_messages=history)["reply"]
    assert response["evidence"] == ([SOURCE] if override else [repair])
    assert ("yamz-536-re" if override else "yamz-536-rk") in response["context_manual_ids"]


def test_rewrite_cannot_drop_spelled_quantity_or_swap_unit():
    assert literals("А пятидесяти часов хватит?") == literals(
        "Хватит ли пятидесяти часов для обкатки двигателя?"
    )
    assert literals("А пятидесяти часов хватит?") != literals("Сколько часов длится обкатка?")
    assert literals("Норма 0,34 мм?") != literals("Норма 0,34 см?")


def test_follow_up_reader_sees_prior_page_first_but_rechecks_the_question(monkeypatch):
    prior = SOURCE | {"source_sha256": "revision"}
    hits = [{"source_id": f"candidate-{i}"} for i in range(5)]
    question = "Когда после остановки можно регулировать клапанные зазоры?"
    seen = {}

    class Knowledge:
        def reader_passages(self, fleet_id, engine, candidates, query, *, limit):
            seen.update(engine=engine, candidates=candidates, query=query, limit=limit)
            return candidates

    def read_quotes(http, base_url, model, engine, query, passages, **kwargs):
        assert query == question
        assert kwargs["verify"] is True
        return None, {"elapsed_ms": 1}

    monkeypatch.setattr(agent_graph, "reader_fragments", lambda engine, candidates: candidates)
    monkeypatch.setattr(agent_graph, "read_quotes", read_quotes)
    agent = Agent(Settings(reader_model="fixture"), None, Knowledge())
    state = {"engine": "ЯМЗ-536", "fleet_id": "training", "context_evidence": [prior]}
    assert agent.pick_excerpt(state, question, hits) is None
    assert seen == {"engine": "ЯМЗ-536", "candidates": [prior, *hits[:3]], "query": question, "limit": 7}


def test_reader_timeout_gives_a_retryable_error(monkeypatch):
    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout("test")

    monkeypatch.setattr(agent_graph, "reader_fragments", lambda engine, candidates: candidates)
    monkeypatch.setattr(agent_graph, "read_quotes", timeout)
    agent = Agent(Settings(reader_model="fixture"), None, object())
    result = agent.pick_excerpt({"engine": "ЯМЗ-536"}, "Что указано в таблице?", [SOURCE])
    assert result["kind"] == "error"
    assert "Повторите вопрос" in result["text"]
    assert result["evidence"] == []


def test_numbered_position_cannot_use_the_lexical_shortcut(monkeypatch):
    unrelated = {"kind": "evidence", "text": "Цитата от другого узла", "evidence": [SOURCE]}
    monkeypatch.setattr(agent_graph, "ranked_excerpts", lambda *args: (
        [((True, 3, True), None, unrelated)], True,
    ))
    monkeypatch.setattr(agent_graph, "reader_fragments", lambda engine, candidates: candidates)
    verified_questions = []

    def read_quotes(http, base_url, model, engine, question, passages, **kwargs):
        verified_questions.append(question)
        return None, {"elapsed_ms": 1}

    monkeypatch.setattr(agent_graph, "read_quotes", read_quotes)
    agent = Agent(Settings(reader_model="fixture"), None, None)
    state = {"engine": "ЯМЗ-536"}
    numbered = ["Где находится позиция 2?", "Где находится позиция два?"]
    for question in numbered:
        assert agent.pick_excerpt(state, question, [SOURCE]) is None
    assert agent.pick_excerpt(state, "Где находится водяной насос?", [SOURCE]) == unrelated
    assert verified_questions == numbered


@pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError])
def test_unverified_passage_does_not_hide_reader_failure(monkeypatch, error):
    class Knowledge:
        def search(self, *_):
            return [SOURCE | {"quality": "text_layer", "text": "Гидравлический привод.", "verified": False}]

    def fail(*args, **kwargs):
        raise error("test")

    monkeypatch.setattr(agent_graph, "read_quotes", fail)
    agent = Agent(Settings(reader_model="fixture"), None, Knowledge())
    result = agent.search({"intent": "question", "engine": "ЯМЗ-536", "fleet_id": "training",
                           "question": "Чем проверяют клапан рампы?"})["reply"]
    assert result["kind"] == "error"
    assert "Повторите вопрос" in result["text"]
    assert result["evidence"] == []


def test_resolved_reference_is_used_for_search_and_not_for_the_procedure_guard(monkeypatch):
    from app.agent import graph

    original = "То есть на этой машине соединение уже точно герметично?"
    resolved = "Проверка герметичности соединения после замены водосборника"
    searched = []
    reviewed = []

    class Knowledge:
        def search(self, fleet, engine, question):
            searched.append(question)
            return []

    def check_procedure(engine, question, sources):
        reviewed.append(question)
        return None

    monkeypatch.setattr(graph, "procedure_reply", check_procedure)
    agent = Agent(Settings(reader_model=None, dialog_context_model=None), None, Knowledge())
    result = agent.search({
        "intent": "question", "fleet_id": "demo", "engine": "ЯМЗ-536",
        "question": original, "search_question": resolved, "context_question": resolved,
    })
    assert searched == [resolved]
    assert reviewed == [original]
    assert result["reply"]["evidence"] == []


def test_second_context_pass_uses_server_history_as_a_search_reference():
    question = "А спустя час уже можно?"
    calls = []

    def respond(request):
        data = json.loads(request.content)
        properties = data["format"]["properties"]
        payload = json.loads(data["messages"][-1]["content"])
        if "mode" in properties:
            calls.append("mode")
            assert payload["question"] == question
            result = {"mode": "standalone"}
        else:
            calls.append("reference")
            assert payload["last_turn"] == question
            assert payload["previous_topics_newest_first"][0]["question"] == HISTORY[0]["text"]
            result = {"action": "use_previous", "topic_id": 1}
        return httpx.Response(200, json={"message": {"content": json.dumps(result)}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        agent = Agent(Settings(dialog_context_model="fixture"), client, None)
        route = agent.route_with_context({
            "engine": "ЯМЗ-536", "question": question, "dialog_messages": HISTORY,
        })
    assert calls == ["mode", "reference"]
    assert route["search_question"] == HISTORY[0]["text"] + "\n" + question
    assert route["context_evidence"] == [SOURCE]


@pytest.mark.parametrize(("question", "topic_id", "expected"), [
    ("Покажи страницу с этой оговоркой.", 1, [SOURCE]),
    ("Покажи страницу ремонтного руководства с этой оговоркой.", 1, None),
    ("Покажи страницу с этой оговоркой.", 2, None),
])
def test_second_context_pass_reopens_only_the_selected_applicable_source(question, topic_id, expected):
    def respond(request):
        schema = json.loads(request.content)["format"]["properties"]
        result = {"mode": "standalone"} if "mode" in schema else {
            "action": "open_previous_source", "topic_id": topic_id,
        }
        return httpx.Response(200, json={"message": {"content": json.dumps(result)}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        agent = Agent(Settings(dialog_context_model="fixture"), client, None)
        route = agent.route_with_context({
            "engine": "ЯМЗ-536", "question": question, "dialog_messages": HISTORY,
        })
    if expected is None:
        assert route is None
    else:
        assert route["tool"] == "refuse"
        assert route["reply"]["evidence"] == expected


@pytest.mark.parametrize(("scope", "recovered"), [("needs_reference", True), ("instance_fact", False), ("self_contained", False)])
def test_quoted_topic_only_recovers_an_underdetermined_manual_question(scope, recovered):
    cited = SOURCE | {"quote": "Регулировка тепловых зазоров клапанов на холодном двигателе."}
    history = [HISTORY[0], HISTORY[1] | {"evidence": [cited]}]
    source_calls = []

    def respond(request):
        data = json.loads(request.content)
        properties = data["format"]["properties"]
        if "mode" in properties:
            result = {"mode": "standalone"}
        elif "scope" in properties:
            result = {"scope": scope}
        else:
            topics = json.loads(data["messages"][-1]["content"])["previous_topics_newest_first"]
            source_calls.append("citations" in topics[0])
            if source_calls[-1]:
                assert topics[0]["citations"][0]["quote"] == cited["quote"]
                result = {"action": "use_previous", "topic_id": 1}
            else:
                result = {"action": "use_current_only", "topic_id": None}
        return httpx.Response(200, json={"message": {"content": json.dumps(result)}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        agent = Agent(Settings(dialog_context_model="fixture"), client, None)
        result = agent.route_with_context({
            "engine": "ЯМЗ-536", "question": "И какой предел допустим?", "dialog_messages": history,
        })
    assert source_calls == ([False, True] if recovered else [False])
    assert (result is not None) is recovered


def test_second_context_pass_skips_an_exhausted_budget(monkeypatch):
    from app.agent.dialog_context import Decision

    clock = iter((0, 10))
    monkeypatch.setattr(agent_graph, "perf_counter", lambda: next(clock))
    monkeypatch.setattr(agent_graph, "decide", lambda *args: Decision(mode="standalone"))
    monkeypatch.setattr(agent_graph, "previous_reference", lambda *args, **kwargs: pytest.fail("Budget exhausted"))
    agent = Agent(Settings(dialog_context_model="fixture"), None, None)
    assert agent.route_with_context({
        "engine": "ЯМЗ-536", "question": "А спустя час уже можно?", "dialog_messages": HISTORY,
    }) is None


@pytest.mark.parametrize(("scope", "expected"), [("self_contained", False), ("needs_reference", True)])
def test_measurement_after_unsourced_turn_requires_its_own_subject(scope, expected, monkeypatch):
    agent = Agent(Settings(dialog_context_model="fixture"), None, None)
    monkeypatch.setattr("app.agent.graph.reference_scope", lambda *args, **kwargs: scope)
    state = {"question": "Прибор показал 0,8 мм. Это в пределах допуска?",
             "dialog_messages": [{"role": "assistant", "kind": "evidence", "evidence": []}]}
    assert agent.measurement_needs_scope(state) is expected
    state["dialog_messages"][-1]["evidence"] = [SOURCE]
    assert not agent.measurement_needs_scope(state)


def test_unavailable_classifier_cannot_authorize_an_unscoped_comparison(monkeypatch):
    agent = Agent(Settings(dialog_context_model="fixture"), None, None)
    def unavailable(*args, **kwargs):
        raise httpx.ReadTimeout("test")
    monkeypatch.setattr("app.agent.graph.reference_scope", unavailable)
    state = {"intent": "question", "engine": "ЯМЗ-536", "question": "А если прибор показывает 110 кПа?",
             "dialog_messages": [{"role": "assistant", "kind": "evidence", "evidence": []}]}
    route = agent.choose(state)
    assert route["tool"] == "refuse" and route["reply"]["evidence"] == []
    assert "узле" in route["reply"]["text"]
