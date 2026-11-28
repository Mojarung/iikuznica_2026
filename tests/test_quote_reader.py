import json
from time import time

import httpx
import pytest

from app.agent import quote_reader
from app.agent.chat_completion import OAUTH, BlockedCompletion, GigaChat
from app.agent.quote_reader import (
    GroundedAnswer, Selection, compare_measured_difference, ground_answer, render_selection, source_excerpt,
)


def test_procedure_cannot_invent_a_gear_or_idle_condition():
    text = "Запустить двигатель при включённой прямой передаче и проработать на режиме 1400–1600 об/мин."
    hit = {"source_id": "conservation", "engine_scope": ["ЯМЗ-236М2"], "text": text}
    for answer in ("Работать на первой передаче.", "Работать на холостом ходу."):
        selection = GroundedAnswer(answer=answer, passages=[{"fragment": 1, "quote": text}])
        assert ground_answer("ЯМЗ-236М2", "В каком режиме прокрутить коробку передач?", [hit], selection) is None


def test_line_selection_preserves_the_torque_for_each_fastener():
    text = ("Завернуть гайку ключом S=22, обеспечив затяжку моментом\nМкр=28–32 Н м.\n"
            "Завернуть гайку ключом S=19, обеспечив затяжку моментом\nМкр=28–32 Н м.")
    hit = {"source_id": "pipe", "engine_scope": ["ЯМЗ-536"], "text": text}
    selection = Selection(citations=[{"fragment": 1, "first": 1, "last": 3}])
    result = render_selection("ЯМЗ-536", "Какими ключами и каким моментом затянуть гайки?", [hit], selection)
    assert result["text"].count("28–32") == 2
    assert result["evidence"][0]["quoted_lines"] == [1, 4]


def test_reader_deadline_during_recovery_remains_a_timeout(monkeypatch):
    clock = iter((0, 0, 20))
    monkeypatch.setattr(quote_reader, "perf_counter", lambda: next(clock))
    engine = "ЯМЗ-536"
    calls = []

    def answer(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={"message": {"content": '{"answer":"","passages":[]}'}})

    with httpx.Client(transport=httpx.MockTransport(answer)) as http:
        with pytest.raises(httpx.ReadTimeout, match="reader time budget exhausted"):
            quote_reader.read_quotes(http, "http://reader.invalid", "fixture", engine,
                                     "Как проверить герметичность?", [{
                                         "source_id": "manual",
                                         "engine_scope": [engine],
                                         "text": "После запуска необходимо проверить герметичность соединения.",
                                     }], verify=True, timeout=20)

    assert calls == ["/api/chat"]


@pytest.mark.parametrize("verdict", ["complete", "wrong_conditions"])
def test_malformed_reader_draft_uses_verified_pdf_lines(verdict):
    engine = "ЯМЗ-536"
    quote = "После запуска необходимо проверить герметичность соединения."
    replies = iter([
        {"answer": "Неподтверждённый черновик", "passages": None},
        {"citations": [{"fragment": 1, "first": 1, "last": 1}]},
        {"verdict": verdict},
    ])

    def respond(_):
        return httpx.Response(200, json={"message": {"content": json.dumps(next(replies))}})

    fragments = [{"source_id": "manual", "engine_scope": [engine], "text": quote}]
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        answer, _ = quote_reader.read_quotes(http, "http://reader.invalid", "fixture", engine,
                                             "Когда проверить герметичность соединения?", fragments, verify=True)

    if verdict == "complete":
        assert answer["text"] == f"«{quote}»"
        assert answer["evidence"][0]["quote"] == quote
    else:
        assert answer is None
    assert next(replies, None) is None


def test_provider_block_does_not_start_pdf_line_recovery():
    completions = []

    def respond(request):
        if str(request.url) == OAUTH:
            return httpx.Response(200, json={"access_token": "fixture", "expires_at": (time() + 900) * 1000})
        completions.append(request)
        return httpx.Response(200, json={"choices": [{"finish_reason": "blacklist", "message": {"content": ""}}]})

    engine = "ЯМЗ-536"
    fragments = [{"engine_scope": [engine], "source_id": "manual", "text": "Проверьте герметичность соединения."}]
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        reader = GigaChat("fixture", "GIGACHAT_API_PERS", http=http)
        with pytest.raises(BlockedCompletion):
            quote_reader.read_quotes(reader, "http://unused", "fixture", engine,
                                     "Когда проверить герметичность соединения?", fragments, verify=True)
    assert len(completions) == 1


