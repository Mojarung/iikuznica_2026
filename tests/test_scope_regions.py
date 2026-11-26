import os
from contextlib import closing
from pathlib import Path

import pytest

from app.knowledge.catalog import MANUALS, applicable_engines
from app.knowledge.ingest import PdfDocument, page_fragments, pdf_lines, sha256_file
from app.knowledge.scope_regions import ZMZ_DIGEST, shared_procedures


def test_shared_review_is_bound_to_pdf_text_layout_and_exact_edition():
    manual = MANUALS["zmz-4090-re-rk"]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires original PDF")
    assert sha256_file(path) == ZMZ_DIGEST
    with PdfDocument(path) as document:
        for index in (*range(93, 98), 180, 181):
            with closing(document[index]) as page:
                lines = list(pdf_lines(page))
            ranges = shared_procedures(manual, index + 1, ZMZ_DIGEST, lines)
            assert ranges
            assert not shared_procedures(manual, index + 1, "other-revision", lines)
            assert not shared_procedures(manual, index + 1, ZMZ_DIGEST, lines[1:])
            assert not shared_procedures(MANUALS["yamz-536-re"], index + 1, ZMZ_DIGEST, lines)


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
