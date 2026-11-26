import os
from contextlib import closing
from pathlib import Path

import pytest


def test_scope_never_infers_shared_applicability_from_an_ambiguous_fragment():
    from app.knowledge.catalog import MANUALS, applicable_engines

    combined = MANUALS["zmz-4090-re-rk"]
    assert applicable_engines(combined, "Для двигателя ЗМЗ-40904.10 используется") == ["ЗМЗ-40904.10"]
    assert applicable_engines(combined, "Для двигателя ЗМЗ-40905.10 используется") == ["ЗМЗ-40905.10"]
    assert applicable_engines(combined, "ЗМЗ-40904.10 и ЗМЗ-40905.10\nразмер 105 мм") == []
    assert applicable_engines(combined, "размер 105 мм") == []
    assert applicable_engines(combined, "Проверки для обоих двигателей") == list(combined.engines)


def test_sparse_search_keeps_numbers_and_russian_inflections():
    from app.knowledge.retrieve import lexical_terms, sparse

    assert "0.35" in lexical_terms("Зазор 0,35 мм в клапанах")
    assert set(lexical_terms("Зазора клапанного механизма")) & set(lexical_terms("зазор"))
    assert sparse("зазор 0,35 мм") == sparse("Зазор 0.35 мм")


def test_evidence_ranking_filters_before_both_hybrid_branches():
    from app.knowledge.retrieve import rank

    def fragment(id_, doc, page, engine, text):
        return dict(source_id=id_, manual_id=doc, pdf_page=page, engine_scope=[engine], text=text,
                    section="Регулировка двигателя")

    wrong = fragment("wrong", "wrong", 1, "ЯМЗ-536", "тепловой зазор клапанов")
    right = fragment("right", "right", 31, "ЯМЗ-236М2", "тепловой зазор клапанов")
    distractor = fragment("other", "right", 30, "ЯМЗ-236М2", "проверка аккумулятора")
    assert [item["source_id"] for item in rank([wrong, right, distractor], "ЯМЗ-236М2", "зазор клапана")] == ["right"]


@pytest.mark.parametrize(("manual_id", "page", "number"), [
    ("yamz-236-re", 31, "0,25"),
    ("yamz-536-re", 173, "0,30"),
])
def test_verified_clearance_pages_preserve_numbers_and_coordinates(manual_id, page, number):
    from app.knowledge.catalog import MANUALS
    from app.knowledge.ingest import PdfDocument, page_fragments, sha256_file

    folder = Path(os.getenv("MANUALS_PATH", "materials"))
    path = folder / MANUALS[manual_id].filename
    if not path.exists():
        pytest.skip("requires customer-provided manuals")
    with PdfDocument(path) as document, closing(document[page - 1]) as pdf_page:
        fragments, _ = page_fragments(MANUALS[manual_id], pdf_page, page, sha256_file(path))
    verified = [item for item in fragments if number in item["text"] and item["verified"]]
    assert all(item["fault_code"] == "F01" and item["answer_text"] for item in verified)
    boxes = [item["bbox"] for item in verified]
    assert boxes
    for left, top, right, bottom in boxes:
        assert 0 <= left < right <= 1
        assert 0 <= top < bottom <= 1
    assert any("холодном двигателе" in item["text"] for item in verified)


@pytest.mark.parametrize(("page", "time_phrase"), [(269, "15 мин"), (276, "15 минут")])
def test_yamz_repair_clearance_source_has_the_original_time_and_bbox(page, time_phrase):
    from app.knowledge.catalog import MANUALS
    from app.knowledge.ingest import PdfDocument, compact, page_fragments, sha256_file

    manual = MANUALS["yamz-236-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires customer-provided manuals")
    with PdfDocument(path) as document, closing(document[page - 1]) as pdf_page:
        hits, _ = page_fragments(manual, pdf_page, page, sha256_file(path))
    source, = [hit for hit in hits if hit["verified"]]
    assert "не ранее, чем через " + time_phrase in compact(source["text"])
    assert source["engine_scope"] == ["ЯМЗ-236М2"] and source["bbox"] and source["fault_code"] is None


def test_oil_pressure_norm_accepts_a_completed_warmup_but_not_its_negation():
    from app.knowledge.catalog import reviewed_passages

    norm = next(proof.norm for _, proof in reviewed_passages("yamz-536-re")
                if proof.section == "Давление масла на номинальных оборотах")
    assert norm.applies_to("Какое давление масла при номинальной частоте, если мотор прогрелся?")
    assert not norm.applies_to("Какое давление масла на номинальной частоте, пока мотор не прогрелся?")


