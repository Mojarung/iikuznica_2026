import hashlib
import io
import json
import logging
import math
import os
import re
import threading
import uuid
from collections import Counter, defaultdict
from contextlib import closing
from functools import lru_cache
from pathlib import Path

import psycopg
from qdrant_client import QdrantClient, models
from qdrant_client.http.exceptions import UnexpectedResponse
from redis import Redis
from redis.exceptions import RedisError
from snowballstemmer import stemmer

from app.knowledge.catalog import MANUALS, ROTATION_AMOUNT, catalogue_scope_question, matches_reviewed_topic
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
MANUAL_REQUEST = re.compile(
    r"\bруководств[а-яё]*\s+по\s+(?:(?:капитальному\s+)?ремонту|эксплуатации)"
    r"(?:\s+и\s+(?:ремонту|эксплуатации))?\b|\bремонтн[а-яё]*\s+руководств[а-яё]*\b|\b(?:РК|РЭ)\b", re.I,
)
CHARACTERISTIC = re.compile(r"\b(?:(?:основн|техническ)[а-яё]*\s+){1,2}характеристик[а-яё]*\b", re.I)
PART_IDENTIFIER = re.compile(r"(?<![\w.])\d{3,7}\.\d{5,8}(?:-\d{1,3})?(?![\w-]|\.\d)")
IDENTIFIER_DASHES = str.maketrans("–—‑", "---")
MANUAL_ABBREVIATIONS = {
    "ож": "охлаждающая жидкость",
    "тнвд": "топливный насос высокого давления",
    "ткр": "турбокомпрессор",
    "рог": "рециркуляция отработавших газов",
    "egr": "рециркуляция отработавших газов",
    "гбц": "головка блока цилиндров",
}
TERM_SEPARATORS = str.maketrans({character: " " for character in ".,?!;:()«»[]/–—-"})


def expand_manual_abbreviations(question):
    words = question.casefold().translate(TERM_SEPARATORS).split()
    expansions = dict.fromkeys(MANUAL_ABBREVIATIONS[word] for word in words if word in MANUAL_ABBREVIATIONS)
    return question + "\n" + "; ".join(expansions) if expansions else question


def requested_manuals(question):
    matches = list(MANUAL_REQUEST.finditer(question))
    if not matches:
        return None
    mentions = " ".join(m[0].casefold() for m in matches)
    types = [word for word, code in (("ремонт", "рк"), ("эксплуатаци", "рэ")) if word in mentions or code in mentions.split()]
    return {manual.id for manual in MANUALS.values() if any(t in manual.title.casefold() for t in types)}


def topical_question(question):
    topic = CHARACTERISTIC.sub(" ", MANUAL_REQUEST.sub(" ", question)).strip()
    if re.search(ROTATION_AMOUNT, question, re.I):
        topic = re.sub(r"\bдоверну\w*\b", "провернуть", topic, flags=re.I)
    return topic if lexical_terms(topic) else question


def characteristic_row(question, hit):
    """Prioritize a table containing the subject in a row label, not just its caption."""
    if not CHARACTERISTIC.search(question):
        return False
    text = hit["text"]
    if not (re.search(r"показател[ьи]|параметр[ыа]|наименование", text, re.I)
            or CHARACTERISTIC.search(hit["section"])):
        return False
    terms = {term for term in lexical_terms(topical_question(question)) if len(term) > 2}
    return any(len(terms.intersection(lexical_terms(" ".join(line.split()[:4])))) >= 2
               for line in text.splitlines())


