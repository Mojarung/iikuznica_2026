"""Conservative extraction of complete quantitative statements from indexed PDF prose."""

import re
from decimal import Decimal
from functools import lru_cache

from app.agent.evidence import ENGINE, POSITION_CLAUSE, POSITION_QUESTION, SHORT_ENGINE, TRAVEL, mentioned_engines
from app.knowledge.catalog import MANUALS, applicable_engines, reviewed_passages
from app.knowledge.retrieve import lexical_terms


# A parameter and the unit in its predicate must express the same physical quantity.
DIMENSIONS = (
    (r"зазор|диаметр|расстояни|толщин|износ|биени|прогиб|длин|ход|глубин|высот|ширин|люфт", r"мм|см|мкм"),
    (r"температур", r"[°º]\s*[СC]"),
    (r"давлен", r"МПа|кПа|бар"),
    (r"момент", r"Н\s*[·⋅*]?\s*м"),
    (r"усили|сил[аыуе]", r"кН|Н"),
    (r"частот|оборот", r"об/мин|мин[-−]1|мин⁻¹"),
    (r"масс", r"кг|г"),
    (r"напряжени", r"В"),
    (r"объ[её]м|[её]мкост", r"мл|л"),
)
DIMENSIONS = tuple((re.compile(rf"\b(?:{name})[а-яё]*\b", re.I),
                    re.compile(unit, re.I)) for name, unit in DIMENSIONS)
NUMBER = r"[−-]?\d+(?:[.,]\d+)?"
UNIT = "|".join(f"(?:{unit.pattern})" for _, unit in DIMENSIONS)
PREDICATE = re.compile(
    r"(?P<subject>[А-ЯЁ][а-яё\s-]{5,175}?)\s+"
    r"(?P<relation>не\s+долж\w*\s+превышать|не\s+превыша[ею]т|"
    r"долж\w*\s+(?:быть|составлять|находиться)|допуска(?:ется|ются)|составля(?:ет|ют)|рав(?:ен|на|но|ны))\s+"
    r"(?P<bound>не\s+(?:более|менее|выше|ниже)|(?:в\s+пределах|от))?\s*"
    rf"(?P<first>{NUMBER})(?:\s*(?P<op>[-–—…±]|\.\.\.|до)\s*(?P<last>{NUMBER}))?\s*"
    rf"(?P<unit>(?i:{UNIT}))"
    r"(?P<condition>\s+(?:при|после|перед|на)\s+[а-яёА-ЯЁ\s-]{3,75})?\."
)
NUMBERED_POSITION = re.compile(r"\b(?:позици\w*|поз\.)\s*(\d{1,3})\b", re.I)
OPTION_BLOCK = re.compile(
    r"^(?:\d+(?:\.\d+)*[.)]?\s+)?(?P<header>[А-ЯЁ][^.!?:;]{25,540}):\s*\n"
    r"(?P<options>(?:[–•-][ \t]+для\s+[^;.!?]{5,160}(?:;\s*\n|\.\s*$)){2,8})", re.M | re.I,
)
OPTION_RANGE = re.compile(
    r"[–•-][ \t]+для\s+(?P<part>[^–—\n;]{4,120})[–—]\s*от\s*"
    rf"(?P<minimum>{NUMBER})\s+до\s+(?P<maximum>{NUMBER})\s+(?P<unit>{UNIT})[;.]", re.I,
)
FILLER = set(lexical_terms(
    "чему равен равно равна равны составляет составлять составляют быть сколько "
    "каков каковы какова какая какую какой каких укажите подскажите скажи напомните "
    "руководство руководству значение величина пределы диапазон норма норматив "
    "значения пожалуйста двигатель мотор градусах миллиметрах РЭ допускается допустимый"
))
GENERIC = set(lexical_terms(
    "между величина размер верхний нижний предельный допустимый внутренний наружный "
    "номинальный максимальный минимальный отверстие ось отверстий центры поверхность "
    "холодный прогретый работающий сборе нормальный рабочий"
))
CONTEXT = re.compile(
    r"обкатк\w*|холодн\w*|прогрет\w*|холост\w*|номинальн\w*|аварийн\w*|"
    r"кратковременн\w*|ремонтн\w*\s+размер\w*|ранн\w*\s+лет\s+выпуска", re.I,
)
CONDITIONAL_PREFIX = re.compile(
    r"(?:^|[.!?]\s+)(?:Для\s+(?:двигател|модификац|вариант)|При\s+|Если\s+|"
    r"В\s+случае|Исключени)[^.!?]{0,230}[.:]\s*$", re.I,
)
EXCEPTION = re.compile(r"\s*(?:Кроме|Однако|Исключени|За\s+исключением|В\s+остальных)\b", re.I)
REQUESTS_LIMIT = re.compile(r"\b(?:допустим|допуска|норматив|норм[аыеу]\b|предел)", re.I)
INFLECTION_VARIANTS = {"крышек": "крышк", "фланец": "фланц"}


