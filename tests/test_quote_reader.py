from app.agent.quote_reader import (
    GroundedAnswer, Selection, compare_measured_difference, ground_answer, render_selection, source_excerpt,
)


def test_measured_difference_cannot_invert_the_manual_limit():
    quote = "Разница в длине двух деталей допускается не более 2 мм."
    question = "Разница длин получилась 3 мм. Можно ли установить?"
    assert "превышает" in compare_measured_difference(question, quote)
    assert compare_measured_difference(question.replace("мм", "см"), quote) is None
    assert compare_measured_difference(question.replace("3 мм", "2 мм"), quote) is None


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