def descriptive_table_answer(engine, question, hits):
    """Read a self-contained textual label/value row from a requested specification table."""
    if not CHARACTERISTIC.search(question) or not re.search(
        r"\b(?:как\s+устроен\w*|како(?:й|го)\s+тип\w*|какая\s+конструкция)\b", question, re.I
    ):
        return None
    requested = set(lexical_terms(topical_question(question)))
    choices = {}
    for hit in hits:
        if (hit.get("quality") != "text_layer" or engine not in hit["engine_scope"]
                or not characteristic_row(question, hit)):
            continue
        lines = hit["text"].splitlines()
        for index, line in enumerate(lines):
            row = re.fullmatch(r"([А-ЯЁ][а-яё-]+(?:\s+[а-яё-]+){1,4})\s+([А-ЯЁ][а-яё-]+[а-яё ,.-]*)", line)
            if not row or row[2].endswith((",", "-", ":")):
                continue
            label = set(lexical_terms(row[1]))
            if len(label) < 2 or not label <= requested:
                continue
            if index + 1 < len(lines) and re.match(r"\s*[а-яё]", lines[index + 1]):
                continue
            choices.setdefault(line, hit | {"quote": line, "quoted_lines": [index + 1, index + 1]})
    if len(choices) == 1:
        line, source = next(iter(choices.items()))
        return {"kind": "evidence", "text": f"«{line}»", "evidence": [source]}
    return None


@lru_cache(maxsize=8192)
def lexical_terms(text):
    text = re.sub(r"(?<=\d),(?=\d)", ".", text.casefold().replace("ё", "е"))
    text = re.sub(r"(?<=[а-я])[-\u00ad][ \t]*\r?\n[ \t]*(?=[а-я])", "", text)
    text = re.sub(r"\bклапан(?:ов|ами|ах|ом|а|у|ы|е)?\b", "клапан", text)
    text = re.sub(r"\bраспредвал(?:а|у|ом|е|ы|ов|ами|ах)?\b", "распределительный вал", text)
    text = re.sub(r"\bколенвал(?:а|у|ом|е|ы|ов|ами|ах)?\b", "коленчатый вал", text)
    tokens = [token for token in WORDS.findall(text) if token not in STOP]
    if not hasattr(STEMMERS, "ru"):
        STEMMERS.ru = stemmer("russian")
    return tuple(STEMMERS.ru.stemWords(tokens))


FIGURE_MARKERS = frozenset(lexical_terms("рис рисунок рисунка рисунке"))
LEGEND_DASHES = str.maketrans({"–": "-", "—": "-", "−": "-"})


def figure_references(terms):
    return {number for label, number in zip(terms, terms[1:])
            if label in FIGURE_MARKERS and number.isdecimal()}


def figure_legend_matches(question, quote, window):
    """Require a named part or an identified figure for a quoted legend row."""
    question_terms = lexical_terms(question)
    requested = set(question_terms)
    rows = []
    for row in quote.translate(LEGEND_DASHES).replace(":", ";").split(";"):
        number, dash, description = row.strip().partition("-")
        if dash and number.strip() in requested and number.strip().isdecimal():
            terms = lexical_terms(description)
            if terms and not terms[0].isdecimal():
                rows.append(set(terms))
    if not rows:
        return True
    before, exact, _ = window.partition(quote)
    figures = figure_references(lexical_terms(before + exact if exact else window))
    return (not figures or all(part <= requested for part in rows)
            or (len(figures) == 1 and figures <= figure_references(question_terms)))


def sparse(text, *, query=False):
    weights = Counter(lexical_terms(text))
    rows = sorted((int.from_bytes(hashlib.blake2s(term.encode(), digest_size=4).digest(), "big"),
                   1.0 if query else 1 + math.log(freq)) for term, freq in weights.items())
    merged = dict(rows)
    return models.SparseVector(indices=list(merged), values=list(merged.values()))


def phrase_score(topic, text):
    """An ordered part name distinguishes neighbouring procedures for similar components."""
    query = lexical_terms(topic)
    words = lexical_terms(text)
    for size in (5, 4, 3):
        phrases = {query[i:i + size] for i in range(len(query) - size + 1)
                   if all(not term[0].isdigit() for term in query[i:i + size])}
        if any(words[i:i + size] in phrases for i in range(len(words) - size + 1)):
            return size
    return 0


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


def part_numbers(text):
    return set(PART_IDENTIFIER.findall(text.translate(IDENTIFIER_DASHES)))


def overlap(query_terms, hit):
    words = set(lexical_terms(evidence_text(hit)))
    found = query_terms & words
    return found if len(found) >= min(2, len(query_terms)) else set()


