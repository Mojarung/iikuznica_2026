import argparse
import json
import logging
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from itertools import batched
from pathlib import Path

import pika
import psycopg
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import UnexpectedResponse

from app.config import Settings
from app.knowledge.embeddings import DIMENSIONS, vectors
from app.knowledge.ingest import (
    EXTRACTOR, archive_original, metadata_digest, prepared_manifest, read_rows, review_metadata, write_manual,
)
from app.knowledge.retrieve import evidence_text, sparse

QUEUE = "digital-mechanic.manual-index"
DEAD_QUEUE = f"{QUEUE}.failed"
LOG = logging.getLogger(__name__)


def channel_for(broker):
    connection = pika.BlockingConnection(pika.URLParameters(broker))
    channel = connection.channel()
    channel.queue_declare(DEAD_QUEUE, durable=True)
    channel.queue_declare(QUEUE, durable=True, arguments={
        "x-dead-letter-exchange": "", "x-dead-letter-routing-key": DEAD_QUEUE,
    })
    channel.confirm_delivery()
    return connection, channel


def publish(channel, job):
    channel.basic_publish(
        exchange="", routing_key=QUEUE, body=json.dumps(job),
        properties=pika.BasicProperties(content_type="application/json", delivery_mode=2,
                                        message_id=f"{job['version']}:{job['manual_id']}"),
        mandatory=True,
    )


def prepare_vectors(output, entries):
    for entry in entries:
        manual_id = entry["manual_id"]
        output_file = output / f"{manual_id}.vectors.jsonl"
        if output_file.is_file():
            continue
        temporary = output / f".{manual_id}-{uuid.uuid4().hex}.vectors.tmp"
        evidence = (fragment for row in read_rows(output / f"{manual_id}.jsonl") for fragment in row["fragments"])
        try:
            with temporary.open("w", encoding="utf-8", newline="\n") as file:
                for batch in batched(evidence, 24):
                    for hit, vector in zip(batch, vectors([evidence_text(e) for e in batch]), strict=True):
                        file.write(json.dumps({"source_id": hit["source_id"], "vector": vector.tolist()},
                                              separators=(",", ":")) + "\n")
            temporary.replace(output_file)
        finally:
            temporary.unlink(missing_ok=True)
        LOG.info("manual_vectors_ready %s", manual_id)