@lru_cache(maxsize=None)
def _known_digests(manual_id):
    return {passage.digest for _, passage in reviewed_passages(manual_id)}


def _applicable(hit, engine):
    manual = MANUALS.get(hit.get("manual_id"))
    text, page = hit.get("text"), hit.get("pdf_page")
    if not (manual and engine in manual.engines and engine in hit.get("engine_scope", ())
            and hit.get("quality") == "text_layer" and hit.get("source_id")
            and hit.get("source_sha256") in _known_digests(manual.id)
            and isinstance(page, int) and 1 <= page <= manual.pages and isinstance(text, str)):
        return False
    context = f"{hit.get('section', '')}\n{text}"
    return (not mentioned_engines(context) - {engine}
            and engine in applicable_engines(manual, context, page))


def _terms(text):
    # Common workshop abbreviations retain their component meaning in both the query and the claim.
    text = re.sub(r"\bож\b", "охлаждающая жидкость", text, flags=re.I)
    text = re.sub(r"\bколенвал(?:а|у|ом|е|ов|ы)?\b", "коленчатый вал", text, flags=re.I)
    text = re.sub(r"\bраспредвал(?:а|у|ом|е|ов|ы)?\b", "распределительный вал", text, flags=re.I)
    text = re.sub(r"\bмежосев\w*\b", "между осями", text, flags=re.I)
    return {INFLECTION_VARIANTS.get(term, term) for term in lexical_terms(text)} - FILLER


def _is_start(before):
    if not before.strip() or re.search(r"[.!?]\s+$", before):
        return True
    return before.endswith("\n") and before.rstrip().splitlines()[-1].isupper()


def _statements(hit, engine, query_terms, dimension, wants_limit):
    parameter, unit = dimension
    text = hit["text"]
    for match in PREDICATE.finditer(text):
        subject = match["subject"]
        # A heading or sentence tail must never become part of the subject.
        if any(line.isupper() for line in subject.splitlines()) or len(subject.split()) > 21:
            continue
        if not _is_start(text[:match.start()]) or not unit.fullmatch(match["unit"]):
            continue
        if (wants_limit and not match["bound"] and not match["last"] and not REQUESTS_LIMIT.search(subject)
                and not re.search(r"долж|превыш", match["relation"])):
            continue
        if engine not in applicable_engines(MANUALS[hit["manual_id"]], match[0], hit["pdf_page"]):
            continue
        heads = list(parameter.finditer(subject))
        if len(heads) != 1 or any(other.search(subject) for other, _ in DIMENSIONS if other != parameter):
            continue
        # Permit modifiers of the measured quantity, e.g. "осевой зазор", but no previous clause.
        if len(subject[:heads[0].start()].split()) > 2 or re.search(
            r"\b(?:котор\w*|его|ее|её|эт\w*|их|друг\w*|остальн\w*)\b", subject, re.I
        ):
            continue
        claim_terms = _terms(subject + (match["condition"] or ""))
        if query_terms != claim_terms or not (claim_terms - _terms(heads[0][0]) - GENERIC):
            continue
        if _terms(" ".join(CONTEXT.findall(hit.get("section", "")))) - query_terms:
            continue
        if CONDITIONAL_PREFIX.search(text[:match.start()]) or EXCEPTION.match(text[match.end():]):
            continue
        if match["bound"] in {"от", "в пределах"} and not match["last"]:
            continue
        if match["last"]:
            first, last = (Decimal(match[key].replace(",", ".").replace("−", "-"))
                           for key in ("first", "last"))
            if (match["op"] == "±" and last < 0) or (match["op"] != "±" and last < first):
                continue
        # Oil pressure alone has no single operating regime.
        if parameter.search("давление") and re.search(r"\bмасл\w*", subject, re.I):
            if not re.search(r"холост|номинальн|обкатк", match[0], re.I):
                continue
        first_line = text.count("\n", 0, match.start()) + 1
        last_line = first_line + match[0].count("\n")
        yield hit | {"quote": match[0], "quoted_lines": [first_line, last_line]}