def eligible_passage(hit, question):
    if not valid_layout(hit):
        return False
    if hit.get("conditional_engine_scope"):
        return catalogue_scope_question(question)
    return not hit.get("verified") or hit.get("fault_code") == "F01" or matches_reviewed_topic(hit, question)


def valid_layout(hit):
    if hit.get("verified"):
        return True
    # On these revisions the text layer merges the instructions with a figure
    # caption or loses the signs and row layout of a rotated tolerances table.
    identity = hit.get("manual_id"), hit.get("pdf_page"), hit.get("source_sha256")
    if identity == ("yamz-236-re", 42, "4268a9519e02a668a826fe6d154de0360f6767015868ca2de7410ba570d73dd1"):
        return not re.search(r"отвернуть на 3[-–]4 оборота\s+на крышке фильтра", hit.get("text", ""), re.I)
    return identity != ("yamz-236-rk", 115, "231e067ea9d220dec0ab7629bf19fbbf59d29e01d81e9f3bf5b0b1dee76a141b")


def reader_neighbors(anchor, by_page):
    """Find adjacent source windows without changing text or line numbering."""
    manual, page, digest = anchor["manual_id"], anchor["pdf_page"], anchor["source_sha256"]
    lines = anchor["text"].strip().splitlines()
    if not lines:
        return []
    neighbors = []
    here = by_page[manual, page, digest]
    for hit in here:
        if hit["source_id"] == anchor["source_id"] or hit["section"] != anchor["section"]:
            continue
        other = hit["text"].strip().splitlines()
        # Ingestion produces 24-line windows with a six-line overlap.
        for size in range(min(6, len(lines) - 1, len(other) - 1), 1, -1):
            if lines[-size:] == other[:size] or other[-size:] == lines[:size]:
                neighbors.append(hit)
                break

    physical = [hit for hit in here if hit.get("bbox") and hit["quality"] == "text_layer"]
    if not anchor.get("bbox") or not physical:
        return neighbors
    for direction in (-1, 1):
        # Only the bottom and top text windows may continue across the page boundary.
        edge = min if direction < 0 else max
        coordinate = 1 if direction < 0 else 3
        if anchor["bbox"][coordinate] != edge(hit["bbox"][coordinate] for hit in physical):
            continue
        adjacent = [hit for hit in by_page.get((manual, page + direction, digest), ())
                    if hit.get("bbox") and hit["quality"] == "text_layer"]
        if not adjacent:
            continue
        nearest = (max(adjacent, key=lambda h: h["bbox"][3]) if direction < 0
                   else min(adjacent, key=lambda h: h["bbox"][1]))
        if nearest["section"] != anchor["section"]:
            continue
        left, right = (nearest, anchor) if direction < 0 else (anchor, nearest)
        tail, head = left["text"].rstrip(), right["text"].lstrip()
        if tail and head and not tail.endswith((".", "!", "?")) and (
            head[0].islower() or (tail.endswith(":") and re.match(r"[-–—•\d]", head))
        ):
            neighbors.append(nearest)
    return neighbors


def rank(hits, engine, question, limit=5):
    """Lexical baseline for a portable prepared corpus."""
    topic = topical_question(question)
    terms = set(lexical_terms(topic))
    manuals = requested_manuals(question)
    numbers = part_numbers(question)
    candidates = [(hit, Counter(lexical_terms(evidence_text(hit))))
                  for hit in hits if engine in hit["engine_scope"] and eligible_passage(hit, question)
                  and (manuals is None or hit["manual_id"] in manuals)]
    idf = {term: math.log(1 + len(candidates) / (1 + sum(term in tokens for _, tokens in candidates)))
           for term in terms}
    ranked = []
    for hit, tokens in candidates:
        found = terms & tokens.keys()
        if not found or (len(found) < min(2, len(terms))
                         and not (numbers and numbers.intersection(part_numbers(hit["text"])))):
            continue
        score = sum(idf[term] * (1 + math.log(tokens[term])) for term in found)
        ranked.append((score, hit))
    ranked.sort(key=lambda item: (-item[0], item[1]["manual_id"], item[1]["pdf_page"], item[1]["source_id"]))
    return prioritize_pages((hit for _, hit in ranked), question, topic, limit)