def test_measured_difference_cannot_invert_the_manual_limit():
    quote = "Разница в длине двух деталей допускается не более 2 мм."
    question = "Разница длин получилась 3 мм. Можно ли установить?"
    assert "превышает" in compare_measured_difference(question, quote)
    assert compare_measured_difference(question.replace("мм", "см"), quote) is None
    assert compare_measured_difference(question.replace("3 мм", "2 мм"), quote) is None


@pytest.mark.parametrize(("question", "accepted"), [
    ("Где на моторе находится деталь под цифрой 2?", False),
    ("Что на рисунке 12 обозначено цифрой 2?", False),
    ("Что на рисунке 62 обозначено цифрой 2?", True),
    ("Под цифрой 2 обозначен топливопровод?", True),
])
def test_position_in_legend_needs_the_figure_or_the_part(question, accepted):
    engine = "ЗМЗ-40904.10"
    quote = "2 – топливопровод;"
    fragments = [{
        "source_id": "fuel-rail", "engine_scope": [engine],
        "text": f"Рис.62. Топливопровод распределительный с форсунками\n{quote}",
    }]
    grounded = GroundedAnswer.model_validate({
        "answer": "Топливопровод.", "passages": [{"fragment": 1, "quote": quote}],
    })
    extracted = Selection.model_validate({"citations": [{"fragment": 1, "first": 2, "last": 2}]})
    assert bool(ground_answer(engine, question, fragments, grounded)) is accepted
    assert bool(render_selection(engine, question, fragments, extracted)) is accepted


def test_rotation_for_next_cylinder_cannot_use_a_quote_for_the_first():
    question = "Первый цилиндр уже проверили, перешли к следующему. На какую долю оборота повернуть вал?"
    engine = "ЯМЗ-236М2"
    first = "Для первого цилиндра дополнительно повернуть вал на 1/4–1/3 оборота."
    next_cylinder = "Для следующего цилиндра повернуть в направлении вращения ещё на 1/4–1/3 оборота."
    for quote, expected in ((first, False), (next_cylinder, True)):
        selection = GroundedAnswer.model_validate({
            "answer": quote, "passages": [{"fragment": 1, "quote": quote}],
        })
        assert bool(ground_answer(engine, question, [
            {"source_id": "rotation", "engine_scope": [engine], "text": quote},
        ], selection)) is expected


def test_comparison_preserves_both_parts_of_a_verified_distinction():
    engine = "ЯМЗ-536"
    quote = "У верхней втулки метка круглая, у нижней втулки метка квадратная."
    selection = GroundedAnswer.model_validate({
        "answer": "У верхней втулки круглая метка.", "passages": [{"fragment": 1, "quote": quote}],
    })
    reply = ground_answer(engine, "Как отличить верхнюю втулку от нижней?", [
        {"source_id": "id", "engine_scope": [engine], "text": quote},
    ], selection)
    assert quote in reply["text"]


def test_angle_keeps_its_reference_axis_in_the_answer():
    engine = "ЯМЗ-536"
    quote = "При полном открытии указатель наклонён на 12° к вертикальной оси."
    selection = GroundedAnswer.model_validate({
        "answer": "Открыть на угол 12°.", "passages": [{"fragment": 1, "quote": quote}],
    })
    reply = ground_answer(engine, "Какое положение соответствует полному открытию?", [
        {"source_id": "id", "engine_scope": [engine], "text": quote},
    ], selection)
    assert quote in reply["text"]


def test_quote_with_copy_error_returns_actual_source_with_qualifiers():
    original = "При осмотре исправную деталь разрешается установить на место только после очистки."
    copied = original.replace("исправную", "новую")
    assert source_excerpt(original, copied) == original
    assert source_excerpt(original, "Проверить пробег автомобиля после ремонта.") is None


def test_reader_rejects_new_numeric_claim_and_preserves_original_decimal():
    engine = "ЯМЗ-536"
    quote = "Проверять усилие при нагрузке 5,0 Н."
    fragments = [{"source_id": "id", "engine_scope": [engine], "text": quote}]
    for number, accepted in [("5", True), ("6", False)]:
        selection = GroundedAnswer.model_validate({
            "answer": f"При нагрузке {number} Н.", "passages": [{"fragment": 1, "quote": quote}],
        })
        reply = ground_answer(engine, "При какой нагрузке проверять?", fragments, selection)
        assert bool(reply) == accepted
        if accepted:
            assert reply["evidence"][0]["quote"] == quote


