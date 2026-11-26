import hashlib
import io
import json
import logging
import math
import os
import re
import threading
import uuid
from collections import Counter
from contextlib import closing
from functools import lru_cache
from pathlib import Path

import psycopg
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import UnexpectedResponse
from redis import Redis
from redis.exceptions import RedisError
from snowballstemmer import stemmer

from app.knowledge.catalog import MANUALS, matches_reviewed_topic
from app.knowledge.embeddings import MODEL_REVISION, vectors
from app.knowledge.ingest import PdfDocument, archived_path, read_rows, sha256_file

LOG = logging.getLogger(__name__)
PDF_LOCK = threading.Lock()
STEMMERS = threading.local()
WORDS = re.compile(r"\d+(?:\.\d+)?|[a-zа-яё]{2,}", re.I)
STOP = frozenset((
    "как", "какие", "какой", "какая", "это", "для", "что", "где", "зачем", "или",
    "при", "если", "надо", "нужно", "можно", "между", "когда", "его", "эти", "этом",
    "такой", "этот", "этого", "этой", "должен", "должна", "должны", "нужны", "есть",
    "двигателя", "двигатель", "двигателе", "каким", "могу", "про", "на", "по", "из",
    "ли", "до", "от", "мм", "какова", "расскажи", "подскажи", "согласно",
))
FAULT_CODES = re.compile(r"\bF(?:0[1-9]|1[0-4])\b", re.I)


@lru_cache(maxsize=8192)
def lexical_terms(text):
    text = re.sub(r"(?<=\d),(?=\d)", ".", text.casefold().replace("ё", "е"))
    text = re.sub(r"\bклапан(?:ов|ами|ах|ом|а|у|ы|е)?\b", "клапан", text)
    tokens = [token for token in WORDS.findall(text) if token not in STOP]
    if not hasattr(STEMMERS, "ru"):
        STEMMERS.ru = stemmer("russian")
    return tuple(STEMMERS.ru.stemWords(tokens))


def sparse(text, *, query=False):
    weights = Counter(lexical_terms(text))
    rows = sorted((int.from_bytes(hashlib.blake2s(term.encode(), digest_size=4).digest(), "big"),
                   1.0 if query else 1 + math.log(freq)) for term, freq in weights.items())
    merged = dict(rows)
    return models.SparseVector(indices=list(merged), values=list(merged.values()))


def evidence_text(hit):
    return f"{hit['section']}\n{hit['text']}"


def unique_pages(hits, limit):
    result = {}
    for hit in hits:
        key = hit["manual_id"], hit["pdf_page"]
        previous = result.get(key)
        if previous is not None and hit.get("verified") and not previous.get("verified"):
            result[key] = hit
        elif previous is None and len(result) < limit:
            result[key] = hit
    return list(result.values())


def overlap(query_terms, hit):
    words = set(lexical_terms(evidence_text(hit)))
    found = query_terms & words
    return found if len(found) >= min(2, len(query_terms)) else set()


def eligible_passage(hit, question):
    return not hit.get("verified") or hit.get("fault_code") == "F01" or matches_reviewed_topic(hit, question)


def rank(hits, engine, question, limit=5):
    """Lexical baseline for a portable prepared corpus."""
    terms = set(lexical_terms(question))
    candidates = [(hit, Counter(lexical_terms(evidence_text(hit))))
                  for hit in hits if engine in hit["engine_scope"] and eligible_passage(hit, question)]
    idf = {term: math.log(1 + len(candidates) / (1 + sum(term in tokens for _, tokens in candidates)))
           for term in terms}
    ranked = []
    for hit, tokens in candidates:
        found = terms & tokens.keys()
        if not found or len(found) < min(2, len(terms)):
            continue
        score = sum(idf[term] * (1 + math.log(tokens[term])) for term in found)
        ranked.append((score, hit))
    ranked.sort(key=lambda item: (-item[0], item[1]["manual_id"], item[1]["pdf_page"], item[1]["source_id"]))
    return unique_pages(sorted((hit for _, hit in ranked),
                               key=lambda hit: not matches_reviewed_topic(hit, question)), limit)


@lru_cache(maxsize=16)
def local_fragments(directory):
    return tuple(fragment for manual in MANUALS.values()
                 for row in read_rows(directory / f"{manual.id}.jsonl") for fragment in row["fragments"])