class IndexWorker:
    def __init__(self, settings):
        self.settings = settings
        self.client = QdrantClient(url=settings.qdrant_url, timeout=30, check_compatibility=False)
        self.prepared = Path(os.getenv("PREPARED_PATH", "prepared"))

    def enqueue(self):
        version, _, entries = prepared_manifest(self.settings.manuals_path, self.prepared)
        for entry in entries:
            archive_original(self.settings.manuals_path, self.prepared, entry)
        collection = f"manuals_{version}"
        with psycopg.connect(self.settings.database_url) as connection:
            connection.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (collection,))
            connection.execute(
                "INSERT INTO knowledge_versions (version, extractor, expected_pages) "
                "VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                (version, EXTRACTOR, sum(entry["pages"] for entry in entries)),
            )
            with connection.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO knowledge_documents (version, manual_id, sha256, expected_pages)
                       VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                    [(version, entry["manual_id"], entry["sha256"], entry["pages"])
                     for entry in entries],
                )
            self.reconcile(connection, version, collection)
            pending = connection.execute(
                "SELECT manual_id, sha256 FROM knowledge_documents WHERE version = %s "
                "AND indexed_pages <> expected_pages", (version,),
            ).fetchall()
        if pending:
            broker, channel = channel_for(self.settings.rabbitmq_url)
            try:
                for manual_id, digest in pending:
                    publish(channel, {"version": version, "manual_id": manual_id,
                                      "sha256": digest, "extractor": EXTRACTOR, "attempt": 0,
                                      "review_digest": metadata_digest(review_metadata(manual_id, digest))})
            finally:
                broker.close()
        else:
            self.activate(version)
        LOG.info("version=%s jobs_enqueued=%s", version, len(pending))

    def collection_points(self, collection):
        if not self.client.collection_exists(collection):
            return None
        try:
            return self.client.count(collection, exact=True).count
        except UnexpectedResponse as exc:
            if exc.status_code == 404:
                return None
            raise

    def reconcile(self, connection, version, collection):
        expected = connection.execute(
            """SELECT COALESCE(sum(p.fragment_count), 0) FROM knowledge_pages p
               JOIN knowledge_documents d USING (version, manual_id)
               WHERE p.version = %s AND d.indexed_pages = d.expected_pages""",
            (version,),
        ).fetchone()[0]
        actual = self.collection_points(collection)
        completed = connection.execute(
            """SELECT EXISTS (SELECT 1 FROM knowledge_documents WHERE version = %s AND indexed_pages > 0)""",
            (version,),
        ).fetchone()[0]
        if completed and (actual is None or actual < expected):
            connection.execute("SELECT pg_advisory_xact_lock(hashtext('knowledge-active-version'))")
            broken_active = connection.execute(
                "UPDATE knowledge_versions SET active = false WHERE version = %s AND active RETURNING version",
                (version,),
            ).fetchone()
            connection.execute(
                "UPDATE knowledge_documents SET indexed_pages = 0 WHERE version = %s", (version,),
            )
            if broken_active:
                self.restore_previous(connection, version)
            LOG.warning("version=%s repairing_points current=%s expected=%s", version, actual, expected)
        if actual is None:
            self.client.create_collection(
                collection,
                vectors_config={"semantic": models.VectorParams(size=DIMENSIONS, distance=models.Distance.COSINE)},
                sparse_vectors_config={"words": models.SparseVectorParams(modifier=models.Modifier.IDF)},
            )
            self.client.create_payload_index(collection, field_name="engine_scope",
                                             field_schema=models.PayloadSchemaType.KEYWORD, wait=True)

    def restore_previous(self, connection, version):
        previous = connection.execute(
            """SELECT v.version, COALESCE((SELECT sum(fragment_count) FROM knowledge_pages p
                                          WHERE p.version = v.version), 0)
               FROM knowledge_versions v WHERE v.version <> %s AND v.indexed_at IS NOT NULL
                 AND NOT EXISTS (SELECT 1 FROM knowledge_documents d WHERE d.version = v.version
                                 AND d.indexed_pages <> d.expected_pages)
               ORDER BY v.requested_at DESC""",
            (version,),
        ).fetchall()
        for candidate, expected in previous:
            if self.collection_points(f"manuals_{candidate}") == expected:
                connection.execute("UPDATE knowledge_versions SET active = true WHERE version = %s", (candidate,))
                LOG.info("version=%s temporarily_restored", candidate)
                break

    def upload(self, collection, rows, vector_path):
        evidence = (fragment for row in rows for fragment in row["fragments"])
        cached = {row["source_id"]: row["vector"] for row in read_rows(vector_path)} if vector_path.is_file() else None
        for batch in batched(evidence, 24):
            texts = [evidence_text(hit) for hit in batch]
            embeddings = (
                (cached[hit["source_id"]] for hit in batch) if cached is not None
                else (vector.tolist() for vector in vectors(texts))
            )
            points = [
                models.PointStruct(
                    id=hit["source_id"], payload=hit,
                    vector={"words": sparse(text), "semantic": vector},
                )
                for hit, text, vector in zip(batch, texts, embeddings, strict=True)
            ]
            self.client.upsert(collection, points=points, wait=True)

    def process(self, job):
        from app.knowledge.catalog import MANUALS

        version, manual_id, digest = job["version"], job["manual_id"], job["sha256"]
        if job["extractor"] != EXTRACTOR or manual_id not in MANUALS:
            raise ValueError("incompatible indexing event")
        collection = f"manuals_{version}"
        # Process the same document only once concurrently, while independent manuals may run in parallel.
        with psycopg.connect(self.settings.database_url) as connection:
            connection.execute("SELECT pg_advisory_xact_lock_shared(hashtext(%s))", (collection,))
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))", (f"{collection}:{manual_id}",),
            )
            expected = connection.execute(
                """SELECT expected_pages, indexed_pages FROM knowledge_documents
                   WHERE version = %s AND manual_id = %s AND sha256 = %s""",
                (version, manual_id, digest),
            ).fetchone()
            if expected is None:
                raise ValueError("unknown indexing event")
            if expected[0] != expected[1]:
                self.index_manual(connection, collection, job, expected[0])
        self.activate(version)

    def index_manual(self, connection, collection, job, pages):
        version, manual_id, digest = job["version"], job["manual_id"], job["sha256"]
        entry = {"manual_id": manual_id, "sha256": digest}
        archive_original(self.settings.manuals_path, self.prepared, entry)
        output = self.prepared / version
        rows_path = output / f"{manual_id}.jsonl"
        if not rows_path.is_file():
            if job.get("review_digest") != metadata_digest(review_metadata(manual_id, digest)):
                raise ValueError("review facts have changed; enqueue the current corpus")
            rows_path = write_manual(self.settings.manuals_path, output, entry)
        rows = list(read_rows(rows_path))
        if [row["pdf_page"] for row in rows] != list(range(1, pages + 1)):
            raise ValueError("incomplete page manifest")
        if any(row["manual_id"] != manual_id or any(
            fragment["source_sha256"] != digest or fragment["pdf_page"] != row["pdf_page"]
            for fragment in row["fragments"]
        ) for row in rows):
            raise ValueError("prepared fragments do not match the source PDF")
        self.upload(collection, rows, output / f"{manual_id}.vectors.jsonl")
        with connection.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO knowledge_pages (version, manual_id, pdf_page, status, reason, fragment_count)
                   VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (version, manual_id, pdf_page) DO UPDATE
                   SET status = EXCLUDED.status, reason = EXCLUDED.reason, fragment_count = EXCLUDED.fragment_count""",
                [(version, manual_id, row["pdf_page"], row["status"], row.get("reason"),
                  len(row["fragments"])) for row in rows],
            )
        connection.execute(
            "UPDATE knowledge_documents SET indexed_pages = %s WHERE version = %s AND manual_id = %s",
            (len(rows), version, manual_id),
        )

    def activate(self, version):
        collection = f"manuals_{version}"
        with psycopg.connect(self.settings.database_url) as connection:
            connection.execute("SELECT pg_advisory_xact_lock_shared(hashtext(%s))", (collection,))
            connection.execute("SELECT pg_advisory_xact_lock(hashtext('knowledge-active-version'))")
            planned, actual, fragments, pending, superseded = connection.execute(
                """SELECT v.expected_pages,
                       (SELECT count(*) FROM knowledge_pages p WHERE p.version = v.version),
                       COALESCE((SELECT sum(fragment_count) FROM knowledge_pages p WHERE p.version = v.version), 0),
                       EXISTS (SELECT 1 FROM knowledge_documents d WHERE d.version = v.version
                               AND d.indexed_pages <> d.expected_pages),
                       EXISTS (SELECT 1 FROM knowledge_versions latest WHERE latest.active
                               AND latest.requested_at > v.requested_at)
                   FROM knowledge_versions v WHERE v.version = %s""", (version,),
            ).fetchone()
            if planned != actual or pending or superseded or self.collection_points(collection) != fragments:
                return
            connection.execute("UPDATE knowledge_versions SET active = false WHERE active AND version <> %s", (version,))
            connection.execute(
                "UPDATE knowledge_versions SET active = true, indexed_at = COALESCE(indexed_at, now()) "
                "WHERE version = %s", (version,),
            )
            LOG.info("version=%s published_pages=%s", version, actual)

    def run(self):
        connection, channel = channel_for(self.settings.rabbitmq_url)

        def process_event(body):
            try:
                job = json.loads(body)
            except (json.JSONDecodeError, UnicodeError):
                return False, None
            if not isinstance(job, dict) or type(job.get("attempt")) is not int or not 0 <= job["attempt"] <= 2:
                return False, None
            try:
                self.process(job)
            except (KeyError, ValueError):
                LOG.exception("index_job_rejected")
                return False, None
            except Exception:
                LOG.exception("index_job_failed")
                if job["attempt"] >= 2:
                    return False, None
                return True, {**job, "attempt": job["attempt"] + 1}
            return True, None

        def handle(ch, delivery, _properties, body):
            def complete(future):
                def settle():
                    success, retry = future.result()
                    if retry is not None:
                        publish(ch, retry)
                    if success:
                        ch.basic_ack(delivery.delivery_tag)
                    else:
                        ch.basic_nack(delivery.delivery_tag, requeue=False)

                if connection.is_open:
                    connection.add_callback_threadsafe(settle)

            executor.submit(process_event, body).add_done_callback(complete)

        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                channel.basic_qos(prefetch_count=1)
                channel.basic_consume(queue=QUEUE, on_message_callback=handle)
                channel.start_consuming()
        finally:
            if connection.is_open:
                connection.close()


def main():
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description="Index immutable PDF manuals via RabbitMQ")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--enqueue", action="store_true")
    mode.add_argument("--prepare-vectors", action="store_true")
    args = parser.parse_args()
    worker = IndexWorker(Settings())
    if args.prepare_vectors:
        _, output, entries = prepared_manifest(worker.settings.manuals_path, worker.prepared)
        prepare_vectors(output, entries)
    elif args.enqueue:
        worker.enqueue()
    else:
        worker.run()


if __name__ == "__main__":
    main()