@pytest.mark.parametrize(("page", "phrase", "scope"), [
    (26, "неэтилированный бензин", ["ЗМЗ-40904.10", "ЗМЗ-40905.10"]),
    (42, "ранних лет выпуска", ["ЗМЗ-40904.10"]),
    (80, "размещен на ресивере системы впуска", ["ЗМЗ-40905.10"]),
    (82, "датчик располагается на входе впускного тракта", ["ЗМЗ-40904.10"]),
])
def test_shared_zmz_sections_preserve_their_real_applicability(page, phrase, scope):
    from app.knowledge.catalog import MANUALS
    from app.knowledge.ingest import PdfDocument, compact, page_fragments

    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires customer-provided manuals")
    with PdfDocument(path) as document, closing(document[page - 1]) as pdf_page:
        hits, _ = page_fragments(manual, pdf_page, page, "test")
    matching = [hit for hit in hits if phrase in compact(hit["text"]).casefold()]
    assert matching and all(hit["engine_scope"] == scope for hit in matching)


def test_model_in_an_exclusion_is_not_an_affirmative_scope():
    from app.knowledge.catalog import MANUALS, applicable_engines

    manual = MANUALS["zmz-4090-re-rk"]
    assert applicable_engines(
        manual, "Комбинированный датчик на ресивере. На двигателях ЗМЗ-40904.10 датчик\nне устанавливается."
    ) == ["ЗМЗ-40905.10"]
    assert applicable_engines(
        manual, "Элемент не применяется на ЗМЗ-40905.10."
    ) == ["ЗМЗ-40904.10"]
    assert applicable_engines(
        manual, "На ЗМЗ-40904.10 датчик не устанавливается. На ЗМЗ-40905.10 датчик не устанавливается."
    ) == []
    assert applicable_engines(
        manual, "Для двигателя ЗМЗ-40904.10 не следует отворачивать заглушку."
    ) == ["ЗМЗ-40904.10"]


@pytest.mark.parametrize(("manual_id", "page", "bounds"), [
    ("yamz-236-re", 19, [("400", "700"), ("100", None)]),
    ("yamz-536-re", 158, [("400", "635"), ("100", None)]),
    ("yamz-236-rk", 267, [("400", "700")]),
    ("zmz-5234-rk", 90, [(None, "0.3")]),
    ("zmz-5234-rk", 65, [("0.85", "1.0")]),
    ("zmz-5234-rk", 28, [("10", None)]),
    ("zmz-4090-re-rk", 95, [("5", None)]),
])
def test_reviewed_norms_are_tied_to_lines_in_original_pdf(manual_id, page, bounds):
    from app.knowledge.catalog import MANUALS
    from app.knowledge.ingest import PdfDocument, page_fragments, pdf_lines, sha256_file

    manual = MANUALS[manual_id]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires customer-provided manuals")
    digest = sha256_file(path)
    with PdfDocument(path) as document, closing(document[page - 1]) as pdf_page:
        fragments, _ = page_fragments(manual, pdf_page, page, digest)
        lines = [line for line, _ in pdf_lines(pdf_page)]

    measured = [hit for hit in fragments if hit.get("norm")]
    assert [(hit["norm"]["minimum"], hit["norm"]["maximum"]) for hit in measured] == bounds
    for hit in measured:
        first, last = hit["quoted_lines"]
        assert hit["source_sha256"] == digest
        assert hit["engine_scope"] == list(manual.engines)
        assert hit["bbox"] and hit["verified"] and not hit["fault_code"]
        assert hit["text"] == "\n".join(lines[first - 1:last])


