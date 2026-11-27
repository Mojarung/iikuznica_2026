import httpx


def test_camshaft_citations_keep_the_shaft_and_fastener_from_the_question():
    from dataclasses import asdict
    from app.agent.evidence import question_parts
    from app.knowledge.catalog import VISUALLY_VERIFIED, matches_reviewed_topic

    def source(page):
        passage = VISUALLY_VERIFIED["yamz-536-rk", page]
        return asdict(passage) | {"verified": True, "answer_text": passage.answer}

    question = "Каким моментом затянуть болты М10 распределительного вала и как вал должен вращаться после установки?"
    torque, rotation = question_parts(question)
    assert matches_reviewed_topic(source(336), torque)
    assert matches_reviewed_topic(source(337), rotation)
    assert not matches_reviewed_topic(source(336), torque.replace("М10", "М8"))
    assert not matches_reviewed_topic(source(337), "Как должен вращаться коленчатый вал после установки?")

from app.agent.evidence import question_parts, reviewed_clause
from app.agent.graph import Agent
from app.config import Settings


def test_compound_question_keeps_a_yes_no_clause_and_a_followup_instruction():
    assert question_parts("Когда менять элемент и входит ли осмотр в ТО-2? Уточните также, нужен ли щуп.") == [
        "Когда менять элемент", "входит ли осмотр в ТО-2", "Уточните также, нужен ли щуп.",
    ]


def test_reviewed_placement_reuses_the_instruction_for_the_requested_side():
    full = {"evidence": [{"verified": True,
                          "answer_text": "Под пружинами стоят прокладки.",
                          "text": "Под пружины со стороны крышки подложены уплотнительные прокладки."}]}
    assert reviewed_clause(full, "что подложено под них со стороны крышки") == full
    assert reviewed_clause(full, "что подложено под них со стороны вала") is None


def test_each_subquestion_retrieves_and_cites_its_own_reviewed_passage():
    first = dict(source_id="filter", engine_scope=["ЯМЗ-536"], verified=True,
                 topics=["фильтр", "замен"], answer_text="Замените фильтр.", pdf_page=10)
    second = dict(source_id="drain", engine_scope=["ЯМЗ-536"], verified=True,
                  topics=["сли[вт]", "конденсат"], answer_text="Слейте конденсат.", pdf_page=25)

    class Manuals:
        def search(self, fleet, engine, query):
            assert (fleet, engine) == ("demo", "ЯМЗ-536")
            if query.startswith("как слить"):
                return [second | {"engine_scope": ["ЯМЗ-236М2"], "source_id": "foreign"}, second]
            return [first]

    with httpx.Client() as http:
        reply = Agent(Settings(llm_model=None), http, Manuals()).turn(
            "question", fleet_id="demo", vehicle_id="demo", session_id="demo", engine="ЯМЗ-536",
            question="Когда заменять фильтр и как слить конденсат?",
        )["reply"]
    assert [item["source_id"] for item in reply["evidence"]] == ["filter", "drain"]
    assert first["answer_text"] in reply["text"] and second["answer_text"] in reply["text"]


def test_explicit_manual_still_applies_to_each_part_of_a_compound_question():
    class Manuals:
        def search(self, fleet, engine, query, **scope):
            assert "yamz-236-rk" in scope["manual_ids"]
            assert "yamz-236-re" not in scope["manual_ids"]
            return [{
                "source_id": "other-manual", "manual_id": "yamz-236-re", "engine_scope": [engine],
                "verified": True, "topics": ["крышк"], "answer_text": "Снимите крышку.",
            }]

    question = "Как снять крышку и чем смазать уплотнение по РК?"
    with httpx.Client() as http:
        agent = Agent(Settings(llm_model=None), http, Manuals())
        answers = agent.answer_parts(
            {"fleet_id": "demo", "engine": "ЯМЗ-236М2"}, question_parts(question), [], question, {},
        )
    assert answers == [None, None]


def test_location_in_reviewed_limit_also_answers_the_elliptical_followup():
    source = dict(source_id="sled", manual_id="yamz-536-rk", engine_scope=["ЯМЗ-536"], verified=True,
                  topics=["ползун", "износ"], pdf_page=30,
                  answer_text="Допустимый износ ползуна составляет 0,20 мм. "
                              "Наибольший износ находится в верхней части ползуна.")

    class Manuals:
        def search(self, *args):
            return [source]

    with httpx.Client() as http:
        reply = Agent(Settings(llm_model=None), http, Manuals()).turn(
            "question", fleet_id="demo", vehicle_id="demo", session_id="demo", engine="ЯМЗ-536",
            question="Какой износ ползуна допустим и где на ползуне он обычно максимальный?",
        )["reply"]
    assert "недостаточно" not in reply["text"]
    assert reply["text"].count(source["answer_text"]) == 1


