import json
import os
from dataclasses import replace
from types import SimpleNamespace
from uuid import uuid4

import pytest
from psycopg import connect
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb
from qdrant_client import QdrantClient, models

from app.config import Settings
from app.knowledge import ingest
from app.knowledge.catalog import MANUALS, VISUALLY_VERIFIED
from app.knowledge.retrieve import Knowledge
from app.workers import index


def test_revised_manual_resolves_to_archived_original(tmp_path, monkeypatch):
    prepared = tmp_path / "prepared"
    monkeypatch.setenv("PREPARED_PATH", str(prepared))
    manual = MANUALS["yamz-236-re"]
    original = tmp_path / manual.filename
    original.write_bytes(b"%PDF-1.5 fixture revision one")
    digest = ingest.sha256_file(original)
    archive = ingest.archive_original(tmp_path, prepared, {"manual_id": manual.id, "sha256": digest})
    original.write_bytes(b"%PDF-1.5 fixture revision two")

    knowledge = Knowledge(replace(Settings(), manuals_path=tmp_path))
    hit = {"manual_id": manual.id, "source_sha256": digest}
    assert knowledge._original(hit) == archive
    assert archive.read_bytes() == b"%PDF-1.5 fixture revision one"
    archive.write_bytes(b"corrupt archive")
    assert knowledge._original(hit) is None


def test_reviewed_text_changes_version_and_source_identity(monkeypatch):
    key = ("yamz-236-re", 31)
    manual = MANUALS[key[0]]
    review = VISUALLY_VERIFIED[key]
    entries = [{"manual_id": manual.id, "sha256": review.digest}]
    lines = [(review.start, None), (review.end, None)]
    first_version = ingest.corpus_version(entries)
    first_fragment = ingest.reviewed_evidence(manual, key[1], review.digest, lines)

    monkeypatch.setitem(VISUALLY_VERIFIED, key, replace(review, answer=f"{review.answer} Поправка."))

    assert ingest.corpus_version(entries) != first_version
    second_fragment = ingest.reviewed_evidence(manual, key[1], review.digest, lines)
    assert second_fragment["source_id"] != first_fragment["source_id"]


@pytest.mark.parametrize("delete_collection", [True, False], ids=["missing_collection", "missing_point"])
def test_enqueue_repairs_qdrant_when_postgres_still_marks_document_complete(
    pg, tmp_path, monkeypatch, delete_collection, request,
):
    monkeypatch.setenv("PREPARED_PATH", str(tmp_path / "prepared"))
    manual = MANUALS["yamz-236-re"]
    original = tmp_path / manual.filename
    original.write_bytes(b"test manual revision " + uuid4().bytes)
    digest = ingest.sha256_file(original)
    manifest = [{"manual_id": manual.id, "sha256": digest, "pages": 1}]
    monkeypatch.setattr(ingest, "catalog", lambda _path: manifest)
    dsn = make_conninfo(pg.conninfo, options=pg.kwargs["options"])
    worker = index.IndexWorker(replace(Settings(), database_url=dsn, manuals_path=tmp_path))
    qdrant_url = os.getenv("TEST_QDRANT_URL")
    worker.client = QdrantClient(url=qdrant_url, check_compatibility=False) if qdrant_url else QdrantClient(":memory:")
    jobs = []
    broker = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(index, "channel_for", lambda _: (broker, None))
    monkeypatch.setattr(index, "publish", lambda _, job: jobs.append(job))
    version, folder, _ = ingest.prepared_manifest(tmp_path, worker.prepared)
    collection = f"manuals_{version}"
    if qdrant_url:
        request.addfinalizer(
            lambda: worker.client.delete_collection(collection) if worker.client.collection_exists(collection) else None
        )
    folder.mkdir(parents=True)
    source_id = str(uuid4())
    fragment = {"source_id": source_id, "source_sha256": digest, "manual_id": manual.id, "pdf_page": 1,
                "engine_scope": ["ЯМЗ-236М2"], "text": "проверка клапанов", "section": "Проверка"}
    (folder / "manifest.json").write_text("{}", encoding="utf-8")
    (folder / f"{manual.id}.jsonl").write_text(json.dumps({
        "manual_id": manual.id, "pdf_page": 1, "status": "indexed", "fragments": [fragment],
    }) + "\n", encoding="utf-8")
    (folder / f"{manual.id}.vectors.jsonl").write_text(
        json.dumps({"source_id": source_id, "vector": [0.1] * index.DIMENSIONS}) + "\n", encoding="utf-8",
    )

    worker.enqueue()
    worker.process(jobs.pop())
    assert worker.client.count(collection, exact=True).count == 1
    with connect(dsn) as connection:
        connection.execute("INSERT INTO vehicles (fleet_id, vehicle_id, profile) VALUES (%s, %s, %s)",
                           ("test-fleet", "test-vehicle", Jsonb({"engine_model": "ЯМЗ-236М2"})))
    if delete_collection:
        worker.client.delete_collection(collection)
    else:
        worker.client.delete(collection, models.PointIdsList(points=[source_id]), wait=True)

    worker.enqueue()
    assert len(jobs) == 1
    with connect(dsn) as connection:
        assert connection.execute("SELECT active FROM knowledge_versions WHERE version = %s",
                                  (version,)).fetchone() == (False,)
    knowledge = Knowledge(worker.settings)
    knowledge.client = worker.client
    assert knowledge.find("test-fleet", "ЯМЗ-236М2", source_id) == fragment
    assert knowledge.find("unknown-fleet", "ЯМЗ-236М2", source_id) is None
    worker.process(jobs.pop())

    assert worker.client.count(collection, exact=True).count == 1
    with connect(dsn) as connection:
        assert connection.execute("SELECT active FROM knowledge_versions WHERE version = %s",
                                  (version,)).fetchone() == (True,)
    worker.enqueue()
    assert jobs == []
