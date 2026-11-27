import os
from contextlib import closing
from pathlib import Path

import pytest

from app.agent.evidence import press_fit_conflict_reply
from app.knowledge.catalog import MANUALS, applicable_engines
from app.knowledge.ingest import PdfDocument, page_fragments, pdf_lines, sha256_file
from app.knowledge.retrieve import rank
from app.knowledge.scope_regions import ZMZ_DIGEST, scoped_procedures, shared_procedures, shared_table_fields


def test_shared_review_is_bound_to_pdf_text_layout_and_exact_edition():
    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    assert sha256_file(path) == ZMZ_DIGEST
    with PdfDocument(path) as document:
        for index in (47, *range(89, 98), 124, 126, 127, *range(146, 152), *range(153, 158), 180, 181):
            with closing(document[index]) as page:
                lines = list(pdf_lines(page))
            ranges = shared_procedures(manual, index + 1, ZMZ_DIGEST, lines)
            assert ranges
            assert not shared_procedures(manual, index + 1, "other-revision", lines)
            assert not shared_procedures(manual, index + 1, ZMZ_DIGEST, lines[1:])
            assert not shared_procedures(MANUALS["yamz-536-re"], index + 1, ZMZ_DIGEST, lines)


def test_piston_and_ring_descriptions_keep_common_scope_without_part_variants():
    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    with PdfDocument(path) as document, closing(document[32]) as piston, closing(document[33]) as rings:
        piston_hits, _ = page_fragments(manual, piston, 33, ZMZ_DIGEST)
        ring_hits, _ = page_fragments(manual, rings, 34, ZMZ_DIGEST)
        assert not shared_procedures(manual, 33, ZMZ_DIGEST, list(pdf_lines(piston))[1:])
    coating = next(hit for hit in piston_hits if "графитовое покрытие" in hit["text"])
    assert all(term in coating["text"] for term in ("микрорельеф", "улучшения приработки", "снижения потерь на трение"))
    assert all(hit["engine_scope"] == list(manual.engines) and not hit["verified"] for hit in piston_hits + ring_hits)
    combined = "\n".join(hit["text"] for hit in piston_hits + ring_hits)
    assert "406.1004045-01" not in combined and "40524.1004020-12" not in combined
    assert "маркировкой «ВЕРХ»" in ring_hits[0]["text"]
    query = "Зачем на юбке поршня сделаны покрытие и микрорельеф?"
    for engine in manual.engines:
        assert coating in rank(piston_hits + ring_hits, engine, query)


def test_common_cooling_regions_keep_complete_flow_conditions_without_drive_variants():
    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    by_page = {}
    with PdfDocument(path) as document:
        for number in (58, 59, 60, 61, 62, 63):
            with closing(document[number - 1]) as page:
                rows = list(pdf_lines(page))
                if number in (60, 63):
                    assert not shared_procedures(manual, number, ZMZ_DIGEST, rows)
                    continue
                assert not shared_procedures(manual, number, ZMZ_DIGEST, rows[1:])
                hits, _ = page_fragments(manual, page, number, ZMZ_DIGEST)
                assert hits and all(hit["engine_scope"] == list(manual.engines) and not hit["verified"] for hit in hits)
                by_page[number] = hits
    thermostat = next(hit for hit in by_page[61] if "На холодном двигателе" in hit["text"])
    flow = " ".join(thermostat["text"].split())
    assert "основной клапан 2 термостата закрыт" in flow
    assert "через открытый перепускной клапан 4 термостата в водяной насос по малому кругу, минуя радиатор" in flow
    assert "начинает открываться" in flow and "перепускной клапан при этом закрыт" in flow
    assert "через радиатор по большому кругу" in flow
    assert any("штриховыми линиями показаны детали, устанавливаемые на автомобиле" in hit["text"]
               for hit in by_page[58])
    assert all("Опора вентилятора" not in hit["text"] for hit in by_page[62])
    all_hits = [hit for hits in by_page.values() for hit in hits]
    query = "Куда идёт охлаждающая жидкость на холодном двигателе и какие клапаны термостата открыты или закрыты?"
    for engine in manual.engines:
        assert rank(all_hits, engine, query)[0] == thermostat


def test_press_fit_figure_keeps_the_dimensions_and_their_seal_codes_together():
    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    with PdfDocument(path) as document, closing(document[149]) as pump:
        hits, _ = page_fragments(manual, pump, 150, ZMZ_DIGEST)
    figure = next(hit for hit in hits if "Размер А:" in hit["text"])
    assert figure["text"].startswith("Рис.115. Запрессовка уплотнения\nводяного насоса\nРазмер А:")
    assert "10,6 мм – для уплотнения 40522.1307020" in figure["text"]
    assert "11,2 мм – для уплотнения 409051.1307020-01" in figure["text"]
    assert "10,8 мм - для уплотнения 409051.1307020-02" in figure["text"]
    assert "Рис.116" not in figure["text"] and figure["engine_scope"] == list(manual.engines)