@pytest.mark.parametrize(("answer", "valid"), [
    ("Для ЯМЗ-536 проверять при нагрузке 5 Н.", True),
    ("Для ЯМЗ-536 проверять при нагрузке 536 Н.", False),
    ("Для ЯМЗ-5366 проверять при нагрузке 5 Н.", False),
])
def test_reader_separates_the_selected_model_from_a_claimed_measurement(answer, valid):
    engine = "ЯМЗ-536"
    quote = "Проверять усилие при нагрузке 5 Н."
    fragment = {"source_id": "id", "engine_scope": [engine], "text": quote}
    selection = GroundedAnswer(answer=answer, passages=[{"fragment": 1, "quote": quote}])
    assert bool(ground_answer(engine, "При какой нагрузке проверять?", [fragment], selection)) is valid


@pytest.mark.parametrize("bounds", ["1,25–1,75", "от 1,25 до 1,75"])
def test_returned_range_keeps_the_supported_upper_limit_when_synthesis_drops_it(bounds):
    engine = "ЯМЗ-536"
    quote = f"Допустимый зазор между стенкой и кольцом {bounds} мм."
    fragments = [{"source_id": "id", "engine_scope": [engine], "text": quote}]
    selection = GroundedAnswer.model_validate({
        "answer": "Минимальный зазор 1,25 мм.", "passages": [{"fragment": 1, "quote": quote}],
    })
    reply = ground_answer(engine, "Какой зазор допускается между кольцом и стенкой?", fragments, selection)
    assert quote in reply["text"]


def test_source_possibility_is_preserved_when_summary_turns_it_into_a_fact():
    engine = "ЯМЗ-536"
    quote = "При перегрузке возможно разрушение защитного элемента."
    selection = GroundedAnswer(answer="При перегрузке разрушается защитный элемент.",
                               passages=[{"fragment": 1, "quote": quote}])
    reply = ground_answer(engine, "Что происходит при перегрузке?", [
        {"source_id": "id", "engine_scope": [engine], "text": quote},
    ], selection)
    assert quote in reply["text"]


@pytest.mark.parametrize("symbol, display", [("±", "±"), ("\uf0b1", "±"), ("∓", "∓")])
def test_tolerance_stays_with_the_nominal_value_even_if_the_model_cuts_the_quote(symbol, display):
    engine = "ЯМЗ-536"
    nominal = "Номинальное напряжение датчика — 12"
    row = f"{nominal} {symbol} 0,2 В."
    fragment = {"source_id": "sensor", "engine_scope": [engine], "text": row + "\nДалее указан ток."}
    proposed = GroundedAnswer(answer="12 В.", passages=[{"fragment": 1, "quote": nominal}])
    question = "Какое номинальное напряжение датчика?"
    reply = ground_answer(engine, question, [fragment], proposed)
    assert reply["text"] == f"«{nominal} {display} 0,2 В.»"
    assert reply["evidence"][0]["quote"] == row
    selection = Selection.model_validate({"citations": [{"fragment": 1, "first": 1, "last": 1}]})
    assert render_selection(engine, question, [fragment], selection)["text"] == reply["text"]


def test_reader_renders_exact_lines_from_two_sources():
    engine = "ЯМЗ-536"
    fragments = [
        {"source_id": "first", "engine_scope": [engine], "text": "Заголовок\nНапряжение до 36 В."},
        {"source_id": "second", "engine_scope": [engine], "text": "Проверять перед осмотром.\nПримечание"},
    ]
    selection = Selection.model_validate({"citations": [
        {"fragment": 1, "first": 2, "last": 2}, {"fragment": 2, "first": 1, "last": 1},
    ]})
    result = render_selection(engine, "Какое напряжение и когда проверить?", fragments, selection)
    assert result["text"] == "«Напряжение до 36 В.»\n\n«Проверять перед осмотром.»"
    assert [hit["source_id"] for hit in result["evidence"]] == ["first", "second"]


