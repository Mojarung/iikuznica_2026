from app.agent.quote_reader import Selection, render_selection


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
