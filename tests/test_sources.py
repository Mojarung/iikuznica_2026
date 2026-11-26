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
