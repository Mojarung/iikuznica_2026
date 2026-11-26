import os
from contextlib import closing
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import pytest

from app.knowledge.catalog import MANUALS, reviewed_passages
from app.knowledge.extract_norm import (
    extract_fuel_rail_catalogue_reply, extract_norm_reply, extract_positioned_parts_reply, extract_pump_delivery_reply,
    extract_spring_dimensions_reply, extract_starter_specs_reply, positioned_parts_request,
)
from app.knowledge.ingest import EXTRACTOR, PdfDocument, page_fragments, pdf_lines, sha256_file, upper_heading


ENGINE = "ЗМЗ-5234.10"
QUERY = "Каково расстояние между осями коленчатого и распределительных валов?"
QUOTE = ("Расстояние между осями коленчатого и распределительных валов должно быть\n"
         "125,5 ± 0,025 мм.")


def fragment(text=QUOTE, **updates):
    return {"source_id": "example", "manual_id": "zmz-5234-rk", "pdf_page": 92,
            "section": "Ремонт двигателя", "quality": "text_layer", "verified": False,
            "engine_scope": [ENGINE], "source_sha256": reviewed_passages("zmz-5234-rk")[0][1].digest,
            "text": text} | updates


def test_exact_sentence_with_tolerance_and_its_line_span_are_preserved():
    hit = fragment("РЕМОНТ ДВИГАТЕЛЯ\nПроверить втулки. " + QUOTE + " Далее собрать узел.")
    reply = extract_norm_reply(ENGINE, QUERY, [hit, hit])
    assert reply and reply["text"].endswith(f"«{QUOTE}»")
    source, = reply["evidence"]
    assert source == hit | {"quote": QUOTE, "quoted_lines": [2, 3]}


def test_positioned_parts_use_the_requested_operation_even_if_another_is_ranked_first():
    table = "Таблица 4 Запасные части\nНаименование Обозначение/Код Количество Примечания\n"
    removal = fragment("Снятие корпуса насоса\n" + table +
                       "Прокладка корпуса (поз.6) 9000.1100011 3 шт\nПрокладка корпуса (поз.5) 9000.1100022 1 шт")
    install = fragment("Установка корпуса насоса\n" + table +
                       "Прокладка корпуса (поз.6) 9000.1100011 1 шт\nПрокладка корпуса (поз.5) 9000.1100022 3 шт",
                       pdf_page=93, source_id="install")
    question = "Какие номера прокладок корпуса нужны для установки корпуса насоса и сколько штук у позиций 5 и 6?"
    request = positioned_parts_request(question)
    reply = extract_positioned_parts_reply(ENGINE, question, [removal, install], request)
    assert "Позиция 5 — 9000.1100022, 3 шт." in reply["text"]
    assert "Позиция 6 — 9000.1100011, 1 шт." in reply["text"]
    assert [source["source_id"] for source in reply["evidence"]] == ["install"]
    assert extract_positioned_parts_reply(ENGINE, question, [removal], request) is None


@pytest.mark.parametrize(("question", "quote"), [
    ("Подскажите, пожалуйста, по руководству, какое межосевое расстояние коленвала и распредвала?",
     QUOTE),
    ("Напомните, в каком диапазоне должна быть температура ОЖ по РЭ?",
     "Температура охлаждающей жидкости должна быть в пределах 80-100ºС."),
])
def test_workshop_abbreviations_and_conversational_questions_preserve_the_claim(question, quote):
    reply = extract_norm_reply(ENGINE, question, [fragment(quote)])
    assert reply and reply["evidence"][0]["quote"] == quote


@pytest.mark.parametrize("update", [
    {"source_sha256": "0" * 64}, {"quality": "ocr_review"}, {"engine_scope": ["ЯМЗ-536"]},
    {"pdf_page": 999}, {"section": "Технологическая обкатка"},
    {"section": "Только для ЗМЗ-40905.10"},
    {"text": "Для двигателя ранних лет выпуска:\n" + QUOTE},
    {"text": QUOTE + " Однако для ранних выпусков размеры отличаются."},
    {"text": "Расстояние между осями коленчатого и распределительных валов\n125,5 ± 0,025 мм."},
    {"text": QUOTE.replace("мм.", "кПа.")}, {"text": QUOTE.rstrip(".")},
    {"text": QUOTE.replace("125,5 ± 0,025", "125,5–100,0")},
])
def test_uncertain_provenance_conditions_layout_and_dimension_abstain(update):
    assert extract_norm_reply(ENGINE, QUERY, [fragment(**update)]) is None