def test_verified_sentence_can_cover_a_dependent_count_or_stage_but_not_a_different_subject():
    from app.agent.evidence import reviewed_clause

    fact = dict(verified=True, answer_text="Предусмотрено 4 класса вкладышей. "
                "После опрессовки проверьте герметичность стыка.")
    reply = {"evidence": [fact]}
    assert reviewed_clause(reply, "сколько предусмотрено классов вкладышей") == reply
    assert reviewed_clause(reply, "что проверяют после опрессовки") == reply
    assert not reviewed_clause(reply, "сколько предусмотрено крепёжных болтов")
    assert not reviewed_clause(reply, "что проверяют до опрессовки")


def test_reader_gets_the_full_question_when_verified_clauses_cover_only_part():
    source = dict(source_id="shaft", engine_scope=["ЯМЗ-536"], verified=True,
                  topics=["вал", "снят"], pdf_page=30, answer_text="Снимите вал со стороны картера.")

    class Manuals:
        def search(self, *args):
            return [source]

    question = "Как снять вал и чем смазать уплотнение?"
    with httpx.Client() as http:
        agent = Agent(Settings(llm_model=None), http, Manuals())
        calls = []

        def read_excerpt(state, query, candidates, **_kwargs):
            calls.append(query)
            return {"kind": "evidence", "text": "Проверенная выдержка для обеих операций.", "evidence": [source]}

        agent.pick_excerpt = read_excerpt
        reply = agent.turn("question", fleet_id="demo", vehicle_id="demo", session_id="demo",
                           engine="ЯМЗ-536", question=question)["reply"]
    assert calls == [question] and "недостаточно" not in reply["text"]


def test_observation_comparison_requires_a_single_measurement_in_matching_units():
    from app.knowledge.norms import TechnicalNorm

    limit = TechnicalNorm("Диаметр", None, "25.05", "мм", "дефектовка")
    assert "превышают" in limit.compare_observation("Диаметр получился 25,06 мм.")
    assert not limit.compare_observation("Диаметр получился 25,05 мм.")
    assert not limit.compare_observation("Диаметр получился 25,06 см.")
    assert not limit.compare_observation("Получился 25,06 мм при образце 26 мм.")


def test_matching_component_cannot_substitute_a_different_requested_property():
    from app.knowledge.catalog import matches_reviewed_topic

    hit = {"verified": True, "topics": ["температур", "антифриз"],
           "section": "Рабочая температура", "answer_text": "Рабочая температура антифриза составляет 90 °C."}
    assert matches_reviewed_topic(hit, "Какова рабочая температура антифриза?")
    assert not matches_reviewed_topic(hit, "Антифриз смешали с водой. При какой температуре смесь закипит?")


def test_torque_for_unidentified_fastener_requests_its_designation():
    with httpx.Client() as http:
        result = Agent(Settings(llm_model=None), http, None).turn(
            "question", fleet_id="demo", vehicle_id="demo", session_id="demo", engine="ЯМЗ-536",
            question="Какой момент затяжки неопознанного болта?",
        )
    assert result["tool"] == "refuse"
    assert "обозначение" in result["reply"]["text"] and "крепежа" in result["reply"]["text"]


def test_compound_request_separates_location_from_the_other_operation():
    from app.agent.evidence import question_parts

    assert question_parts("Чем промыть перепускной клапан и куда поставить кольцо?") == [
        "Чем промыть перепускной клапан", "куда поставить кольцо",
    ]


def test_clearance_tabulation_does_not_answer_the_requested_turn():
    from app.knowledge.catalog import supports_requested_property

    question = "На какую долю оборота провернуть вал при регулировке клапанов?"
    assert not supports_requested_property({"answer_text": "Тепловой зазор 0,25–0,30 мм."}, question)
    assert supports_requested_property({"answer_text": "После закрытия клапана довернуть на 1/4 оборота."}, question)


def test_conditional_part_applicability_requires_document_question_and_exact_identifier():
    from app.agent.evidence import conditional_catalogue_reply

    quote = "Прибор 1222.44556 ставится на все двигатели первой версии и только на часть второй."
    hit = {"text": quote, "engine_scope": ["версия 1", "версия 2"], "conditional_engine_scope": ["версия 2"]}
    question = "На какие двигатели согласно руководству ставят прибор 1222.44556?"
    assert conditional_catalogue_reply("версия 2", question, [hit])["evidence"][0]["quote"] == quote
    assert conditional_catalogue_reply("версия 3", question, [hit]) is None
    assert conditional_catalogue_reply("версия 2", "Стоит ли прибор 1222.44556 на моей машине?", [hit]) is None
