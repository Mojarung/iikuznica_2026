from app.knowledge.retrieve import Knowledge, prioritize_pages


def window(source, page, text, *, top=0.1, bottom=0.8, section="Контроль узла", **changes):
    return {"manual_id": "manual", "source_id": source, "pdf_page": page, "source_sha256": "rev",
            "quality": "text_layer", "engine_scope": ["A-01"], "section": section, "text": text,
            "bbox": [0.1, top, 0.9, bottom]} | changes


def local_search(rows):
    db = Knowledge.__new__(Knowledge)
    db.local = True
    db._local_corpus = lambda: rows
    return db


def test_requested_full_part_number_outranks_similar_numbers():
    different = window("different", 4, "Стартер 301.0112233-02. Номинальная мощность.")
    match = window("match", 5, "Стартер 301.0112233–01. Номинальная мощность.")
    question = "Какая номинальная мощность стартера 301.0112233-01?"
    assert prioritize_pages([different, match], question, question, 1) == [match]


def test_reader_recovers_both_sides_of_page_break_with_exact_source_ids():
    start = window("start", 10, "При проверке узла различают два состо-")
    end = window("end", 11, "яния. Измерение выполняют дважды.", bottom=0.3)
    other_section = window("unrelated", 11, "измерение выполняют трижды.", top=0.4, section="Контроль трубы")
    foreign = window("foreign", 11, "допускается иное значение.", engine_scope=["A-02"])
    obsolete = window("old", 11, "следует попробовать прошлый метод.", source_sha256="previous")
    db = local_search([foreign, obsolete, end, start, other_section])
    for anchor in (start, end):
        result = db.reader_passages("demo", "A-01", [anchor], "Как сверить показатели?")
        assert {row["source_id"]: row["text"] for row in result} == {"start": start["text"], "end": end["text"]}


def test_reader_keeps_overlap_and_avoids_crossing_a_finished_sentence_or_heading():
    head = window("head", 8, "Первый этап.\nИзмерьте диаметр.\nЗатем при помощи", bottom=0.7)
    tail = window("tail", 8, "Измерьте диаметр.\nЗатем при помощи\nщупа проверьте посадку.", top=0.6)
    unconnected = window("unconnected", 9, "следующая инструкция.")
    db = local_search([head, tail, unconnected])
    assert db.reader_passages("demo", "A-01", [head, head], "Что следует сделать?") == [head, tail]
    assert db.reader_passages("demo", "A-01", [tail], "Что следует сделать?") == [tail, head]

    next_topic = window("new", 11, "в разборке корпуса.", section="Другая операция")
    broken = window("broken", 10, "Дальнейшая последовательность заключается")
    assert local_search([next_topic, broken]).reader_passages("demo", "A-01", [broken], "Почему?") == [broken]


def test_context_budget_reserves_room_for_continuation_of_top_ranked_hit():
    first = window("first", 2, "Показание снимают в два эта-")
    continuation = window("second", 3, "па. Далее проверяют повторяемость.")
    others = [window(str(i), i, "Законченный абзац.") for i in range(20, 28)]
    db = local_search([*others, first, continuation])
    result = db.reader_passages("demo", "A-01", [first, *others], "Как снять показание?", limit=4)
    assert len(result) == 4
    assert result[0] == first and continuation in result


def test_qdrant_reader_uses_current_fleet_version_and_exact_window_scope():
    from uuid import uuid4

    from qdrant_client import QdrantClient, models

    db = Knowledge.__new__(Knowledge)
    db.local = False
    db._version = lambda fleet, engine: "current" if fleet == "allowed" and engine == "A-01" else None
    db.client = QdrantClient(":memory:")
    db.client.create_collection("manuals_current", vectors_config=models.VectorParams(size=1, distance=models.Distance.COSINE))
    anchor = window(str(uuid4()), 3, "Проверку проводят в два эта-")
    end = window(str(uuid4()), 4, "па. Затем закройте корпус.")
    wrong = window(str(uuid4()), 4, "па с другой настройкой.", engine_scope=["A-02"])
    old = window(str(uuid4()), 4, "па по старой процедуре.", source_sha256="other")
    try:
        db.client.upsert("manuals_current", [models.PointStruct(id=hit["source_id"], vector=[1.0], payload=hit)
                                             for hit in (old, wrong, end, anchor)])
        assert db.reader_passages("allowed", "A-01", [anchor], "Как проверить?") == [anchor, end]
        assert db.reader_passages("other", "A-01", [anchor], "Как проверить?") == []
    finally:
        db.client.close()


def test_reader_budget_keeps_same_page_evidence_and_continuation_with_extra_input_windows():
    head = window("first", 10, "Обслуживание узла требует регули-")
    cross = window("next", 11, "ровки. После этого выполняют проверку.")
    extra = window("companion", 10, "При регулировке используют шаблон для узла.", section="Порядок измерения")
    anchors = [head, *[window(str(i), i, "Отдельный пример.") for i in range(20, 27)]]
    db = local_search([*anchors, extra, cross])
    result = db.reader_passages("demo", "A-01", [*anchors, extra], "Как выполнить регулировку узла?", limit=5)
    assert head in result and extra in result and cross in result