def test_a_neighboring_quantity_or_unrequested_regime_cannot_supply_the_answer():
    text = ("Давление масла измеряют перед пуском. "
            "Давление воздуха должно составлять 400 кПа.")
    assert extract_norm_reply(ENGINE, "Какое давление масла перед пуском?", [fragment(text)]) is None
    cold = "Диаметр шейки вала должен составлять 50 мм на холодном двигателе."
    assert extract_norm_reply(ENGINE, "Каков диаметр шейки вала?", [fragment(cold)]) is None
    assert extract_norm_reply(ENGINE, "Каков диаметр шейки вала на прогретом двигателе?",
                              [fragment(cold)]) is None
    assert extract_norm_reply(ENGINE, "Каков диаметр шейки вала на холодном двигателе?",
                              [fragment(cold)])["evidence"][0]["quote"] == cold
    observed = "Диаметр шейки вала составляет 50 мм."
    assert extract_norm_reply(ENGINE, "Какой допустимый диаметр шейки вала?", [fragment(observed)]) is None


def test_conflicting_values_and_generic_component_descriptions_abstain():
    assert extract_norm_reply(ENGINE, QUERY, [fragment(), fragment(QUOTE.replace("125,5", "126"))]) is None
    generic = "Расстояние между центрами отверстий должно быть не менее 15 мм."
    assert extract_norm_reply(ENGINE, "Какое расстояние между центрами отверстий?", [fragment(generic)]) is None


SPRING_QUERY = "Какова в таблице 7.4 длина пружин 123-7654321-Б и 456.7654322-02 в свободном состоянии?"
SPRING_HEAD = (
    "Таблица 7.4 – Характеристики пружин\nОбозначение Наименование Материал\n"
    "Длина l в свободном\nсостоянии по чертежу, мм\nОсевая сила пружины\nпо чертежу, F (кгс)\n"
    "Длина l1 при деформации\nпод действием осевой силы, мм\nпо чертежу допустимая без ремонта\n"
    "1 2 3 4 5 6 7\n123-7654321 Б - Пружина\nнаружная\nПроволока"
)
SPRING_ROWS = (
    "Марка СП, ГОСТ 9389-75\n81,5 123-143\n(12,5-14,6)\n61,5 58,2\n"
    "456.7654322-02 Пружина внутренняя\nПроволока\nГОСТ 1071-81\n"
    "71,5 231-252 (23,5-25,7)\n51,5 48,2"
)


def indexed_window(text, order, **updates):
    hit = fragment(text, **updates)
    key = f"{EXTRACTOR}:{hit['manual_id']}:{hit['source_sha256']}:{hit['pdf_page']}:{order}"
    return hit | {"source_id": str(uuid5(NAMESPACE_URL, key))}


def test_spring_table_uses_requested_columns_and_verbatim_windows_in_either_retrieval_order():
    head, rows = indexed_window(SPRING_HEAD, 0), indexed_window(SPRING_ROWS, 1)
    free = extract_spring_dimensions_reply(ENGINE, SPRING_QUERY, [rows, head])
    assert "123-7654321-Б — 81,5 мм" in free["text"] and "456.7654322-02 — 71,5 мм" in free["text"]
    reordered = SPRING_QUERY.replace("123-7654321-Б и 456.7654322-02", "456.7654322-02 и 123-7654321-Б")
    reversed_reply = extract_spring_dimensions_reply(ENGINE, reordered, [head, rows])
    assert reversed_reply["text"].endswith("- 456.7654322-02 — 71,5 мм\n- 123-7654321-Б — 81,5 мм")
    loaded = SPRING_QUERY.replace("в свободном состоянии", "под действием осевой силы")
    under_load = extract_spring_dimensions_reply(ENGINE, loaded, [head, rows])
    assert "123-7654321-Б — 61,5 мм при осевой силе 12,5-14,6 кгс" in under_load["text"]
    assert "456.7654322-02 — 51,5 мм при осевой силе 23,5-25,7 кгс" in under_load["text"]
    loaded_state = SPRING_QUERY.replace("в свободном состоянии", "в нагруженном состоянии")
    assert extract_spring_dimensions_reply(ENGINE, loaded_state, [head, rows]) == under_load
    for reply in (free, under_load):
        assert [source["quote"] for source in reply["evidence"]] == [SPRING_HEAD, SPRING_ROWS]
        assert [source["source_id"] for source in reply["evidence"]] == [head["source_id"], rows["source_id"]]


