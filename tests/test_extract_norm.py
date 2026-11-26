import os
from contextlib import closing
from pathlib import Path

import pytest

from app.knowledge.catalog import MANUALS, reviewed_passages
from app.knowledge.extract_norm import extract_norm_reply
from app.knowledge.ingest import PdfDocument, page_fragments, sha256_file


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