def test_reader_rejects_invalid_lines_and_wrong_model():
    engine = "ЯМЗ-536"
    fragment = {"source_id": "source", "engine_scope": [engine], "text": "Предел для ЯМЗ-236М2."}
    for last in (1, 2):
        selection = Selection.model_validate({"citations": [{"fragment": 1, "first": 1, "last": last}]})
        assert render_selection(engine, "Какой предел?", [fragment], selection) is None


def test_material_standard_cannot_transfer_between_two_operations():
    from app.agent.quote_reader import standards_match_operation

    first = "Очистить посадочную поверхность кольца растворителем по ГОСТ 1234-56."
    second = "Болты крепления корпуса промыть нейтральной жидкостью."
    question = "Чем промыть болты крепления корпуса?"
    assert not standards_match_operation("Болты корпуса промыть по ГОСТ 1234-56.", question, [first, second])
    assert standards_match_operation("Нейтральной жидкостью.", question, [first, second])
    assert standards_match_operation("Жидкостью по ГОСТ 1234-56.", question,
                                     [second.replace("жидкостью", "жидкостью по ГОСТ 1234-56")])


def test_unselected_text_between_quotes_cannot_license_answer_values():
    engine = "ЯМЗ-536"
    first = "Для проверки подготовьте мерный инструмент."
    last = "Остаток материала нанесите равномерно."
    body = first + "\nДля другой операции давление 7 бар.\n" + last
    fragments = [{"source_id": "id", "engine_scope": [engine], "text": body}]
    selection = GroundedAnswer.model_validate({"answer": "При проверке давление 7 бар.", "passages": [
        {"fragment": 1, "quote": first}, {"fragment": 1, "quote": last},
    ]})
    assert ground_answer(engine, "Что сказано о проверке?", fragments, selection) is None


def test_number_of_fasteners_does_not_determine_number_of_wrenches():
    engine = "ЯМЗ-536"
    quote = "Ключами S=10 отвернуть два болта с гайками."
    selection = GroundedAnswer.model_validate({"answer": "Использовать два ключа S=10.",
                                                "passages": [{"fragment": 1, "quote": quote}]})
    fragments = [{"source_id": "id", "engine_scope": [engine], "text": quote}]
    assert ground_answer(engine, "Какие инструменты требуются?", fragments, selection) is None
    selection.answer = "Использовать ключи S=10."
    assert ground_answer(engine, "Какие инструменты требуются?", fragments, selection)


def test_standard_for_one_surface_does_not_extend_to_second_surface():
    from app.agent.quote_reader import standards_match_operation

    quotes = ["Обработать внутреннюю поверхность кольца составом по ГОСТ 1234-56.",
              "Наружную сторону крышки протереть составом."]
    question = "Чем обработать внутреннюю поверхность кольца и наружную сторону крышки?"
    assert not standards_match_operation("Используют состав по ГОСТ 1234-56, наружную сторону крышки "
                                         "тоже протирают этим же составом.", question, quotes)
    assert standards_match_operation("Внутреннюю поверхность кольца обработать составом по ГОСТ 1234-56. "
                                     "Наружную сторону крышки протереть составом.", question, quotes)


def test_module_imprint_cannot_become_part_of_repair_instructions():
    from app.agent.quote_reader import instruction_window

    body = "Нанести защитное покрытие.\nДать поверхности высохнуть."
    imprint = "\nДействительно: Все 777-21-400\nСтраница 9\nРуководство по ремонту\nдвигателей ТЕСТ-777, ТЕСТ-7771,"
    hit = {"source_id": "x", "text": body + imprint}
    assert instruction_window(hit) == {"source_id": "x", "text": body}
    assert hit["text"] == body + imprint
    footer_with_end = imprint.replace("\nСтраница", "\nКонец модуля данных\nСтраница")
    assert instruction_window({"text": body + footer_with_end})["text"] == body
    for text in (body + imprint.replace("Все", "Только исполнение"), body + imprint + "\nДалее установить деталь."):
        assert instruction_window({"text": text})["text"] == text


def test_recovery_retains_secondary_page_after_rejecting_one_incorrect_claim():
    from app.agent.quote_reader import recovery_fragments

    many = [{"text": "Проверить крышку узла и крепление винта."} for _ in range(6)]
    required = {"text": "Осмотреть уплотнение и заменить."}
    selection = GroundedAnswer.model_validate({"answer": "…", "passages": [
        {"fragment": 1, "quote": many[0]["text"]}, {"fragment": 7, "quote": required["text"]}]})
    assert recovery_fragments("Как проверить крышку узла и крепление винта?", [*many, required],
                              selection, reconsider_sources=True)[:2] == [many[0], required]