def prioritize_pages(hits, question, topic, limit):
    identifiers = part_numbers(question)

    def exact_ids(hit):
        if not identifiers:
            return 0
        found = part_numbers(hit["text"])
        return len(identifiers.intersection(found))

    def priority(hit):
        return (-exact_ids(hit), not characteristic_row(question, hit), not matches_reviewed_topic(hit, question))

    base = sorted(hits, key=priority)
    selected = unique_pages(base, limit)
    scores = {(hit["manual_id"], hit["pdf_page"]): (0, 0) for hit in selected}
    for hit in base:
        key = hit["manual_id"], hit["pdf_page"]
        if key in scores:
            scores[key] = max(scores[key], (exact_ids(hit), phrase_score(topic, evidence_text(hit))))
    # A word sequence can prioritize a known component without evicting a
    # strong semantic hit for a paraphrased or numerically qualified question.
    def page_priority(hit):
        exact, phrase = scores[hit["manual_id"], hit["pdf_page"]]
        return (-exact, not characteristic_row(question, hit), not matches_reviewed_topic(hit, question), -phrase)

    return sorted(selected, key=page_priority)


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
        question = expand_manual_abbreviations(question)
        if self.fault_path.is_file():
            names = fault_types(self.fault_path)
            return FAULT_CODES.sub(lambda m: f"{m[0]} {names.get(m[0].upper(), '')}", question)
        return question

    def search(self, fleet_id, engine, question, *, mode="hybrid", limit=5, manual_ids=None):
        if not question.strip() or engine not in {e for manual in MANUALS.values() for e in manual.engines}:
            return []
        question = self._expand(question.strip())
        manuals = requested_manuals(question)
        if manual_ids is not None:
            scope = set(manual_ids)
            manuals = scope if manuals is None else scope & manuals
            if not manuals:
                return []
        if self.local:
            corpus = self._local_corpus()
            if manual_ids is not None:
                corpus = [hit for hit in corpus if hit["manual_id"] in manuals]
            return rank(corpus, engine, question, limit)
        version = self._version(fleet_id, engine)
        if version is None:
            return []
        key_context = (fleet_id, engine, version, MODEL_REVISION, "rrf-words-8-part-match",
                       mode, limit, " ".join(question.casefold().split()))
        if manual_ids is not None:
            key_context += (sorted(manuals),)
        key = "manual-search:" + hashlib.sha256(json.dumps(key_context, ensure_ascii=False).encode()).hexdigest()
        try:
            cached = self.cache.get(key)
            if cached is not None:
                return json.loads(cached)
        except RedisError:
            LOG.info("manual_search_cache_unavailable")

        topic = topical_question(question)
        terms = set(lexical_terms(topic))
        if not terms:
            return []
        sparse_query = sparse(topic, query=True)
        engine_filter = scope_filter(engine)
        if manuals is not None:
            engine_filter.must.append(models.FieldCondition(key="manual_id", match=models.MatchAny(any=sorted(manuals))))
        count = max(limit * 5, 20)
        params = {"collection_name": f"manuals_{version}", "limit": count,
                  "query_filter": engine_filter, "with_payload": True}
        if mode == "hybrid":
            try:
                query_vector = next(vectors([topic], query=True)).tolist()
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
        numbers = part_numbers(question)
        candidates = [
            point.payload for point in points if point.payload and eligible_passage(point.payload, question)
            and (matches_reviewed_topic(point.payload, question) or overlap(terms, point.payload)
                 or (numbers and numbers.intersection(part_numbers(point.payload["text"]))))
        ]
        candidates.extend(hit for hit in self._reviewed(version, engine) if matches_reviewed_topic(hit, question)
                          and (manuals is None or hit["manual_id"] in manuals))
        hits = prioritize_pages(candidates, question, topic, limit)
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
        return [hit for hit in self._page_windows(fleet_id, engine, pages) if hit.get("quality") == "text_layer"]

    def _page_windows(self, fleet_id, engine, pages):
        if self.local:
            candidates = self._local_corpus()
        else:
            version = self._version(fleet_id, engine)
            if version is None:
                return []
            criteria = scope_filter(engine)
            grouped = defaultdict(list)
            for manual, page, digest in sorted(pages):
                grouped[manual, digest].append(page)
            criteria.should = [
                models.Filter(must=[
                    models.FieldCondition(key="manual_id", match=models.MatchValue(value=manual)),
                    models.FieldCondition(key="pdf_page", match=models.MatchAny(any=numbers)),
                    models.FieldCondition(key="source_sha256", match=models.MatchValue(value=digest)),
                ]) for (manual, digest), numbers in grouped.items()
            ]
            candidates = []
            offset = None
            while True:
                points, offset = self.client.scroll(f"manuals_{version}", scroll_filter=criteria, limit=128,
                                                    offset=offset, with_payload=True, with_vectors=False)
                candidates.extend(point.payload for point in points if point.payload)
                if offset is None:
                    break
        return [hit for hit in candidates if engine in hit["engine_scope"] and hit.get("text")
                and (hit["manual_id"], hit["pdf_page"], hit["source_sha256"]) in pages and valid_layout(hit)]

    def reader_passages(self, fleet_id, engine, hits, question, *, limit=12):
        """Keep ranked anchors, complementary windows and page continuations independently citable."""
        if limit <= 0:
            return []
        limit = min(limit, 16)
        unique = {}
        for hit in hits:
            if hit.get("source_sha256") and engine in hit["engine_scope"]:
                unique.setdefault(hit["source_id"], hit)
        # Callers may append raw windows to the hybrid page ranking.
        # A second window on an existing page does not earn another anchor slot.
        anchors = []
        seen_pages = set()
        for hit in unique.values():
            key = hit["manual_id"], hit["pdf_page"], hit["source_sha256"]
            if key not in seen_pages:
                anchors.append(hit)
                seen_pages.add(key)
            if len(anchors) == min(5, limit):
                break
        pages = {(hit["manual_id"], page, hit["source_sha256"]) for hit in anchors
                 for page in range(max(1, hit["pdf_page"] - 1), hit["pdf_page"] + 2)}
        if not pages:
            return []
        windows = {hit["source_id"]: hit for hit in self._page_windows(fleet_id, engine, pages)
                   if hit.get("quality") in {"image_verified", "text_layer"}}
        by_page = defaultdict(list)
        for hit in windows.values():
            by_page[hit["manual_id"], hit["pdf_page"], hit["source_sha256"]].append(hit)
        terms = set(lexical_terms(question))
        ranked = {}
        context = []
        lower_anchors = []
        for anchor in anchors:
            if anchor["source_id"] not in windows:
                continue
            hit = windows[anchor["source_id"]]
            if len(ranked) < max(1, min(5, limit - 2)):
                ranked[hit["source_id"]] = hit
            else:
                lower_anchors.append(hit)
            connected = reader_neighbors(hit, by_page)
            def relevance(other):
                found = terms.intersection(lexical_terms(other["text"]))
                return (-len(found), other["source_id"])

            cross = sorted((n for n in connected if n["pdf_page"] != hit["pdf_page"]), key=relevance)
            on_page = sorted((n for n in connected if n["pdf_page"] == hit["pdf_page"]), key=relevance)
            others = by_page[hit["manual_id"], hit["pdf_page"], hit["source_sha256"]]
            complementary = [n for n in others if n["source_id"] != hit["source_id"] and n["quality"] == "text_layer"
                             and terms.intersection(lexical_terms(n["text"]))]
            same = list({n["source_id"]: n for n in [*on_page, *sorted(complementary, key=relevance)]}.values())
            context.append([*cross[:1], *same[:1], *cross[1:], *same[1:]])
        # Keep the strongest page's two different kinds of supporting evidence, then
        # give every other anchor a turn before taking additional windows from any page.
        first = context[0][:2] if context else []
        if context:
            context[0] = context[0][len(first):]
        rest = [group[i] for i in range(max(map(len, context), default=0)) for group in context if i < len(group)]
        for hit in [*first, *lower_anchors, *rest]:
            ranked.setdefault(hit["source_id"], hit)
        return list(ranked.values())[:limit]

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