@lru_cache(maxsize=4)
def fault_types(path):
    return {row["code"]: row["title"] for row in json.loads(path.read_text(encoding="utf-8"))}


def scope_filter(engine):
    return models.Filter(must=[
        models.FieldCondition(key="engine_scope", match=models.MatchValue(value=engine)),
    ])


@lru_cache(maxsize=64)
def original_digest(path, _mtime, _size):
    return sha256_file(path)


class Knowledge:
    def __init__(self, settings):
        self.settings = settings
        self.client = QdrantClient(url=settings.qdrant_url, timeout=3, check_compatibility=False)
        self.cache = Redis.from_url(settings.redis_url, socket_connect_timeout=0.15, socket_timeout=0.15)
        self.prepared = Path(os.getenv("PREPARED_PATH", "prepared"))
        self.local = os.getenv("KNOWLEDGE_LOCAL") == "1"
        self.fault_path = Path("vendor/neurodvs/data/fault_types.json")

    def _version(self, fleet_id, engine):
        with psycopg.connect(self.settings.database_url, connect_timeout=2) as connection:
            row = connection.execute(
                """SELECT v.version FROM knowledge_versions v WHERE v.active
                   AND EXISTS (SELECT 1 FROM vehicles WHERE fleet_id = %s AND profile->>'engine_model' = %s)""",
                (fleet_id, engine),
            ).fetchone()
        return row[0] if row else None

    def _local_corpus(self):
        manifests = sorted(self.prepared.glob("*/manifest.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        return local_fragments(manifests[0].parent) if manifests else ()

    def _expand(self, question):
        if self.fault_path.is_file():
            names = fault_types(self.fault_path)
            return FAULT_CODES.sub(lambda m: f"{m[0]} {names.get(m[0].upper(), '')}", question)
        return question

    def search(self, fleet_id, engine, question, *, mode="hybrid", limit=5):
        if not question.strip() or engine not in {e for manual in MANUALS.values() for e in manual.engines}:
            return []
        question = self._expand(question.strip())
        if self.local:
            return rank(self._local_corpus(), engine, question, limit)
        version = self._version(fleet_id, engine)
        if version is None:
            return []
        key_context = (fleet_id, engine, version, MODEL_REVISION, "rrf-words-2-reviewed-property",
                       mode, limit, " ".join(question.casefold().split()))
        key = "manual-search:" + hashlib.sha256(json.dumps(key_context, ensure_ascii=False).encode()).hexdigest()
        try:
            cached = self.cache.get(key)
            if cached is not None:
                return json.loads(cached)
        except RedisError:
            LOG.info("manual_search_cache_unavailable")

        terms = set(lexical_terms(question))
        if not terms:
            return []
        sparse_query = sparse(question, query=True)
        engine_filter = scope_filter(engine)
        count = max(limit * 5, 20)
        params = {"collection_name": f"manuals_{version}", "limit": count,
                  "query_filter": engine_filter, "with_payload": True}
        if mode == "hybrid":
            try:
                query_vector = next(vectors([question], query=True)).tolist()
            except FileNotFoundError:
                LOG.warning("manual_search_embedding_weights_missing")
                mode = "lexical"
        if mode == "hybrid":
            points = self.client.query_points(
                **params, prefetch=[
                    models.Prefetch(query=sparse_query, using="words", filter=engine_filter, limit=count),
                    models.Prefetch(query=query_vector, using="semantic", filter=engine_filter, limit=count),
                ],
                query=models.RrfQuery(rrf=models.Rrf(weights=[2.0, 1.0])),
            ).points
        else:
            points = self.client.query_points(**params, query=sparse_query, using="words").points
        candidates = [
            point.payload for point in points if point.payload and eligible_passage(point.payload, question)
            and (matches_reviewed_topic(point.payload, question) or overlap(terms, point.payload))
        ]
        candidates.extend(hit for hit in self._reviewed(version, engine) if matches_reviewed_topic(hit, question))
        hits = unique_pages(sorted(candidates, key=lambda hit: not matches_reviewed_topic(hit, question)), limit)
        try:
            self.cache.setex(key, 180 + int(key[-2:], 16) % 60, json.dumps(hits, ensure_ascii=False))
        except RedisError:
            LOG.info("manual_search_cache_unavailable")
        return hits

    @lru_cache(maxsize=32)
    def _reviewed(self, version, engine):
        criteria = scope_filter(engine)
        criteria.must.append(models.FieldCondition(key="verified", match=models.MatchValue(value=True)))
        hits = []
        offset = None
        while True:
            points, offset = self.client.scroll(f"manuals_{version}", scroll_filter=criteria, limit=128,
                                                offset=offset, with_payload=True, with_vectors=False)
            hits.extend(point.payload for point in points if point.payload)
            if offset is None:
                return hits

    def page_passages(self, fleet_id, engine, hits):
        """Retrieve other text windows on the cited pages, retaining the exact PDF revision."""
        pages = {(hit["manual_id"], hit["pdf_page"], hit["source_sha256"]) for hit in hits
                 if hit.get("source_sha256") and engine in hit["engine_scope"]}
        if not pages:
            return []
        if self.local:
            candidates = self._local_corpus()
        else:
            version = self._version(fleet_id, engine)
            if version is None:
                return []
            criteria = scope_filter(engine)
            criteria.should = [
                models.Filter(must=[
                    models.FieldCondition(key="manual_id", match=models.MatchValue(value=manual)),
                    models.FieldCondition(key="pdf_page", match=models.MatchValue(value=page)),
                    models.FieldCondition(key="source_sha256", match=models.MatchValue(value=digest)),
                ]) for manual, page, digest in sorted(pages)
            ]
            points, _ = self.client.scroll(f"manuals_{version}", scroll_filter=criteria, limit=128,
                                           with_payload=True, with_vectors=False)
            candidates = [point.payload for point in points if point.payload]
        return [hit for hit in candidates if engine in hit["engine_scope"] and hit.get("quality") == "text_layer"
                and (hit["manual_id"], hit["pdf_page"], hit["source_sha256"]) in pages]

    def find(self, fleet_id, engine, source_id):
        try:
            source_id = str(uuid.UUID(str(source_id)))
        except ValueError:
            return None
        if self.local:
            for manifest in self.prepared.glob("*/manifest.json"):
                if hit := self._find_prepared(manifest.parent, engine, source_id):
                    return hit
            return None
        with psycopg.connect(self.settings.database_url, connect_timeout=2) as connection:
            versions = connection.execute(
                """SELECT v.version FROM knowledge_versions v WHERE v.indexed_at IS NOT NULL
                   AND EXISTS (SELECT 1 FROM vehicles WHERE fleet_id = %s AND profile->>'engine_model' = %s)
                   ORDER BY v.active DESC, v.indexed_at DESC""", (fleet_id, engine),
            ).fetchall()
        for (version,) in versions:
            try:
                results = self.client.retrieve(f"manuals_{version}", [source_id], with_payload=True)
            except UnexpectedResponse as exc:
                if exc.status_code != 404:
                    raise
                results = []
            for found in results:
                if found.payload and engine in found.payload["engine_scope"]:
                    return found.payload
        for (version,) in versions:
            if hit := self._find_prepared(self.prepared / version, engine, source_id):
                return hit
        return None

    @staticmethod
    def _find_prepared(folder, engine, source_id):
        for manual in MANUALS.values():
            rows = folder / f"{manual.id}.jsonl"
            if engine not in manual.engines or not rows.is_file():
                continue
            for row in read_rows(rows):
                for hit in row["fragments"]:
                    if hit["source_id"] == source_id and engine in hit["engine_scope"]:
                        return hit
        return None

    def original(self, fleet_id, engine, source_id):
        hit = self.find(fleet_id, engine, source_id)
        return self._original(hit) if hit is not None else None

    def _original(self, hit):
        digest = hit["source_sha256"]
        for path in (archived_path(self.prepared, digest),
                     self.settings.manuals_path / MANUALS[hit["manual_id"]].filename):
            try:
                stat = path.stat()
                if original_digest(path, stat.st_mtime_ns, stat.st_size) == digest:
                    return path
            except FileNotFoundError:
                continue
        return None

    def render(self, fleet_id, engine, source_id):
        hit = self.find(fleet_id, engine, source_id)
        if hit is None:
            return None
        path = self._original(hit)
        if path is None:
            return None
        buffer = io.BytesIO()
        with PDF_LOCK, PdfDocument(path) as document, closing(document[hit["pdf_page"] - 1]) as page:
            with closing(page.render(scale=2)) as bitmap:
                bitmap.to_pil().save(buffer, "PNG")
        return buffer.getvalue()
