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
        for index in range(93, 98):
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