def test_layout_line_breaks_reconstruct_search_terms_without_touching_source():
    from app.knowledge.retrieve import lexical_terms

    assert lexical_terms("произвести регули-\nровку") == lexical_terms("произвести регулировку")


def test_search_terms_match_workshop_abbreviations_to_formal_shaft_names():
    from app.knowledge.retrieve import lexical_terms

    assert lexical_terms("распредвалами") == lexical_terms("распределительными валами")
    assert lexical_terms("коленвала") == lexical_terms("коленчатого вала")


def test_search_can_keep_technical_abbreviations_and_append_one_definition_per_concept():
    from app.knowledge.retrieve import expand_manual_abbreviations

    question = "ОЖ, EGR/РОГ и ТНВД: что указано для ЯМЗ-536?"
    assert expand_manual_abbreviations(question).splitlines() == [
        question,
        "охлаждающая жидкость; рециркуляция отработавших газов; топливный насос высокого давления",
    ]
    unchanged = "Ожидание настройки Системы-123, датчик ТКР123."
    assert expand_manual_abbreviations(unchanged) == unchanged


def test_local_search_applies_the_selected_manual_scope_before_ranking():
    engine = "ЯМЗ-536"
    evidence = dict(text="Зазор клапанов регулируют на холодном двигателе.", engine_scope=[engine])
    usage = window("usage", 10, manual_id="yamz-536-re", **evidence)
    repair = window("repair", 15, manual_id="yamz-536-rk", **evidence)
    db = local_search([usage, repair])
    db._expand = lambda question: question
    assert db.search("demo", engine, "Какой зазор клапанов?", manual_ids=["yamz-536-rk"]) == [repair]
    assert db.search("demo", engine, "Какой зазор клапанов по РЭ?", manual_ids=["yamz-536-rk"]) == []


def test_requested_manual_type_and_table_row_beat_repeated_topic_in_another_document():
    from app.knowledge.retrieve import rank, requested_manuals

    engine = "ЯМЗ-536"
    operating = window("op", 5, "Ширина опорной втулки приведена ниже. " * 3, manual_id="yamz-536-re",
                       engine_scope=[engine])
    repair = window("procedure", 163, "Измерьте опорную втулку и осмотрите опорную втулку.",
                    manual_id="yamz-536-rk", engine_scope=[engine])
    table = window("spec", 34, "Показатели  Модель\nОпорная втулка  Бронзовая", manual_id="yamz-536-rk",
                   engine_scope=[engine])
    source = [operating, repair, table]
    ask = "Как описана опорная втулка в технической характеристике в ремонтном руководстве?"
    assert rank(source, engine, ask)[0] == table
    assert operating not in rank(source, engine, ask)
    assert rank(source, engine, "Что сказано про опорную втулку в РЭ?") == [operating]
    assert rank([operating], engine, "Опорная втулка в РК?") == []
    assert requested_manuals("Нужен порядок ремонта опорной втулки") is None
    assert "zmz-4090-re-rk" in requested_manuals("В руководстве по ремонту")
    assert "zmz-4090-re-rk" in requested_manuals("В руководстве по эксплуатации")
def test_read_unique_textual_specification_without_guessing_adjacent_cells():
    from app.knowledge.retrieve import descriptive_table_answer

    question = "Как устроен воздушный фильтр согласно технической характеристике?"
    hit = {"engine_scope": ["двигатель"], "quality": "text_layer", "section": "Техническая характеристика",
           "text": "Наименование показателя\nВоздушный фильтр Сухой, двухступенчатый\nДавление"}
    result = descriptive_table_answer("двигатель", question, [hit])
    assert result["evidence"][0]["quote"] == "Воздушный фильтр Сухой, двухступенчатый"
    other = hit | {"text": hit["text"].replace("Сухой, двухступенчатый", "Масляный")}
    assert descriptive_table_answer("двигатель", question, [hit, other]) is None
    assert descriptive_table_answer("двигатель", question.replace("Как устроен", "Какое давление даёт"), [hit]) is None


def test_ordered_component_name_breaks_ties_between_similar_procedures():
    from app.knowledge.retrieve import phrase_score, prioritize_pages

    common = {"manual_id": "manual", "section": "", "source_id": "id", "engine_scope": ["ТЕСТ"]}
    wrong = common | {"pdf_page": 1, "text": "Очистить крышку. Проверить обратный клапан напорной магистрали."}
    right = common | {"pdf_page": 2, "text": "Обслуживание клапана перепускной магистрали."}
    question = "Чем промыть клапан перепускной магистрали и куда поставить кольцо?"
    assert phrase_score(question, right["text"]) == 3
    assert prioritize_pages([wrong, right], question, question, 2) == [right, wrong]
    assert prioritize_pages([wrong, right], question, question, 1) == [wrong]




def test_exact_catalogue_reference_is_sufficient_without_generic_question_words():
    from app.knowledge.retrieve import rank

    engine = "ЯМЗ-536"
    hit = window("target", 12, "Втулка 531.3141592–02.", engine_scope=[engine])
    wrong = window("near", 13, "Втулка 531.3141592–01.", engine_scope=[engine])
    question = "Где найти обозначение 531.3141592-02?"
    assert rank([wrong, hit], engine, question)[0] == hit
    assert rank([wrong], engine, "Где найти обозначение 314.2718281?") == []
    assert rank([hit], "Чужой двигатель", question) == []
