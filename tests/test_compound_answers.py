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

from app.agent.graph import Agent
from app.config import Settings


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


def test_location_in_reviewed_limit_also_answers_the_elliptical_followup():
    source = dict(source_id="sled", engine_scope=["ЯМЗ-536"], verified=True,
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
    assert "обозначение крепежа" in result["reply"]["text"]