def _option_statements(hit, engine, question, dimension, position):
    parameter, unit = dimension
    query_terms = _terms(question)
    for block in OPTION_BLOCK.finditer(hit["text"]):
        header = block["header"]
        if not parameter.search(header) or (POSITION_QUESTION.search(question) and not POSITION_CLAUSE.search(header)):
            continue
        if _terms(" ".join(CONTEXT.findall(question))) != _terms(" ".join(CONTEXT.findall(header))):
            continue
        if engine not in applicable_engines(MANUALS[hit["manual_id"]], block[0], hit["pdf_page"]):
            continue
        choices = list(OPTION_RANGE.finditer(block["options"]))
        if len(choices) != len(re.findall(r"^[–•-][ \t]+для", block["options"], re.M | re.I)):
            continue
        for option in choices:
            parts = re.split(r"\s+и\s+", option["part"], flags=re.I)
            mentioned = next((part for part in parts if position in re.findall(r"\b\d+\b", part)), "")
            name = _terms(re.sub(r"\d+", "", mentioned))
            if not name or not name <= query_terms or not unit.fullmatch(option["unit"]):
                continue
            minimum, maximum = (Decimal(option[key].replace(",", ".").replace("−", "-"))
                                for key in ("minimum", "maximum"))
            if minimum > maximum:
                continue
            quote = block[0].rstrip()
            first_line = hit["text"].count("\n", 0, block.start()) + 1
            evidence = hit | {"quote": quote, "quoted_lines": [first_line, first_line + quote.count("\n")]}
            yield f"«{' '.join(header.split())}:»\n\n«{' '.join(option[0].split())}»", evidence


def extract_norm_reply(engine, question, candidates):
    """Return one unambiguous verbatim claim, retaining the text-layer provenance."""
    if TRAVEL.search(question) or mentioned_engines(question) - {engine}:
        return None
    question = ENGINE.sub(" ", SHORT_ENGINE.sub(" ", question))
    dimensions = [item for item in DIMENSIONS if item[0].search(question)]
    if len(dimensions) != 1:
        return None
    query_terms = _terms(question)
    wants_limit = bool(REQUESTS_LIMIT.search(question))
    claims = {}
    positions = set(NUMBERED_POSITION.findall(question))
    options = {}
    for hit in candidates:
        if _applicable(hit, engine):
            for source in _statements(hit, engine, query_terms, dimensions[0], wants_limit):
                claims.setdefault(" ".join(source["quote"].split()).casefold(), source)
            if wants_limit and len(positions) == 1:
                for text, source in _option_statements(hit, engine, question, dimensions[0], next(iter(positions))):
                    options.setdefault(" ".join(text.split()).casefold(), (text, source))
    if options:
        if claims or len(options) != 1:
            return None
        text, source = next(iter(options.values()))
        return {"kind": "evidence", "subject": "extracted_norm", "text": text, "evidence": [source]}
    if len(claims) != 1:
        return None
    source = next(iter(claims.values()))
    return {"kind": "evidence", "subject": "extracted_norm",
            "text": f"Цитата из руководства. «{source['quote']}»", "evidence": [source]}