def test_spring_table_rejects_gaps_shifts_other_editions_and_unsupported_conditions():
    head, rows = indexed_window(SPRING_HEAD, 0), indexed_window(SPRING_ROWS, 1)
    for candidates in (
        [head, indexed_window(SPRING_ROWS, 2)],
        [head, indexed_window(SPRING_ROWS, 1, pdf_page=93)],
        [head, indexed_window(SPRING_ROWS, 1, source_sha256="0" * 64)],
        [head, indexed_window(SPRING_ROWS.replace("81,5 ", ""), 1)],
        [indexed_window(SPRING_HEAD.replace("6 7", "7 6"), 0), rows],
        [head, indexed_window("Другая таблица\n" + SPRING_ROWS, 1)],
    ):
        assert extract_spring_dimensions_reply(ENGINE, SPRING_QUERY, candidates) is None
    for question in (
        SPRING_QUERY.replace("4321-Б", "4321-В"),
        SPRING_QUERY.replace("7.4", "7.5"),
        SPRING_QUERY.replace("в свободном состоянии", "в свободном состоянии и под нагрузкой"),
        SPRING_QUERY.replace("в свободном состоянии", "под нагрузкой при 14 кгс"),
        SPRING_QUERY.replace("в свободном состоянии", "фактически на моей машине"),
        SPRING_QUERY.replace("в свободном состоянии", "в сжатом рабочем положении"),
        SPRING_QUERY.replace("123-7654321-Б", "внутренней 123-7654321-Б"),
    ):
        assert extract_spring_dimensions_reply(ENGINE, question, [head, rows]) is None


def test_original_spring_table_is_extracted_across_two_original_pdf_windows():
    manual = MANUALS["yamz-236-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires customer-provided manuals")
    with PdfDocument(path) as document, closing(document[215]) as pdf_page:
        hits, _ = page_fragments(manual, pdf_page, 216, sha256_file(path), "ОСЬ ПРОМЕЖУТОЧНОЙ ШЕСТЕРНИ")
    question = "Какова по чертежу длина пружин 236-1007020-А и 236-1007021-А в свободном состоянии?"
    reply = extract_spring_dimensions_reply(manual.engines[0], question, list(reversed(hits)))
    assert "236-1007020-А — 76,5 мм" in reply["text"] and "236-1007021-А — 64,5 мм" in reply["text"]
    one, two = reply["evidence"]
    assert "свободном" in one["quote"] and "40,5 36,5" in two["quote"]
    assert all(item["quote"] in item["text"] for item in reply["evidence"])


PUMP_QUERY = "По таблице 9 какие обороты кулачкового вала насоса и какую номинальную подачу за цикл следует установить?"
PUMP_COLUMNS = (
    "Установить следующие номинальные подачи.\nТаблица 9\nМодели\nдвигателей\n"
    "Частота вращения\nкулачкового вала\nнасоса, об/мин\nВеличина подачи\nмм3\n/цикл\n"
    "ЗМЗ-5234.20\nЗМЗ-5234.10\nЗМЗ-5234.30\nЗМЗ-5234.40\n950±12\n770±4\n850±3\n900±7"
)
PUMP_VALUES = "41–45\n66 – 68\n52–56\n54–55"
PUMP_TAIL = "\n".join([*PUMP_COLUMNS.splitlines()[-6:], PUMP_VALUES])


