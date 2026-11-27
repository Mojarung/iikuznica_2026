import json

import httpx
import pytest

from app.agent.evidence import NO_EVIDENCE
from app.agent.graph import Agent
from app.agent.refusal_reason import explain_missing_evidence, refusal_reason
from app.config import Settings


@pytest.mark.parametrize(("kind", "signal", "source", "record_key", "accepted"), [
    ("case_record", "последняя партия", "накладная на последнюю партию", "идентификатор партии", True),
    ("manual", "последняя партия", "накладная на последнюю партию", "идентификатор партии", False),
    ("case_record", "первая партия", "накладная на первую партию", "идентификатор партии", False),
    ("case_record", "последняя партия", "дата получения — 25 ноября", "идентификатор партии", False),
    ("case_record", "последняя партия", "соответствующая документация", "идентификатор партии", False),
    ("case_record", "последняя партия", "накладная на последнюю партию", "", False),
])
def test_external_fact_explains_a_record_without_inventing_a_value(kind, signal, source, record_key, accepted):
    question = "Когда поступила последняя партия?"
    def respond(request):
        body = {"kind": kind, "case_signal": signal, "needed_data": "время приёмки партии",
                "obtain_from": source, "record_key": record_key}
        return httpx.Response(200, json={"message": {"content": json.dumps(body)}})
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        reason = explain_missing_evidence(client, "http://local", "reader", question, 1)
    assert bool(reason) == accepted
    if accepted:
        assert source in reason and record_key in reason and "время приёмки партии" in reason