@pytest.mark.parametrize(("manual_id", "page", "engine", "question", "bounds", "quotes", "answer_terms"), [
    ("yamz-236-rk", 249, "ЯМЗ-236М2", "Насколько должны выступать гильзы над блоком?",
     ("0.06", "0.16"), ("0,06-0,16 мм", "Прижать гильзы"), ("прижат",)),
    ("yamz-236-rk", 249, "ЯМЗ-236М2", "Какая допустимая разница выступания гильз в одном ряду?",
     (None, "0.08"), ("по одному ряду", "0,08 мм"), ("одного ряда",)),
    ("yamz-536-rk", 310, "ЯМЗ-536", "Какое выступание бурта гильзы над плоскостью блока?",
     ("0.04", "0.1"), ("0,04-0,1 мм", "Прижать гильзы"), ("прижат",)),
    ("zmz-5234-rk", 91, "ЗМЗ-5234.10", "При износе каков предельный диаметр направляющей толкателя?",
     (None, "25.05"), ("25,05 мм", "ремонтные втулки"), ("превыш", "ремонтную втулку")),
    ("zmz-5234-rk", 91, "ЗМЗ-5234.10", "До какого диаметра развернуть втулку направляющей толкателя после запрессовки?",
     ("25.000", "25.023"), ("После", "25,000…25,023 мм"), ("после запрессовки",)),
    ("zmz-4090-re-rk", 75, "ЗМЗ-40904.10", "Какое сопротивление обмотки форсунки Bosch?",
     ("11.4", "12.6"), ("Bosch", "+20±3", "12±0,6 Ом"), ("Bosch", "20±3", "12 ± 0,6 Ом")),
    ("zmz-4090-re-rk", 76, "ЗМЗ-40905.10", "Какое сопротивление обмотки форсунки 40904.1132010?",
     ("11.4", "12.6"), ("Bosch", "+22", "12 ± 0,6 Ом"), ("Bosch", "+22", "12 ± 0,6 Ом")),
    ("zmz-4090-re-rk", 76, "ЗМЗ-40905.10", "Какое сопротивление обмотки форсунки СОАТЭ?",
     ("11.5", "12.5"), ("СОАТЭ", "+19", "+23", "12 ± 0,5 Ом"), ("СОАТЭ", "+19", "+23", "12 ± 0,5 Ом")),
    ("yamz-236-re", 17, "ЯМЗ-236М2", "Сколько секунд можно крутить стартер при отрицательной температуре?",
     (None, "20"), ("20 с", "отрицательной температуре"), ("отрицательная",)),
    ("yamz-236-re", 17, "ЯМЗ-236М2", "Сколько секунд можно крутить стартер при плюсовой температуре?",
     (None, "10"), ("10 с", "положительной температуре"), ("положительная",)),
    ("zmz-4090-re-rk", 89, "ЗМЗ-40904.10", "Сколько секунд может непрерывно работать стартер?",
     (None, "10"), ("10 секнд",), ("непрерывное",)),
    ("zmz-4090-re-rk", 89, "ЗМЗ-40905.10", "Какой перерыв выдержать перед повторным включением стартера?",
     ("1", None), ("не ранее чем через 1 минуту",), ("повтор",)),
])
def test_new_norm_selects_scoped_measurement_and_quotes_pdf(manual_id, page, engine, question, bounds, quotes, answer_terms):
    from app.knowledge.catalog import MANUALS, matches_reviewed_topic
    from app.knowledge.ingest import PdfDocument, page_fragments, pdf_lines, sha256_file
    from app.knowledge.norms import TechnicalNorm

    manual = MANUALS[manual_id]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires customer-provided manuals")
    digest = sha256_file(path)
    with PdfDocument(path) as document, closing(document[page - 1]) as pdf_page:
        fragments, _ = page_fragments(manual, pdf_page, page, digest)
        lines = [line for line, _ in pdf_lines(pdf_page)]
        unreviewed, _ = page_fragments(manual, pdf_page, page, "changed-pdf")
    assert not any(hit["verified"] for hit in unreviewed)
    hit, = (hit for hit in fragments if engine in hit["engine_scope"] and matches_reviewed_topic(hit, question))
    norm = TechnicalNorm(**hit["norm"])
    assert (norm.minimum, norm.maximum) == bounds
    assert hit["source_sha256"] == digest
    first, last = hit["quoted_lines"]
    assert hit["bbox"] and hit["text"] == "\n".join(lines[first - 1:last])
    assert all(term in hit["text"] for term in quotes)
    answer = norm.render() + " " + hit["answer_text"]
    assert all(term in answer for term in answer_terms)
    if manual_id == "zmz-4090-re-rk" and page in (75, 76):
        assert hit["engine_scope"] == [engine]


@pytest.mark.parametrize(("manual_id", "page", "question"), [
    ("zmz-4090-re-rk", 76, "Какое сопротивление форсунки?"),
    ("zmz-4090-re-rk", 76, "Какое сопротивление форсунки Bosch 409051.1132010-00?"),
    ("zmz-4090-re-rk", 75, "Какое сопротивление форсунки СОАТЭ?"),
    ("yamz-236-re", 17, "Сколько секунд включать стартер при пуске?"),
    ("yamz-536-rk", 310, "Какая разница выступания гильз по одному ряду?"),
    ("zmz-5234-rk", 91, "Какой диаметр направляющей втулки клапана?"),
])
def test_similar_components_and_unspecified_variants_do_not_match(manual_id, page, question):
    from dataclasses import asdict
    from app.knowledge.catalog import matches_reviewed_topic, reviewed_passages

    proofs = [proof for number, proof in reviewed_passages(manual_id) if number == page]
    assert proofs
    assert not any(matches_reviewed_topic(dict(verified=True, topics=proof.topics, norm=asdict(proof.norm)), question)
                   for proof in proofs if proof.norm)