def test_recovery_uses_caption_to_prioritize_instruction_on_the_same_page():
    from app.agent.quote_reader import recovery_fragments

    caption = {"text": "Рис. 8. Клапан перепускной магистрали.", "section": "", "manual_id": "m", "pdf_page": 2}
    steps = caption | {"text": "Положить кольцо в канавку крышки."}
    wrong = caption | {"pdf_page": 3, "text": "Контроль: клапан и крышку поставить после промывки."}
    ranked = recovery_fragments("Чем промыть клапан перепускной магистрали и куда поставить кольцо?",
                                [wrong, caption, steps], GroundedAnswer(answer="", passages=[]),
                                reconsider_sources=True)
    assert ranked[:2] == [caption, steps]


def test_reader_preserves_original_question_in_synthesis_review_and_recovery():
    engine = "ЯМЗ-536"
    original = "На этой машине подшипник генератора уже точно менять?"
    resolved = "Точно ли нужно менять подшипник генератора?"
    quote = "При подтверждённом износе подшипник генератора требуется заменить."
    shapes = []

    def respond(request):
        data = json.loads(request.content)
        payload = json.loads(data["messages"][-1]["content"])
        assert payload["question"] == original
        assert payload["resolved_reference"] == resolved
        assert "одной общей инструкции недостаточно" in data["messages"][0]["content"]
        properties = data["format"]["properties"]
        if "answer" in properties:
            shapes.append("answer")
            result = {"answer": quote, "passages": [{"fragment": 1, "quote": quote}]}
        elif "verdict" in properties:
            shapes.append("review")
            result = {"verdict": "not_in_manual"}
        else:
            shapes.append("recovery")
            result = {"citations": []}
        return httpx.Response(200, json={"message": {"content": json.dumps(result)}})

    fragment = {"source_id": "manual", "engine_scope": [engine], "text": quote}
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        answer, _ = quote_reader.read_quotes(
            http, "http://reader.invalid", "fixture", engine, resolved, [fragment],
            verify=True, original_question=original,
        )
    assert answer is None
    assert shapes == ["answer", "review", "recovery"]


@pytest.mark.parametrize("value", ["22,5", "22.5"])
def test_reader_rejects_a_detached_decimal_even_when_the_quote_skips_one_label(value):
    engine = "ЯМЗ-536"
    question = "Каков объём системы охлаждения без радиатора?"
    text = ("Заправочные объёмы, л:\n- система смазки двигателя\n- система охлаждения (без\n"
            f"заправочного объёма радиатора)\n{value}")
    hit = {"source_id": "table", "engine_scope": [engine], "text": text}
    for cited, claim in [(value, value), ("22", "22")]:
        selection = GroundedAnswer(answer=f"Объём системы охлаждения без радиатора — {claim} л.",
                                   passages=[{"fragment": 1, "quote": f"заправочного объёма радиатора)\n{cited}"}])
        assert ground_answer(engine, question, [hit], selection) is None
    spans = Selection(citations=[{"fragment": 1, "first": 3, "last": 5}])
    assert render_selection(engine, question, [hit], spans) is None


def test_reader_keeps_an_independent_citation_when_another_has_an_unbound_value():
    engine = "ЯМЗ-536"
    question = "Какое давление масла в прогретом двигателе?"
    pressure = "Давление масла в прогретом двигателе — 400–635 кПа."
    unbound = "- Объём системы смазки\n- Объём системы охлаждения\n22,5"
    text = f"{pressure}\n{unbound}"
    hit = {"source_id": "table", "engine_scope": [engine], "text": text}
    selection = GroundedAnswer(answer=pressure, passages=[
        {"fragment": 1, "quote": unbound},
        {"fragment": 1, "quote": pressure},
    ])
    spans = Selection(citations=[{"fragment": 1, "first": 2, "last": 4},
                                  {"fragment": 1, "first": 1, "last": 1}])
    for reply in (ground_answer(engine, question, [hit], selection),
                  render_selection(engine, question, [hit], spans)):
        proof, = reply["evidence"]
        assert proof["source_id"] == hit["source_id"]
        assert proof["quote"] == pressure