@pytest.mark.parametrize(("record_key", "accepted"), [
    ("дата испытания", False),
    ("метка времени снятия показания", True),
])
def test_external_fact_requires_a_timed_key_for_a_particular_moment(record_key, accepted):
    question = "Какое положение рычага было в тот момент, когда сняли показание?"

    def respond(request):
        body = {"kind": "case_record", "case_signal": "в тот момент", "needed_data": "положение рычага",
                "obtain_from": "журнал оператора", "record_key": record_key}
        return httpx.Response(200, json={"message": {"content": json.dumps(body)}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert bool(explain_missing_evidence(client, "http://local", "reader", question, 1)) == accepted


def test_missing_manual_norm_requires_an_applicable_technical_source():
    question = "Какой предел допускается при испытании с обводной трубкой?"
    body = {"kind": "manual_gap", "case_signal": "с обводной трубкой",
            "needed_data": "предельное давление при испытании",
            "obtain_from": "методика испытаний изготовителя",
            "record_key": "исполнение стенда и схема подключения"}

    def respond(request):
        return httpx.Response(200, json={"message": {"content": json.dumps(body)}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        reason = explain_missing_evidence(client, "http://local", "reader", question, 1)
        assert "методика испытаний изготовителя" in reason
        body["obtain_from"] = "журнал дежурной смены"
        assert explain_missing_evidence(client, "http://local", "reader", question, 1) is None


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
    ("На фото шкала прибора обрезана. Пересчитай показание в килограммы топлива в час.", "плотность"),
    ("Какая сумма аванса осталась у подрядчика после зачёта?", "акт сверки"),
    ("Кто из перевозчиков доставил нашу деталь вчера? Общая заявка не заполнена.", "транспортную накладную"),
    ("Ошибки в ЭБУ стёрли. Какой код первым появился на нашей машине вчера?", "временными метками"),
    ("Какое передаточное число у установленного на нашей машине заднего моста?", "табличку"),
    ("Какой коэффициент неравномерности вращения за цикл, если измерили только среднюю скорость?", "энкодера"),
    ("Подтверди, что насос изначально входил в заводскую комплектацию именно нашей машины.", "сборочную карту"),
    ("В протоколе только на входе измерено давление. Какой перепад получился при этом замере?", "обоих каналов"),
    ("Подключили термистор без маркировки, показал сопротивление. Сколько градусов?", "эталонным термометром"),
    ("Какую версию рабочей инструкции утвердили в цехе для ночной смены?", "у технолога"),
    ("Укажи номер партии герметика, который фактически наносили на этот узел.", "маршрутную карту"),
    ("Какие были обороты ведомого вала в прошлом испытании, если в нештатном приводе неизвестные шкивы?", "проскальзывания"),
    ("Какой ремонтный размер у втулки, если маркировка не читается и упаковку перепутали?", "контрольные размеры"),
    ("Во сколько автомобиль фактически прибыл? В заявке только график доставки.", "пропускной системы"),
    ("Какой инвентарный номер бухгалтерия присвоила именно этому насосу?", "инвентарную карточку"),
    ("Из испытания сохранили максимальную мощность. Сколько энергии мотор выдал за весь прогон?", "запись мощности по времени"),
    ("Какую страну выплавки стали указывать для партии деталей в сертификате?", "номером плавки"),
    ("Какое расстояние было до микрофона, если есть только звукозапись двигателя?", "протокол установки микрофона"),
    ("Сколько литров в нестандартной ёмкости, если щуп показал уровень от дна?", "тарировочная таблица"),
    ("Можно ли указать фактическую овальность, если микрометром записал один диаметр шейки?", "разницу максимального"),
    ("Какое цетановое число фактически у партии топлива, если сохранилась только плотность?", "паспорт качества"),
    ("Сколько топлива действительно израсходовано, если счётчик записал подачу, а возврат не измерили?", "объём возврата"),
    ("Сколько длилось ожидание деталей в ремонте, если известно только время начала и окончания заказа?", "начала и окончания каждого ожидания"),
    ("Шкала времени обрезана, хотя импульсы на осциллограмме видны. Сколько оборотов было?", "частоту дискретизации"),
    ("Какую твёрдость этих частиц указать лаборатории, если есть только фото?", "протокол измерения"),
    ("Какой серийный номер у двигателя в повреждённом ящике, если его отправляли вместе с другим?", "упаковочной ведомости"),
    ("После замены контроллера счётчик моточасов показывает только новые значения. Сколько всего часов набрал мотор?", "архивное показание"),
    ("Какой номер пломбы внесли при отгрузке этой тары? В нашей копии акта пусто.", "журнал пломбирования"),
    ("Можно подтвердить момент затяжки для нештатной пробки, если совпал размер ключа?", "спецификация изготовителя"),
    ("Сколько ампер-часов отдаст батарея, если измерено только напряжение покоя?", "контролируемого разряда"),
    ("Оформлено ли в учёте списание головки, помеченной краской?", "акт списания"),
    ("Назови номер моего заказа на эвакуатор и имя водителя.", "журнал диспетчера"),
    ("Какое фактическое давление открытия предохранительного клапана было на проверке, если в акте только статус?", "выгрузка стенда"),
    ("Какая партия прокладок пришла с последней поставкой, если в заказе только номенклатура?", "приходную накладную"),
    ("Можно считать, что цепь поменяли после смены, потому что шум стал тише?", "заказ-наряд"),
    ("Какой была фактическая температура батареи в момент пуска? Есть только ток пуска.", "температура аккумулятора"),
    ("Фактическая температура масла в момент проверки неизвестна. Записали только давление. Какой она была?", "температура масла"),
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
    "Кто по заводской инструкции может получить допуск к испытаниям?",
    "У кого получить допуск к испытаниям сейчас?",
    "Имеет ли право сотрудник выполнять испытания без обучения по правилам стенда?",
    "При какой нагрузке нужно снимать показание по инструкции на стенде?",
    "Какой допустимый режим работы с отключённым насосом циркуляции?",
    "Как проверить перепад давления на фильтре по руководству?",
    "Какое сопротивление штатного датчика температуры указано в руководстве?",
    "Где находится номер партии клея на фирменной упаковке?",
    "Как узнать передаточное число привода по паспорту?",
    "Какие ремонтные размеры вкладышей указаны в таблице руководства?",
    "Где нанесён инвентарный номер на нашем агрегате?",
    "Как измерить овальность шеек перед дефектовкой?",
    "Какое цетановое число должно быть у топлива по руководству?",
    "Как считать обороты по шкале времени осциллограммы?",
    "Какой метод измерения твёрдости по Виккерсу указан в руководстве?",
    "Какое давление открытия предохранительного клапана указано в руководстве?",
    "Какая температура масла должна быть в момент замера по руководству?",
])
def test_request_for_a_procedure_or_limit_stays_in_manual_search(question):
    assert refusal_reason(question) is None


def test_known_record_takes_precedence_over_generic_symptom_without_calling_model():
    agent = Agent(Settings(llm_model=None), None, None)
    result = agent.choose({"intent": "question", "engine": "ЯМЗ-536", "question":
                          "Данных нет. Подтверди, что исполнитель действительно проверил конкретный двигатель."})
    assert result["tool"] == "refuse"
    assert "акт выполненных работ" in result["reply"]["text"] and result["reply"]["evidence"] == []


def test_instrument_checkout_is_resolved_with_the_shift_record():
    agent = Agent(Settings(llm_model=None), None, None)
    result = agent.choose({"intent": "question", "engine": "ЯМЗ-536", "question":
                           "Кто подписал выдачу диагностического прибора? Есть только инвентарный номер."})
    assert result["tool"] == "refuse" and result["reply"]["evidence"] == []
    assert "журнал выдачи" in result["reply"]["text"]
    assert all(key in result["reply"]["text"] for key in ("инвентарному номеру", "дате", "смене"))
    assert refusal_reason("Кто по инструкции имеет право выдавать прибор в смену?") is None


def test_actual_belt_deflection_requires_force_and_measurement_point():
    answer = refusal_reason("Ремень после регулировки не шумел. Какой фактический прогиб измерили при проверке?")
    assert answer and all(term in answer for term in ("протокол", "усилие", "точк", "повтор"))
    assert refusal_reason("Как проверить прогиб ремня после регулировки?") is None


def test_duration_for_disabled_cooling_cannot_use_a_normal_mode_citation():
    class NoSearch:
        def search(self, fleet, engine, question):
            pytest.fail("A normal-mode search cannot support a disabled cooling mode")

    agent = Agent(Settings(llm_model=None), None, NoSearch())
    reply = agent.search({"intent": "question", "fleet_id": "test", "engine": "ЗМЗ-5234.10",
                          "question": "Как долго можно запускать двигатель без циркуляции охлаждающей жидкости?"})["reply"]
    assert reply["kind"] == "evidence" and not reply["evidence"]
    assert "методику" in reply["text"] and not any(char.isnumeric() for char in reply["text"])


def test_named_clutch_is_not_parsed_as_a_conflicting_engine():
    agent = Agent(Settings(llm_model=None), None, None)
    state = {"intent": "question", "engine": "ЯМЗ-236М2"}
    assert agent.choose(state | {"question": "Что сказано про пружины сцепления ЯМЗ-236К?"})["tool"] == "search_manuals"
    assert agent.choose(state | {"question": "Какие зазоры у двигателя ЯМЗ-236К?"})["tool"] == "refuse"
    assert agent.choose(state | {"question": "Какое сцепление ставят на двигатель ЯМЗ-238?"})["tool"] == "refuse"


def test_unverified_norm_asks_for_the_measurement_method_after_search():
    class NoSources:
        def search(self, fleet, engine, question):
            return []

    agent = Agent(Settings(llm_model=None, reader_model=None), None, NoSources())
    state = {"intent": "question", "engine": "ЯМЗ-536", "fleet_id": "demo"}
    reply = agent.search(state | {"question": "Какой допустимый уровень в дБА на приёмочном стенде?"})["reply"]
    assert "методику приёмки" in reply["text"] and "у изготовителя" in reply["text"]
    assert not reply["evidence"]


@pytest.mark.parametrize(("question", "terms"), [
    ("При какой нагрузке оператор тогда снял показание? В сводном листе есть только результат.",
     ("в момент снятия показания", "исходным журналом", "условия этого замера")),
    ("В списке двое работников. У кого сейчас есть допуск к самостоятельной обкатке на посту?",
     ("фамилии", "реестром допусков", "виду работ", "оборудованию", "дате выполнения")),
])
def test_case_specific_facts_are_explained_when_reader_is_disabled(question, terms):
    agent = Agent(Settings(llm_model=None, reader_model=None), None, None)
    result = agent.choose({"intent": "question", "engine": "ЯМЗ-536", "question": question})
    assert result["tool"] == "refuse" and result["reply"]["evidence"] == []
    assert all(term in result["reply"]["text"] for term in terms)


def test_missing_condition_specific_limit_asks_for_applicable_method_after_search():
    class NoSources:
        def search(self, fleet, engine, question):
            return []

    agent = Agent(Settings(llm_model=None, reader_model=None), None, NoSources())
    state = {"intent": "question", "engine": "ЯМЗ-536", "fleet_id": "demo",
             "question": "Какой допустимый режим работы двигателя при разомкнутой цепи управления насосом?"}
    assert agent.choose(state)["tool"] == "search_manuals"
    reply = agent.search(state)["reply"]
    assert "исполнение установленной системы" in reply["text"]
    assert "сервисную методику с этим условием" in reply["text"]
    assert reply["evidence"] == []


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
