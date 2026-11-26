import os
from contextlib import closing
from pathlib import Path

import pytest

from app.knowledge.catalog import MANUALS, reviewed_passages
from app.knowledge.ingest import PdfDocument, page_fragments, sha256_file
from app.knowledge.procedure import procedure_reply


ENGINE = "ЯМЗ-536"
Q = "Чем проверить исправность генератора?"
STEP = "Проверить исправность генератора\nпо амперметру."


def hit(text, **updates):
    return {"manual_id": "yamz-536-re", "source_id": "ex", "section": "Обслуживание",
            "quality": "text_layer", "engine_scope": [ENGINE], "pdf_page": 161,
            "source_sha256": reviewed_passages("yamz-536-re")[0][1].digest, "text": text} | updates


def test_one_complete_step_preserves_literal_lines_and_method():
    result = procedure_reply(ENGINE, Q, [hit("Очистить двигатель. " + STEP)])
    source, = result["evidence"]
    assert source["quote"] == STEP and source["quoted_lines"] == [1, 2]
    assert STEP in result["text"]


@pytest.mark.parametrize("question", [
    "На моей машине чем проверить исправность генератора?",
    "При подозрении на неисправность чем проверить исправность генератора?",
    "Чем проверить исправность аккумулятора?", "Чем проверить исправность генератора на холостом ходу?",
    "Чем проверить и как заменить генератор?",
])
def test_state_or_additional_question_requires_evidence(question):
    assert procedure_reply(ENGINE, question, [hit(STEP)]) is None


def test_partial_stale_conditional_and_conflicting_steps_abstain():
    for items in (
        [hit(STEP.rstrip("."))], [hit(STEP, source_sha256="f" * 64)],
        [hit("Если двигатель остановился:\n" + STEP)], [hit(STEP, section="Холодная обкатка")],
        [hit(STEP), hit(STEP.replace("амперметру", "вольтметру"))],
    ):
        assert procedure_reply(ENGINE, Q, items) is None
    waiting = "Для проверки уровня масла необходимо подождать не менее 10 минут."
    assert procedure_reply(ENGINE, "Чем проверить уровень масла?", [hit(waiting)]) is None


def test_flattened_columns_and_partial_lists_cannot_support_steps():
    question = "Каков порядок затяжки шатунных болтов?"
    table = "Порядок затяжки шатунных болтов\nМомент Н·м\nУгол поворота\n40 90°\n70 115°"
    partial = "Шатунные болты затягивать в три приема:\n• 1 прием – завернуть оба болта от руки до упора;"
    assert procedure_reply(ENGINE, question, [hit(table), hit(partial)]) is None


@pytest.mark.parametrize(("manual_id", "page", "question", "phrase"), [
    ("yamz-536-re", 161, Q, "по амперметру"),
    ("zmz-5234-rk", 21, "Чем проверить зазор между коромыслом и стержнем клапана?", "с помощью щупа"),
    ("yamz-536-re", 99, "Каков порядок затяжки шатунных болтов?", "• 3 прием – довернуть болты"),
    ("zmz-5234-rk", 28, "Каков порядок проверки уровня масла?", "до упора;"),
])
def test_live_pdf_steps(manual_id, page, question, phrase):
    manual = MANUALS[manual_id]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires customer-provided manuals")
    with PdfDocument(path) as document, closing(document[page - 1]) as pdf_page:
        hits, _ = page_fragments(manual, pdf_page, page, sha256_file(path))
    source, = procedure_reply(manual.engines[0], question, hits)["evidence"]
    assert phrase in source["quote"] and source["quote"] in source["text"]
    if page == 99:
        assert source["quote"].startswith("Затяжку болтов начинать")
        clipped = source["quote"].split(";\n• 3 прием")[0] + "."
        assert procedure_reply(manual.engines[0], question, [source | {"text": clipped}]) is None
