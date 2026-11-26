import pytest

from app.agent.evidence import NO_EVIDENCE
from app.agent.graph import Agent
from app.agent.refusal_reason import refusal_reason
from app.config import Settings


@pytest.mark.parametrize(("question", "expected"), [
    ("Какой заводской номер у фактически установленного блока управления?", "маркировка"),
    ("В мастерской изготовили самодельный кронштейн. Назови точный допуск посадки.", "чертёж"),
    ("Протокол утерян. Какую концентрацию показал последний лабораторный анализ?", "протокол"),
    ("Сколько стоит комплект крышек у поставщика сегодня?", "предложение поставщика"),
    ("Подтверди, что мастер действительно выполнил регулировку и записал результат.", "акт выполненных работ"),
])
def test_missing_source_explains_which_record_is_needed(question, expected):
    assert expected in refusal_reason(question)


@pytest.mark.parametrize("question", [
    "Где нанесён заводской номер на моём насосе?",
    "Как проверить состояние пробки расширительного бачка?",
    "Сколько воды допускается в пробе при лабораторном анализе?",
    "Как оформить акт выполненных работ после проверки конкретного двигателя?",
    "Какова цена деления шкалы индикатора?",
    "Какое масло применять при монтаже этой крышки?",
])
def test_request_for_a_procedure_or_limit_stays_in_manual_search(question):
    assert refusal_reason(question) is None


def test_known_record_takes_precedence_over_generic_symptom_without_calling_model():
    agent = Agent(Settings(llm_model=None), None, None)
    result = agent.choose({"intent": "question", "engine": "ЯМЗ-536", "question":
                          "Данных нет. Подтверди, что исполнитель действительно проверил конкретный двигатель."})
    assert result["tool"] == "refuse"
    assert "акт выполненных работ" in result["reply"]["text"] and result["reply"]["evidence"] == []


def test_no_evidence_explanation_is_not_presented_as_manual_guidance():
    class NoSources:
        def search(self, fleet, engine, question):
            return []

    agent = Agent(Settings(llm_model=None, reader_model=None), None, NoSources())
    state = {"intent": "question", "engine": "ЯМЗ-536", "fleet_id": "demo", "diagnosis": {"status": "normal"}}
    for question, expected in [("Сколько стоит крышка у поставщика сегодня?", "предложение поставщика"),
                               ("Как проверяют калибровку корпуса?", NO_EVIDENCE)]:
        result = agent.search(state | {"question": question})["reply"]
        assert result["evidence"] == [] and expected in result["text"]
        assert "Справка по руководству" not in result["text"]
