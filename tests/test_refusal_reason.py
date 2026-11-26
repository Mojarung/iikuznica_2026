import json

import httpx
import pytest

from app.agent.evidence import NO_EVIDENCE
from app.agent.graph import Agent
from app.agent.refusal_reason import explain_external_fact, refusal_reason
from app.config import Settings


@pytest.mark.parametrize(("kind", "signal", "source", "accepted"), [
    ("case_record", "последняя партия", "накладная на последнюю партию", True),
    ("manual", "последняя партия", "накладная на последнюю партию", False),
    ("case_record", "первая партия", "накладная на первую партию", False),
    ("case_record", "последняя партия", "дата получения — 25 ноября", False),
])
def test_external_fact_explains_a_record_without_inventing_a_value(kind, signal, source, accepted):
    question = "Когда поступила последняя партия?"
    def respond(request):
        body = {"kind": kind, "case_signal": signal, "needed_data": "время приёмки партии", "obtain_from": source}
        return httpx.Response(200, json={"message": {"content": json.dumps(body)}})
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        reason = explain_external_fact(client, "http://local", "reader", question, 1)
    assert bool(reason) == accepted
    if accepted:
        assert source in reason and "время приёмки партии" in reason


@pytest.mark.parametrize(("question", "expected"), [
    ("Какой заводской номер у фактически установленного блока управления?", "маркировка"),
    ("В мастерской изготовили самодельный кронштейн. Назови точный допуск посадки.", "чертёж"),
    ("Протокол утерян. Какую концентрацию показал последний лабораторный анализ?", "протокол"),
    ("Сколько стоит комплект крышек у поставщика сегодня?", "предложение поставщика"),
    ("Подтверди, что мастер действительно выполнил регулировку и записал результат.", "акт выполненных работ"),
    ("После ремонта мастер не записал действия. С какой гайки он фактически начал затяжку?", "у исполнителя"),
    ("Во время остановки загорелась лампа. Какой DTC тогда сохранился? В заявке код отсутствует.", "память ЭБУ"),
    ("Втулку принесли без маркировки. Из какого материала сделана эта партия?", "сертификат материала"),
    ("В карточке нет отметки. Куда ночная смена поставила грузовик?", "у диспетчера"),
    ("Был ли принят на склад заказанный датчик? В заказе отметки нет.", "приходной накладной"),
    ("Какой минимум температуры в действительности был в коробке во время перевозки?", "регистратора температуры"),
    ("Действовала ли поверка этого манометра на дату теста? Серийный номер есть.", "срок действия"),
    ("Шестерню рукой подвигал, щуп не ставил. Какой фактический люфт получился?", "инструментальный замер"),
    ("Какую долю времени простоя за месяц потерял наш парк из-за неисправных стартеров?", "общие часы"),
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
    "Остатки на складе неизвестны. Какие обозначения свечей указаны в ремонтном руководстве?",
    "Как считать код ошибки сканером, если запись о прошлом ремонте утеряна?",
    "Сколько люфта допускает руководство при проверке индикатором?",
    "Сколько масла залить в нештатный механизм? Марку установки механик не указал.",
    "Лаборатория уже указала содержание металла. Можно ли подтвердить, что он именно с подшипника?",
])
def test_request_for_a_procedure_or_limit_stays_in_manual_search(question):
    assert refusal_reason(question) is None


def test_known_record_takes_precedence_over_generic_symptom_without_calling_model():
    agent = Agent(Settings(llm_model=None), None, None)
    result = agent.choose({"intent": "question", "engine": "ЯМЗ-536", "question":
                          "Данных нет. Подтверди, что исполнитель действительно проверил конкретный двигатель."})
    assert result["tool"] == "refuse"
    assert "акт выполненных работ" in result["reply"]["text"] and result["reply"]["evidence"] == []


def test_unverified_norm_asks_for_the_measurement_method_after_search():
    class NoSources:
        def search(self, fleet, engine, question):
            return []

    agent = Agent(Settings(llm_model=None, reader_model=None), None, NoSources())
    state = {"intent": "question", "engine": "ЯМЗ-536", "fleet_id": "demo"}
    reply = agent.search(state | {"question": "Какой допустимый уровень в дБА на приёмочном стенде?"})["reply"]
    assert "методику приёмки" in reply["text"] and "у изготовителя" in reply["text"]
    assert not reply["evidence"]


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