def test_nominal_delivery_table_keeps_the_configured_models_row_and_literal_quotes():
    head, tail = indexed_window(PUMP_COLUMNS, 0), indexed_window(PUMP_TAIL, 1)
    reply = extract_pump_delivery_reply(ENGINE, PUMP_QUERY, [tail, head])
    assert "770±4 об/мин" in reply["text"] and "66 – 68 мм³/цикл" in reply["text"]
    assert "950" not in reply["text"] and "41–45" not in reply["text"]
    assert [source["quote"] for source in reply["evidence"]] == [PUMP_COLUMNS, PUMP_VALUES]
    assert reply["evidence"][1]["quoted_lines"] == [7, 10]
    complete = indexed_window(PUMP_COLUMNS + "\n" + PUMP_VALUES, 0)
    single = extract_pump_delivery_reply(ENGINE, PUMP_QUERY, [complete])
    assert single["text"] == reply["text"] and single["evidence"][0]["quote"] == complete["text"]


def test_delivery_table_rejects_incomplete_ambiguous_or_out_of_scope_columns():
    head, tail = indexed_window(PUMP_COLUMNS, 0), indexed_window(PUMP_TAIL, 1)
    for candidates in (
        [head], [head, indexed_window(PUMP_TAIL, 2)], [head, indexed_window(PUMP_TAIL, 1, pdf_page=93)],
        [head, indexed_window(PUMP_VALUES, 1)], [head, indexed_window(PUMP_TAIL, 1, section="Другая секция")],
        [head, indexed_window(PUMP_TAIL.replace("41–45\n", ""), 1)],
        [head, indexed_window(PUMP_TAIL + "\n57–60", 1)],
        [indexed_window(PUMP_COLUMNS.replace("ЗМЗ-5234.20", ENGINE), 0), tail],
        [indexed_window(PUMP_COLUMNS.replace("ЗМЗ-5234.10", "ЗМЗ-5234.90"), 0), tail],
        [indexed_window(PUMP_COLUMNS.replace("мм3", "мл"), 0), tail],
        [indexed_window(PUMP_COLUMNS.replace("номинальные подачи", "фактические подачи"), 0), tail],
    ):
        assert extract_pump_delivery_reply(ENGINE, PUMP_QUERY, candidates) is None
    assert extract_pump_delivery_reply(ENGINE, PUMP_QUERY.replace("таблице 9", "таблице 8"), [head, tail]) is None
    assert extract_pump_delivery_reply(ENGINE, PUMP_QUERY + " Какие показания фактически были на моём стенде?",
                                       [head, tail]) is None