def test_crankshaft_press_fit_flags_conflicting_kelvin_ranges_from_both_pages():
    manual = MANUALS["yamz-236-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    digest = sha256_file(path)
    with PdfDocument(path) as document:
        hits = []
        for number in (100, 225):
            with closing(document[number - 1]) as page:
                hits += page_fragments(manual, page, number, digest)[0]
    question = "До какой температуры нагревают шестерню и противовес перед напрессовкой и как стопорят гайку?"
    reply = press_fit_conflict_reply("ЯМЗ-236М2", question, hits)
    assert [source["pdf_page"] for source in reply["evidence"]] == [100, 225]
    assert "408 до 458 К" in reply["evidence"][0]["quote"]
    assert "378 до 428 К" in reply["evidence"][1]["quote"]
    assert all(term in reply["text"] for term in ("135–185 °C", "расходятся", "замковой шайбы"))
    assert press_fit_conflict_reply("ЯМЗ-536", question, hits) is None
    assert press_fit_conflict_reply("ЯМЗ-236М2", "До какой температуры нагревают ступицу шестерни?", hits) is None


def test_common_assembly_regions_preserve_original_conditions_and_page_boundaries():
    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    texts = {}
    with PdfDocument(path) as document:
        for number in range(161, 169):
            with closing(document[number - 1]) as page:
                hits, _ = page_fragments(manual, page, number, ZMZ_DIGEST)
                assert not shared_procedures(manual, number, ZMZ_DIGEST, list(pdf_lines(page))[1:])
            assert hits and all(hit["engine_scope"] == list(manual.engines) and not hit["verified"] for hit in hits)
            texts[number] = [hit["text"] for hit in hits]
    assert any("поверхность очистить и обезжирить" in text for text in texts[161])
    assert all("растворы:" not in text for text in texts[161])
    assert any("уплотнителей свечных колодцев" in text and "при обеспечении герметичности" in text
               for text in texts[162])
    assert any("Полиамидные полушайбы" in text and "только в передние" in text for text in texts[164])
    assert any("0,06…0,27 мм" in text and "более 0,36 мм, заменить коленчатый вал" in text for text in texts[166])
    assert all("7853-4357" not in text for text in texts[167])
    assert all("7820-4733" not in text for text in texts[168])
    assert any("70,6... 78,4 Н·м" in text and "только одну затяжку" in text for text in texts[168])
    assert any("к наружному кольцу" in text and "за внутреннее кольцо" in text for text in texts[168])


def test_fuel_rails_and_shared_designation_footnote_keep_distinct_scopes():
    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    with PdfDocument(path) as document, closing(document[73]) as page:
        lines = list(pdf_lines(page))
    first, second = scoped_procedures(manual, 74, ZMZ_DIGEST, lines)
    assert first[1] == lines[:8] and first[2] == ["ЗМЗ-40904.10"]
    assert second[1] == lines[8:21] and second[2] == ["ЗМЗ-40905.10"]
    first_text = "\n".join(line for line, _ in first[1])
    second_text = "\n".join(line for line, _ in second[1])
    assert "40904.11000101)" in first_text and "409050.1100020-10" in first_text
    assert "40905.1100010" not in first_text and "409050.1100020-10" not in second_text
    footnote, = shared_procedures(manual, 74, ZMZ_DIGEST, lines)
    assert footnote[1][0][0] == "1) Обозначение ПАО «ЗМЗ»"
    assert not scoped_procedures(manual, 74, "other revision", lines)
    assert not scoped_procedures(manual, 74, ZMZ_DIGEST, lines[1:])


def test_starter_region_preserves_power_columns_and_reviewed_voltage_cell():
    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    with PdfDocument(path) as document, closing(document[88]) as page:
        lines = list(pdf_lines(page))
    (title, rows, condition), = shared_procedures(manual, 89, ZMZ_DIGEST, lines)
    assert rows == lines[3:8] and not condition
    assert rows[-3][0].endswith("405.3708000-01 5112.370800")
    assert rows[-2][0].endswith("В 12") and rows[-1][0].endswith("кВт 1,9 1,8")
    assert shared_table_fields(manual, 89, ZMZ_DIGEST, title) == ["nominal_voltage"]
    assert not shared_table_fields(manual, 89, "other revision", title)
    assert not shared_table_fields(manual, 89, ZMZ_DIGEST, "Длительность непрерывного включения стартера")


def test_oil_warning_sensor_location_is_indexed_with_its_full_fitment_condition():
    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    with PdfDocument(path) as document, closing(document[88]) as gauge_page, closing(document[89]) as warning_page:
        gauge, state = page_fragments(manual, gauge_page, 89, ZMZ_DIGEST)
        warning, _ = page_fragments(manual, warning_page, 90, ZMZ_DIGEST, state["section"])
        gauge_text = "\n".join(line for line, _ in pdf_lines(gauge_page))
        source_line = list(pdf_lines(warning_page))[1][0]
    source, = warning
    assert source["engine_scope"] == list(manual.engines)
    assert source["conditional_engine_scope"] == ["ЗМЗ-40905.10"]
    assert source["text"] == source_line
    assert "все двигатели ЗМЗ-40904.10 и часть двигателей ЗМЗ-40905.10" in source["text"]
    assert "6002.3829" in source["text"] and "в масляный канал головки цилиндров" in source["text"]
    assert source["quality"] == "text_layer" and not source["verified"] and "answer_text" not in source
    assert "23.3829010" in gauge_text and "23.3829010" not in source["text"]
    assert all("conditional_engine_scope" not in hit for hit in gauge)
    question = "Что указано про применение и место установки датчика аварийного давления масла 6002.3829?"
    for engine in manual.engines:
        assert source in rank([*gauge, *warning], engine, question)
    assert not rank([*gauge, *warning], "ЯМЗ-236М2", question)


def test_common_chain_tensioner_installation_has_both_scopes_but_part_selection_does_not():
    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    with PdfDocument(path) as document, closing(document[47]) as procedure, closing(document[45]) as variants:
        hits, _ = page_fragments(manual, procedure, 48, ZMZ_DIGEST)
        part_hits, _ = page_fragments(manual, variants, 46, ZMZ_DIGEST)
    source, = (hit for hit in hits if hit["engine_scope"] == list(manual.engines))
    assert source["quality"] == "text_layer" and not source["verified"]
    assert "Перед установкой гидронатяжителя" in source["text"]
    assert "болтов крышки гидронатяжителя" in source["text"]
    assert "аналогичны гидронатяжителям вышеописанной конструкции" in source["text"]
    assert "Рис.38" not in source["text"]
    assert not any(set(hit["engine_scope"]) == set(manual.engines) for hit in part_hits)


def test_common_zmz_operations_and_repairs_are_searchable_with_original_conditions():
    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    fragments = []
    section = ""
    with PdfDocument(path) as document:
        for number in range(1, len(document) + 1):
            with closing(document[number - 1]) as page:
                hits, status = page_fragments(manual, page, number, ZMZ_DIGEST, section)
            section = status["section"]
            fragments.extend(hits)
    requests = (
        (92, "Через сколько можно повторить попытку запуска двигателя?", "не ранее чем через 1 минуту"),
        (127, "Что делать с изношенными коренными и шатунными шейками коленчатого вала?", "0,01 мм"),
        (148, "Как проверить осевое перемещение подшипника водяного насоса?", "0,13 мм при нагрузке 5 кгс"),
        (152, "Как проверить полный ход основного клапана термостата шаблоном?", "шаблоном 6,8 мм"),
        (157, "Как проверить усилие пружины редукционного клапана масляного насоса?", "45 ± 2,94 Н"),
    )
    for engine in manual.engines:
        for page, question, condition in requests:
            assert any(hit["pdf_page"] == page and condition in hit["text"]
                       for hit in rank(fragments, engine, question)), (engine, question)
    source = {page: "\n".join(hit["text"] for hit in fragments if hit["pdf_page"] == page)
              for page in (125, 128, 147, 150, 154, 158)}
    assert "Диаметр отверстия шатуна" not in source[125]
    assert "Федерал-Могул" not in source[128] and "Осевой зазор коленчатого вала" in source[128]
    assert "прикладывать ударное усилие" not in source[147]
    assert "Запрессовка уплотнения" in source[150] and "для уплотнения 409051.1307020-02" in source[150]
    assert "термоклапана" not in source[154] and "Система вентиляции" not in source[158]
    sensor = "Где размещён датчик абсолютного давления и температуры воздуха во впускном коллекторе?"
    assert any(hit["pdf_page"] == 80 for hit in rank(fragments, "ЗМЗ-40905.10", sensor))
    assert not any(hit["pdf_page"] == 80 for hit in rank(fragments, "ЗМЗ-40904.10", sensor))


def test_mixed_service_page_keeps_configuration_specific_work_outside_shared_windows():
    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    with PdfDocument(path) as document:
        for page_no in (97, 98, 99):
            with closing(document[page_no - 1]) as page:
                hits, _ = page_fragments(manual, page, page_no, ZMZ_DIGEST)
            shared = [h for h in hits if set(h["engine_scope"]) == set(manual.engines)]
            if page_no == 99:
                assert not shared
            else:
                assert shared and all(h["quality"] == "text_layer" and not h["verified"] for h in shared)
                text = " ".join(h["text"] for h in shared)
                assert "40904.1000400" not in text and "с двумя ремнями" not in text
    assert applicable_engines(manual, "Применяется только на ЗМЗ-40905.10.") == ["ЗМЗ-40905.10"]
    assert applicable_engines(manual, "Проверить посадку детали.", 101) == []


def test_shared_camshaft_assembly_region_is_raw_and_applies_to_both_variants():
    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    with PdfDocument(path) as document, closing(document[180]) as page:
        hits, _ = page_fragments(manual, page, 181, ZMZ_DIGEST, "РЕМОНТ ДВИГАТЕЛЯ")
    source, = hits
    assert source["engine_scope"] == list(manual.engines) and source["quality"] == "text_layer"
    assert not source["verified"] and "answer_text" not in source
    assert "во фланце переднего конца вала" in source["text"]


def test_generator_procedure_excludes_starter_catalogue_on_the_same_page():
    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    with PdfDocument(path) as document, closing(document[87]) as page:
        hits, _ = page_fragments(manual, page, 88, ZMZ_DIGEST)
    source, = (hit for hit in hits if "работоспособность генератора проверить на стенде" in hit["text"])
    assert source["engine_scope"] == list(manual.engines)
    assert "сигнализатор не горит" in source["text"] and "Стартер" not in source["text"]


def test_numbering_format_keeps_date_and_does_not_mix_vds_with_vis():
    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    with PdfDocument(path) as document, closing(document[22]) as page:
        hits, _ = page_fragments(manual, page, 23, ZMZ_DIGEST)
    source, = (hit for hit in hits if "VDS" in hit["section"])
    assert source["engine_scope"] == list(manual.engines)
    assert "3 июня 2019 года" in source["text"] and "VDS" in source["text"] and "VIS" not in source["text"]


def test_extraction_keeps_superscript_in_an_actual_pressure_unit():
    manual = MANUALS["yamz-236-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    with PdfDocument(path) as document, closing(document[231]) as page:
        hits, _ = page_fragments(manual, page, 232, sha256_file(path))
    assert any("кгс /см²" in hit["text"] and "Пропуск воздуха не допускается" in hit["text"] for hit in hits)


def test_reviewed_short_warnings_keep_material_and_part_from_the_same_operation():
    manual = MANUALS["yamz-536-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    with PdfDocument(path) as document, closing(document[297]) as page:
        sources, _ = page_fragments(manual, page, 298, sha256_file(path))
    proof, = (source for source in sources if source["verified"])
    assert proof["quoted_lines"] == [3, 5]
    assert "Анагерм-100" in proof["text"] and "Кольцо (3) одноразового использования" in proof["text"]


def test_visual_transcription_is_bound_to_the_exact_clutch_passage():
    manual = MANUALS["yamz-236-re"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    with PdfDocument(path) as document, closing(document[57]) as page:
        sources, _ = page_fragments(manual, page, 58, sha256_file(path))
    proof, = (source for source in sources if source["verified"])
    assert proof["quoted_lines"] == [17, 20] and proof["quality"] == "image_verified"
    assert "пружин, сцепление" in proof["text"] and "стороны нажимного диска" in proof["text"]
    assert "не взаимозаменяемы" not in proof["text"]


def test_short_numeric_column_is_indexed_together_with_its_models_and_units():
    manual = MANUALS["yamz-236-re"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    with PdfDocument(path) as document, closing(document[37]) as page:
        hits, _ = page_fragments(manual, page, 38, sha256_file(path))
    source, = (hit for hit in hits if "Величина подачи" in hit["text"])
    assert source["engine_scope"] == list(manual.engines)
    assert "1030±10" in source["text"] and "96 – 100" in source["text"] and "/цикл" in source["text"]
    assert "УСТАНОВКА ТОПЛИВНОГО" not in source["text"]


def test_general_section_breaks_inherited_table_scope_but_not_explicit_variant_scope():
    manual = MANUALS["yamz-236-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    digest = sha256_file(path)
    with PdfDocument(path) as document, closing(document[30]) as chapter, closing(document[32]) as next_page:
        _, state = page_fragments(manual, chapter, 31, digest, "ЯМЗ-238 ЯМЗ-238 ЯМЗ-238")
        hits, _ = page_fragments(manual, next_page, 33, digest, state["section"])
        wrong, _ = page_fragments(manual, chapter, 31, digest, "РАБОТЫ ТОЛЬКО ДЛЯ ЯМЗ-238")
    assert state["section"].startswith("2.7 Общие технические требования")
    assert hits and all(h["engine_scope"] == ["ЯМЗ-236М2"] for h in hits)
    assert not wrong
