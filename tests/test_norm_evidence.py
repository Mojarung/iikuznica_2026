import pytest

from app.agent.norm_evidence import scoped_norms_supported


@pytest.mark.parametrize(("text", "quote", "page", "valid"), [
    ("100 кПа.", "На холостом ходу давление масла не менее 100 кПа.", 21, True),
    ("100 кПа.", "На номинальном режиме давление масла не менее 100 кПа.", 21, False),
    ("100 МПа.", "На холостом ходу давление масла не менее 100 кПа.", 21, False),
    ("Не более 100 кПа.", "На холостом ходу давление масла не менее 100 кПа.", 21, False),
    ("100 кПа.", "На холостом ходу давление масла не менее 100 кПа.", None, False),
    ("100 кПа.", "На холостом ходу давление топлива не менее 100 кПа.", 21, False),
    ("100 кПа.", "На холостом ходу давление масла не менее 100 кПа.", True, False),
])
def test_critical_quantity_requires_own_unit_limit_mode_and_page(text, quote, page, valid):
    engine = "ЯМЗ-236М2"
    hit = {"source_id": "oil", "manual_id": "yamz-236-re", "pdf_page": page,
           "engine_scope": [engine], "quote": quote}
    reply = {"text": text, "evidence": [hit]}
    assert scoped_norms_supported("Какое давление масла на холостом ходу?", reply, engine) is valid


def test_a_real_limit_cannot_be_assigned_to_the_other_valve():
    engine = "ЯМЗ-536"
    hit = {"source_id": "valve", "manual_id": "yamz-536-re", "pdf_page": 173, "engine_scope": [engine],
           "section": "Тепловой зазор клапанов",
           "quote": "Для впускных клапанов 0,30–0,40 мм, для выпускных клапанов 0,40–0,50 мм."}
    question = "Какой зазор у впускных и выпускных клапанов?"
    reply = {"text": hit["quote"], "evidence": [hit]}
    assert scoped_norms_supported(question, reply, engine)
    wrong = reply | {"text": "Для впускных клапанов 0,40–0,50 мм, для выпускных клапанов 0,30–0,40 мм."}
    assert not scoped_norms_supported(question, wrong, engine)


@pytest.mark.parametrize(("clause", "bound", "valid"), [
    ("не ранее, чем через", "не менее", True),
    ("не раньше чем через", "не более", False),
    ("не позднее чем через", "не более", True),
])
def test_temporal_constraint_keeps_its_direction(clause, bound, valid):
    engine = "ЯМЗ-536"
    hit = {"source_id": "control", "manual_id": "yamz-536-re", "pdf_page": 164, "engine_scope": [engine],
           "section": "Контроль уровня масла щупом",
           "quote": f"Контроль осуществлять {clause} 15 минут после остановки двигателя."}
    reply = {"text": f"Нужно выждать {bound} 15 минут после остановки двигателя.", "evidence": [hit]}
    assert scoped_norms_supported("Какая выдержка нужна перед контролем уровня масла?", reply, engine) is valid


def test_another_preheating_procedure_cannot_establish_gearbox_temperature():
    engine = "ЯМЗ-236М2"
    hit = {"source_id": "starting", "manual_id": "yamz-236-re", "pdf_page": 21, "engine_scope": [engine],
           "quote": "Перед пуском ниже минус 22 °C подогрейте охлаждающую жидкость."}
    question = "При какой температуре перед пуском нужно подогреть коробку передач?"
    assert not scoped_norms_supported(question, {"text": hit["quote"], "evidence": [hit]}, engine)


def test_procedure_mode_can_follow_the_verb_in_the_original():
    engine = "ЯМЗ-536"
    quote = "Завернуть болты (6) окончательно ключом S=13, момент 20–25 Н м."
    hit = {"source_id": "pump", "manual_id": "yamz-536-rk", "pdf_page": 272, "engine_scope": [engine],
           "section": "Установка водяного насоса", "quote": quote}
    question = "При установке водяного насоса каким моментом окончательно затянуть болты?"
    assert scoped_norms_supported(question, {"text": quote, "evidence": [hit]}, engine)
    assert scoped_norms_supported(question, {"text": "Болты окончательно затягиваются ключом S=13 с моментом 20–25 Н·м.",
                                             "evidence": [hit]}, engine)


def test_the_source_window_can_name_the_component_but_cannot_supply_an_uncited_value():
    engine = "ЗМЗ-5234.10"
    quote = "При сжатии пружины клапана до длины 40 мм усилие должно быть 45 ± 2,94 Н."
    hit = {"source_id": "pump", "manual_id": "zmz-5234-rk", "pdf_page": 103, "engine_scope": [engine],
           "text": f"Проверка деталей масляного насоса.\n{quote}\nПлоскостность не более 1 мм.",
           "quote": quote}
    question = "Каким должно быть усилие пружины редукционного клапана масляного насоса?"
    assert scoped_norms_supported(question, {"text": quote, "evidence": [hit]}, engine)
    assert not scoped_norms_supported(question, {"text": quote + " Толщина 1 мм.", "evidence": [hit]}, engine)
    assert not scoped_norms_supported(question, {"text": "Проверьте пружину.", "evidence": [hit]}, engine)