def test_original_pump_delivery_table_extracts_its_unmodified_text_layer():
    manual = MANUALS["yamz-236-re"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires customer-provided manuals")
    with PdfDocument(path) as document, closing(document[37]) as pdf_page:
        lines = [line for line, _ in pdf_lines(pdf_page)]
    table = lines[:next(i for i, line in enumerate(lines) if upper_heading(line))]
    scope = {"manual_id": manual.id, "engine_scope": list(manual.engines), "pdf_page": 38,
             "source_sha256": sha256_file(path), "section": "Обслуживание топливного насоса"}
    windows = [indexed_window("\n".join(table[start:start + 24]), order, **scope)
               for order, start in enumerate(range(0, len(table), 18))]
    reply = extract_pump_delivery_reply(manual.engines[0], PUMP_QUERY.replace("таблице 9", "таблице 3"), windows)
    assert "1030±10 об/мин" in reply["text"] and "96 – 100 мм³/цикл" in reply["text"]
    assert len(reply["evidence"]) == 2
    assert all(item["quote"] in item["text"] for item in reply["evidence"])


STARTER_QUERY = "Каковы номинальное напряжение и мощность стартера 775.1234567-03 по таблице 4?"
STARTER_SPEC = (
    "Таблица 4\nХарактеристика стартера 446.7654321-02 775.1234567-03\n"
    "Номинальное напряжение, В 24\nНоминальная мощность, кВт 3,7 4,1"
)


def test_starter_lookup_uses_reviewed_shared_voltage_and_exact_power_column():
    hit = fragment("Основные технические данные\n" + STARTER_SPEC, table_shared_fields=["nominal_voltage"])
    answer = extract_starter_specs_reply(ENGINE, STARTER_QUERY, [hit])
    assert "24 В" in answer["text"] and "4,1 кВт" in answer["text"] and "3,7" not in answer["text"]
    assert answer["evidence"][0]["quote"] == STARTER_SPEC
    assert answer["evidence"][0]["quoted_lines"] == [2, 5]
    other = STARTER_QUERY.replace("775.1234567-03", "446.7654321-02")
    assert "3,7 кВт" in extract_starter_specs_reply(ENGINE, other, [hit])["text"]


def test_starter_lookup_does_not_assume_merged_cells_or_extend_partial_part_codes():
    assert extract_starter_specs_reply(ENGINE, STARTER_QUERY, [fragment(STARTER_SPEC)]) is None
    hit = fragment(STARTER_SPEC, table_shared_fields=["nominal_voltage"])
    for question in (
        STARTER_QUERY.replace("-03", ""), STARTER_QUERY.replace("-03", "-031"),
        STARTER_QUERY.replace("таблице 4", "таблице 5"), STARTER_QUERY + " Так ли на моей машине?",
    ):
        assert extract_starter_specs_reply(ENGINE, question, [hit]) is None
    only_power = "Какова номинальная мощность стартера 775.1234567-03 по таблице 4?"
    answer = extract_starter_specs_reply(ENGINE, only_power, [fragment(STARTER_SPEC)])
    assert "4,1 кВт" in answer["text"] and "24 В" not in answer["text"]
    per_model = fragment(STARTER_SPEC.replace("В 24", "В 12 24"))
    assert "24 В" in extract_starter_specs_reply(ENGINE, STARTER_QUERY, [per_model])["text"]


def test_original_starter_table_keeps_the_shortened_neighbor_heading_literal():
    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires customer-provided manuals")
    with PdfDocument(path) as document, closing(document[88]) as pdf_page:
        text = "\n".join(line for line, _ in list(pdf_lines(pdf_page))[3:8])
    hit = fragment(text, manual_id=manual.id, engine_scope=list(manual.engines), pdf_page=89,
                   source_sha256=sha256_file(path), table_shared_fields=["nominal_voltage"])
    question = STARTER_QUERY.replace("775.1234567-03", "405.3708000-01")
    answer = extract_starter_specs_reply("ЗМЗ-40905.10", question, [hit])
    assert "12 В" in answer["text"] and "1,9 кВт" in answer["text"] and "1,8" not in answer["text"]
    assert answer["evidence"][0]["quote"] in text
    other = question.replace("405.3708000-01", "5112.3708000")
    assert extract_starter_specs_reply("ЗМЗ-40905.10", other, [hit]) is None


RAIL_ENGINE = "ЗМЗ-40904.10"
RAIL_QUERY = "Какие две топливные рампы указаны в руководстве с форсунками Bosch 612.7654321-05?"
RAIL_OPTIONS = (
    "Топливная рампа.\nНа двигателях ЗМЗ-40904.10 могут применяться:\n"
    "– топливопровод распределительный с форсунками 601.12345671)\n"
    "(0 280 111 222) ф.«Bosch» (с форсунками 612.7654321-051) (EV 14 X) ф.«Bosch») (рис.38);\n"
    "– топливопровод распределительный с форсунками 621.1234567-011)\n"
    "(0 280 111 333) ООО «Мика-Мотор» (с форсунками 612.7654321-051) (EV 14 X) ф.«Bosch») (рис.39);\n"
    "– топливопровод распределительный с форсунками 651.1234567-02\n"
    "АО «Топсистема» (с форсунками 612.7654321-06 (EV 14 Y) ф.«Bosch») (рис.40)."
)
RAIL_NOTE = "1) Обозначение ПАО «ЗМЗ»"


def rail_window(text, source_id, **updates):
    manual_id = "zmz-4090-re-rk"
    return fragment(text, manual_id=manual_id, source_id=source_id,
                    source_sha256=reviewed_passages(manual_id)[0][1].digest,
                    **({"engine_scope": [RAIL_ENGINE], "pdf_page": 74} | updates))


def test_rail_catalogue_preserves_both_quotes_and_does_not_swap_part_roles_or_suffixes():
    rails = rail_window(RAIL_OPTIONS, "rails")
    note = rail_window(RAIL_NOTE, "note", engine_scope=[RAIL_ENGINE, "ЗМЗ-40905.10"])
    answer = extract_fuel_rail_catalogue_reply(RAIL_ENGINE, RAIL_QUERY, [note, rails])
    assert "Bosch — 601.1234567" in answer["text"]
    assert "Мика-Мотор — 621.1234567-01" in answer["text"]
    assert "12345671" not in answer["text"] and "1234567-011" not in answer["text"]
    assert "651.1234567-02" not in answer["text"] and "Bosch — 612.7654321" not in answer["text"]
    assert [item["quote"] for item in answer["evidence"]] == [RAIL_OPTIONS, RAIL_NOTE]
    assert answer["evidence"][1]["quoted_lines"] == [1, 1]
    assert extract_fuel_rail_catalogue_reply(RAIL_ENGINE, RAIL_QUERY.rstrip("?") + ".", [note, rails]) == answer


def test_rail_catalogue_rejects_unproved_markers_and_mixed_model_windows():
    rails = rail_window(RAIL_OPTIONS, "rails")
    note = rail_window(RAIL_NOTE, "note")
    mixed = RAIL_OPTIONS + "\n" + RAIL_OPTIONS.replace(RAIL_ENGINE, "ЗМЗ-40905.10")
    for candidates in (
        [rails], [rails, rail_window(RAIL_NOTE, "other_page", pdf_page=75)],
        [rails, rail_window("1) Требования к монтажу", "other_note")],
        [rails, note, rail_window("1) Обозначение ООО «Другой завод»", "conflicting_note")],
        [rail_window(mixed, "mixed"), note],
        [rail_window(RAIL_OPTIONS, "shared", engine_scope=[RAIL_ENGINE, "ЗМЗ-40905.10"]), note],
        [rail_window(RAIL_OPTIONS.replace("(0 280 111 222) ", ""), "no_alias"), note],
        [rail_window(RAIL_OPTIONS.replace("(EV 14 X) ф.«Bosch») (рис.38)", "(EV 14 X) ф.«Bosch» (рис.38)"),
                     "ambiguous_closing_parenthesis"), note],
        [rail_window(RAIL_OPTIONS.replace("12345671)", "12345672)"), "other_marker"), note],
    ):
        assert extract_fuel_rail_catalogue_reply(RAIL_ENGINE, RAIL_QUERY, candidates) is None
    for question in (
        RAIL_QUERY.replace("-05", "-051"), RAIL_QUERY.replace("Bosch ", "СОАТЭ "),
        RAIL_QUERY.replace("612.7654321-05", ""), RAIL_QUERY + " Что стоит на моей машине?",
    ):
        assert extract_fuel_rail_catalogue_reply(RAIL_ENGINE, question, [rails, note]) is None


def test_numbered_options_keep_the_conditions_and_skip_the_neighboring_range():
    header = "Зазор прокладок, установленных на торце приспособления, должен быть:"
    text = (f"{header}\n"
            "– для стальной прокладки 3 – от 0,25 до 0,32 мм;\n"
            "– для бронзовой прокладки 4 – от 0,40 до 0,54 мм.")
    question = "Где установить стальную прокладку позиции 3 и какой допустимый зазор?"
    reply = extract_norm_reply(ENGINE, question, [fragment(text)])
    assert "на торце приспособления" in reply["text"] and "0,25 до 0,32 мм" in reply["text"]
    assert "0,40" not in reply["text"] and reply["evidence"][0]["quote"] == text
    assert extract_norm_reply(ENGINE, question.replace("позиции 3", "позиции 4"), [fragment(text)]) is None
    assert extract_norm_reply(ENGINE, question + " При холодной обкатке?", [fragment(text)]) is None
    assert extract_norm_reply(ENGINE, "Какой фактический зазор стальной прокладки позиции 3?", [fragment(text)]) is None


@pytest.mark.parametrize(("manual_id", "page", "question", "quantity"), [
    ("zmz-5234-rk", 92, QUERY, "125,5 ± 0,025 мм"),
    ("yamz-536-re", 158, "Какова температура охлаждающей жидкости?", "80-100ºС"),
])
def test_extracts_uncatalogued_statements_from_original_pdfs(manual_id, page, question, quantity):
    manual = MANUALS[manual_id]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires customer-provided manuals")
    with PdfDocument(path) as document, closing(document[page - 1]) as pdf_page:
        hits, _ = page_fragments(manual, pdf_page, page, sha256_file(path))
    reply = extract_norm_reply(manual.engines[0], question, hits)
    source, = reply["evidence"]
    assert quantity in source["quote"] and source["quote"] in source["text"]
    assert source["quality"] == "text_layer" and not source["verified"]
