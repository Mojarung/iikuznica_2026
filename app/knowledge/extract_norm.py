"""Conservative extraction of complete quantitative statements from indexed PDF prose."""

import re
from decimal import Decimal
from functools import lru_cache
from itertools import groupby
from uuid import NAMESPACE_URL, uuid5

from app.agent.evidence import ENGINE, POSITION_CLAUSE, POSITION_QUESTION, SHORT_ENGINE, TRAVEL, mentioned_engines
from app.knowledge.catalog import MANUALS, applicable_engines, reviewed_passages
from app.knowledge.ingest import EXTRACTOR, MODEL_LABEL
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
INFLECTION_VARIANTS = {"крышек": "крышк", "прокладок": "прокладк", "фланец": "фланц"}
SPRING_FREE = re.compile(r"\b(?:в\s+свободн\w*\s+состояни\w*|свободн\w*\s+длин\w*|без\s+нагрузки)\b", re.I)
SPRING_LOADED = re.compile(r"\b(?:в\s+нагруженн\w*\s+состояни\w*|под\s+нагрузкой|под\s+действием\s+осевой\s+силы|"
                           r"при\s+(?:деформации|осевой\s+силе))\b", re.I)
SPRING_INSTANCE = re.compile(r"\b(?:фактическ\w*|измеренн\w*|мо[йеяё]\w*|эт(?:ой|ого)\s+пружин\w*|"
                             r"допустим\w*|без\s+ремонта|\d+(?:[,.]\d+)?\s*(?:кгс|н))\b", re.I)
PART_CODE = r"\d{2,6}[.-]\d{5,9}(?:[-–—][А-ЯЁA-Z0-9]{1,3}|[ \t]+[А-ЯЁA-Z]\d{0,2})?"
PART_NUMBER = re.compile(rf"(?<![\w.-]){PART_CODE}(?![\w.-])", re.I)
SPRING_POSITION = re.compile(r"\b(наружн|внутренн|верхн|нижн|лев|прав)[а-яё]*\b", re.I)
SPRING_BEFORE_PART = re.compile(rf"{SPRING_POSITION.pattern}\s+(?:пружин\w*\s+)?$", re.I)
TABLE_REFERENCE = re.compile(r"\b(?:таблиц\w*|табл\.)\s+(\d+(?:\.\d+)*)", re.I)
PARTS_OPERATION = re.compile(r"\b(установк|сняти)\w*\b", re.I)
PARTS_POSITIONS = re.compile(r"\b(?:позиц\w*|поз\.)\s*(?:№\s*)?(\d+(?:\s*(?:,|и)\s*\d+){1,5})", re.I)
PARTS_MODULE = re.compile(r"^(?P<operation>Установка|Снятие)\s+(?P<assembly>[^.\n]{8,105})$", re.I | re.M)
PARTS_HEADER = re.compile(r"^Таблица\s+\d+\s+Запасные части\s*\nНаименование\s+Обозначение/Код\s+Количество[^\n]*$", re.I | re.M)
PARTS_ROW = re.compile(
    r"(?P<item>[^\n()]{5,110})\s+\(поз\.\s*(?P<position>\d+)\)\s+"
    r"(?P<part>\d{3,7}\.\d{5,8}(?:-\d{1,3})?)\s+(?P<count>\d+)\s+шт\.?", re.I,
)
SPRING_TABLE = re.compile(
    r"^Таблица[ \t]+(?P<number>\d+(?:\.\d+)*)[ \t]*[–—-][^\n]*\bпружин\w*[^\n]*\n"
    r"Обозначение\s+Наименование\s+Материал\s+"
    r"Длина\s+[lℓ]\s+в\s+свободном\s+состоянии\s+по\s+черт[её]жу,?\s+мм\s+"
    r"Осевая\s+сила\s+пружины\s+по\s+черт[её]жу,?\s+F\s*\(кгс\)\s+"
    r"Длина\s+[lℓ][1₁]\s+при\s+деформации\s+под\s+действием\s+осевой\s+силы,?\s+мм\s+"
    r"по\s+черт[её]жу\s+допустимая\s+без\s+ремонта\s+1\s+2\s+3\s+4\s+5\s+6\s+7[ \t]*\n",
    re.I | re.M,
)
SPRING_CELL = r"\d+(?:[,.]\d+)?(?:[ \t]*[-–—…][ \t]*\d+(?:[,.]\d+)?)?"
SPRING_ROW = re.compile(
    rf"(?P<code>{PART_CODE})(?![\w.-])[ \t]+(?:[-–—][ \t]+)?"
    r"(?P<name>Пружина[а-яё \t-]*(?:\n[а-яё][а-яё \t-]*){0,4}?)\n"
    r"(?:Проволока|Сталь)\b[^\n]*\n"
    rf"(?:(?!{PART_CODE}|(?:Продолжение\s+)?Таблица\b)(?=[^\n]*[а-яёa-z])[^\n]*\d[^\n]*\n){{0,4}}"
    rf"(?P<free>{SPRING_CELL})[ \t]+{SPRING_CELL}\s*\((?P<force>{SPRING_CELL})\)\s+"
    rf"(?P<loaded>{SPRING_CELL})[ \t]+{SPRING_CELL}(?=\n|$)", re.I,
)
PUMP_DELIVERY_REQUEST = re.compile(r"\bподач\w*\b", re.I)
PUMP_SPEED_REQUEST = re.compile(r"\b(?:оборот|частот)\w*\b", re.I)
PUMP_CAMSHAFT = re.compile(r"\bкулачков\w*\s+вал\w*\b", re.I)
PUMP_INSTANCE = re.compile(r"\b(?:фактическ\w*|измеренн\w*|наблюда\w*|замеренн\w*|мо[йеяё]\w*)\b", re.I)
PUMP_NOMINAL = re.compile(r"\bноминальн\w*\s+подач\w*\b", re.I)
PUMP_SPEED = r"\d{1,5}[ \t]*±[ \t]*\d{1,4}"
PUMP_DELIVERY_TABLE = re.compile(
    r"^Таблица[ \t]+(?P<number>\d+(?:\.\d+)*)(?P<caption>[^\n]*)\n"
    r"Модели\s+двигателей\s+Частота\s+вращения\s+кулачкового\s+вала\s+насоса,?\s+об\s*/\s*мин\s+"
    r"Величина\s+подачи,?\s+мм\s*(?:3|³|\^3)\s*/\s*цикл[ \t]*\n"
    rf"(?P<models>(?:{MODEL_LABEL}\n){{2,32}})"
    rf"(?P<speeds>(?:{PUMP_SPEED}\n){{2,32}})"
    rf"(?P<delivery>{SPRING_CELL}(?:\n{SPRING_CELL}){{1,31}})(?=\n|$)",
    re.I | re.M,
)
STARTER_REQUEST = re.compile(r"\bстартер\w*\b", re.I)
STARTER_CELL = r"\d+(?:[,.]\d+)?"
STARTER_TABLE = re.compile(
    r"^Таблица[ \t]+(?P<number>\d+(?:\.\d+)*)[ \t]*\n"
    rf"Характеристика[ \t]+стартера[ \t]+(?P<parts>{PART_CODE}(?:[ \t]+{PART_CODE})+)[ \t]*\n"
    rf"Номинальное[ \t]+напряжение,[ \t]*В[ \t]+(?P<voltage>{STARTER_CELL}(?:[ \t]+{STARTER_CELL})*)[ \t]*\n"
    rf"Номинальная[ \t]+мощность,[ \t]*кВт[ \t]+(?P<power>{STARTER_CELL}(?:[ \t]+{STARTER_CELL})*)[ \t]*(?=\n|$)",
    re.I | re.M,
)
RAIL_REQUEST = re.compile(r"\b(?:рамп\w*|топливопровод\w*\s+распределительн\w*)\b", re.I)
RAIL_INJECTOR_REQUEST = re.compile(
    rf"\bфорсунк\w*\s+(?:(?:фирмы|марки)\s+)?(?:«?(?P<maker>[а-яёa-z][\w-]*)»?\s+)?"
    rf"(?P<code>{PART_CODE})(?![\w-]|\.\d)", re.I,
)
RAIL_QUERY_NUMBER = re.compile(rf"(?<![\w.-]){PART_CODE}(?![\w-]|\.\d)", re.I)
RAIL_FITMENT = re.compile(rf"^На двигателях\s+(?P<engine>{MODEL_LABEL})\s+могут применяться:[ \t]*\n", re.I | re.M)
RAIL_BULLET = re.compile(r"(?m)^(?=[–—-][ \t]+)")
RAIL_REFERENCE = r"\d[0-9а-яёa-z.\-–—]*(?:[ \t]+[1-9]\d?(?=\)))?\)?"
RAIL_ALIAS = r"\((?!рис\.)[^()]+\)"
MANUFACTURER = r"(?:ф\.|ООО|ПАО|АО)"  # Followed by the original quoted name.
RAIL_OPTION = re.compile(
    rf"[–—-]\s+топливопровод\s+распределительный\s+с\s+форсунками\s+(?P<rail>{RAIL_REFERENCE})"
    rf"\s*(?P<rail_alias>{RAIL_ALIAS})?\s*{MANUFACTURER}\s*«(?P<rail_maker>[^«»]+)»"
    rf"\s*\(с\s+форсунками\s+(?P<injector>{RAIL_REFERENCE})\s*(?P<injector_alias>{RAIL_ALIAS})?"
    rf"\s*(?:{MANUFACTURER}\s*«(?P<injector_maker>[^«»]+)»\s*)?(?P<injector_close>\))?"
    r"\s*(?:\(рис\.\s*\d+\))?[.;]", re.I,
)
DESIGNATION_FOOTNOTE = re.compile(r"(?P<mark>[1-9]\d?)\)[ \t]+Обозначение\s+" + MANUFACTURER + r"\s*«[^«»\n]+»\.?", re.I)


@lru_cache(maxsize=None)
def _known_digests(manual_id):
    return {passage.digest for _, passage in reviewed_passages(manual_id)}


def _indexed_text(hit, engine):
    manual = MANUALS.get(hit.get("manual_id"))
    text, page = hit.get("text"), hit.get("pdf_page")
    return (manual and engine in manual.engines and engine in hit.get("engine_scope", ())
            and hit.get("quality") == "text_layer" and hit.get("source_id")
            and hit.get("source_sha256") in _known_digests(manual.id)
            and isinstance(page, int) and 1 <= page <= manual.pages and isinstance(text, str))


def _applicable(hit, engine):
    if not _indexed_text(hit, engine):
        return False
    context = f"{hit.get('section', '')}\n{hit['text']}"
    return (not mentioned_engines(context) - {engine}
            and engine in applicable_engines(MANUALS[hit["manual_id"]], context, hit["pdf_page"]))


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


def _table_identifier(text):
    return re.sub(r"[\t –—]+", "-", text).upper()


def _table_lines(first, windows, *, require_overlap=False):
    # Raw indexed windows have ordinal UUIDs. Retrieval order cannot establish table order.
    key = f"{EXTRACTOR}:{first['manual_id']}:{first['source_sha256']}:{first['pdf_page']}:"
    ids = [str(uuid5(NAMESPACE_URL, f"{key}{number}")) for number in range(64)]
    sequence = [first]
    if first["source_id"] in ids:
        for source_id in ids[ids.index(first["source_id"]) + 1:]:
            if source_id not in windows:
                break
            sequence.append(windows[source_id])
    entries = []
    previous, section = [], None
    for window in sequence:
        lines = window["text"].split("\n")
        # The normal extraction step advances 18 lines across a 24-line window.
        overlap = 6 if section == window.get("section") and len(previous) >= 6 and previous[-6:] == lines[:6] else 0
        if previous and require_overlap and not overlap:
            break
        entries.extend((window, index + 1, lines[index]) for index in range(overlap, len(lines)))
        previous, section = lines, window.get("section")
    return entries


def _table_sources(entries, text, start, end):
    first_line = text.count("\n", 0, start)
    last_line = text.count("\n", 0, end) + 1
    sources = []
    for _, group in groupby(entries[first_line:last_line], key=lambda entry: entry[0]["source_id"]):
        source_lines = list(group)
        hit, start, _ = source_lines[0]
        sources.append(hit | {"quote": "\n".join(line for _, _, line in source_lines),
                              "quoted_lines": [start, source_lines[-1][1]]})
    return sources


def _spring_table_claims(first, windows, requested, table_number, condition):
    entries = _table_lines(first, windows)
    text = "\n".join(line for _, _, line in entries)
    for table in SPRING_TABLE.finditer(text):
        if table_number and table["number"] != table_number:
            continue
        answers = {}
        offset, end = table.end(), table.end()
        while row := SPRING_ROW.match(text, offset):
            offset = row.end() + 1
            code = _table_identifier(row["code"])
            if code in requested:
                positions = set(SPRING_POSITION.findall(row["name"].casefold()))
                if code in answers or requested[code] and requested[code] not in positions:
                    answers.clear()
                    break
                value = f"{row[condition]} мм"
                if condition == "loaded":
                    value += f" при осевой силе {row['force']} кгс"
                answers[code] = value
                end = row.end()
        if answers.keys() != requested.keys():
            continue
        yield tuple(answers[code] for code in requested), _table_sources(entries, text, table.start(), end)


def extract_spring_dimensions_reply(engine, question, candidates):
    """Extract a specified length column for exactly two named factory spring parts."""
    if (not re.search(r"\bдлин\w*\b", question, re.I) or not re.search(r"\bпружин\w*\b", question, re.I)
            or SPRING_INSTANCE.search(question) or TRAVEL.search(question) or mentioned_engines(question) - {engine}):
        return None
    free, loaded = bool(SPRING_FREE.search(question)), bool(SPRING_LOADED.search(question))
    if free == loaded:
        return None
    condition = "free" if free else "loaded"
    requested = {}
    offset = 0
    for part in PART_NUMBER.finditer(question):
        position = SPRING_BEFORE_PART.search(question[offset:part.start()])
        requested[_table_identifier(part[0])] = position[1].casefold() if position else None
        offset = part.end()
    if len(requested) != 2:
        return None
    table_numbers = set(TABLE_REFERENCE.findall(question))
    if len(table_numbers) > 1:
        return None
    table_number = next(iter(table_numbers), None)
    hits = {hit["source_id"]: hit for hit in candidates if _applicable(hit, engine)}
    claims = {}
    for hit in hits.values():
        if SPRING_TABLE.search(hit["text"]):
            for values, sources in _spring_table_claims(hit, hits, requested, table_number, condition):
                claims.setdefault(values, sources)
    if len(claims) != 1:
        return None
    values, sources = next(iter(claims.items()))
    heading = "Длина в свободном состоянии по чертежу" if free else "Длина под действием осевой силы по чертежу"
    rows = "\n".join(f"- {code} — {value}" for code, value in zip(requested, values, strict=True))
    return {"kind": "evidence", "subject": "extracted_norm", "text": f"{heading}.\n\n{rows}", "evidence": sources}


def positioned_parts_request(question):
    positions = PARTS_POSITIONS.search(question)
    operations = {operation.lower() for operation in PARTS_OPERATION.findall(question)}
    wanted = re.search(r"\b(?:номер\w*|обозначени\w*|артикул\w*)\b", question, re.I)
    quantities = re.search(r"\b(?:сколько|количеств\w*)\b", question, re.I)
    if positions and len(operations) == 1 and wanted and quantities:
        return next(iter(operations)), tuple(dict.fromkeys(re.findall(r"\d+", positions[1])))
    return None


def extract_positioned_parts_reply(engine, question, candidates, request):
    operation, positions = request
    if len(positions) < 2 or TRAVEL.search(question) or mentioned_engines(question) - {engine}:
        return None
    requested = _terms(question)
    pages = {}
    for hit in candidates:
        if _indexed_text(hit, engine):
            key = hit["manual_id"], hit["pdf_page"], hit["source_sha256"]
            pages.setdefault(key, {})[hit["source_id"]] = hit
    claims = {}
    for windows in pages.values():
        for hit in windows.values():
            if not (module := PARTS_MODULE.search(hit["text"])):
                continue
            module_terms = _terms(module["assembly"])
            if not module["operation"].lower().startswith(operation) or not module_terms <= requested:
                continue
            entries = _table_lines(hit, windows, require_overlap=True)
            text = "\n".join(line for _, _, line in entries)
            for header in PARTS_HEADER.finditer(text):
                offset = header.end() + 1
                rows = {}
                while row := PARTS_ROW.match(text, offset):
                    position = row["position"]
                    if position in rows:
                        rows.clear()
                        break
                    rows[position] = row
                    offset = row.end() + 1
                if not set(positions) <= rows.keys():
                    continue
                selected = [rows[position] for position in positions]
                if not all(_terms(row["item"]) <= requested for row in selected):
                    continue
                values = tuple((row["part"], row["count"]) for row in selected)
                citations = (_table_sources(entries, text, module.start(), module.end())
                             + _table_sources(entries, text, header.start(), max(row.end() for row in selected)))
                claims.setdefault((module[0], values), citations)
    if len(claims) != 1:
        return None
    (module, values), evidence = next(iter(claims.items()))
    # A viewer opens one quote per source ID. Combine separate excerpts only when they
    # are both contained in the same window, retaining original intermediate lines.
    unique = {}
    for source in evidence:
        if previous := unique.get(source["source_id"]):
            first = min(previous["quoted_lines"][0], source["quoted_lines"][0])
            last = max(previous["quoted_lines"][1], source["quoted_lines"][1])
            quote = "\n".join(source["text"].splitlines()[first - 1:last])
            source = source | {"quote": quote, "quoted_lines": [first, last]}
        unique[source["source_id"]] = source
    lines = [f"- Позиция {position} — {part}, {count} шт." for position, (part, count) in zip(positions, values, strict=True)]
    return {"kind": "evidence", "subject": "parts_table", "text": f"{module}.\n\n" + "\n".join(lines),
            "evidence": list(unique.values())}


def extract_pump_delivery_reply(engine, question, candidates):
    """Use only an exact, fully aligned model row in a nominal pump delivery table."""
    if (not all(pattern.search(question) for pattern in (PUMP_DELIVERY_REQUEST, PUMP_SPEED_REQUEST, PUMP_CAMSHAFT))
            or not re.search(r"\b(?:насос\w*|тнвд)\b", question, re.I) or PUMP_INSTANCE.search(question)
            or TRAVEL.search(question) or mentioned_engines(question) - {engine}):
        return None
    wanted = set(TABLE_REFERENCE.findall(question))
    if len(wanted) > 1:
        return None
    model = _table_identifier(engine)
    # The comparison has other models by definition. Verify origin/scope, then match the row exactly.
    windows = {hit["source_id"]: hit for hit in candidates if _indexed_text(hit, engine)}
    claims = {}
    for hit in windows.values():
        if not re.search(r"(?m)^Таблица[ \t]+\d", hit["text"]):
            continue
        entries = _table_lines(hit, windows, require_overlap=True)
        text = "\n".join(line for _, _, line in entries)
        for table in PUMP_DELIVERY_TABLE.finditer(text):
            if wanted and table["number"] not in wanted:
                continue
            preceding = text[:table.start()].splitlines()[-3:]
            cue = next((i for i, line in enumerate(preceding) if PUMP_NOMINAL.search(line)), None)
            if cue is None and not PUMP_NOMINAL.search(table["caption"]):
                continue
            models = [_table_identifier(label) for label in table["models"].splitlines()]
            speeds, deliveries = (table[key].splitlines() for key in ("speeds", "delivery"))
            if not (len(models) == len(speeds) == len(deliveries) == len(set(models)) and model in models):
                continue
            row = models.index(model)
            start = table.start() if cue is None else table.start() - sum(len(line) + 1 for line in preceding[cue:])
            claims.setdefault((table["number"], speeds[row], deliveries[row]),
                              _table_sources(entries, text, start, table.end()))
    if len(claims) != 1:
        return None
    (number, speed, delivery), sources = next(iter(claims.items()))
    return {"kind": "evidence", "subject": "extracted_norm", "evidence": sources,
            "text": (f"Для {engine} по таблице {number}. Частота вращения кулачкового вала насоса — {speed} об/мин. "
                     f"Номинальная подача — {delivery} мм³/цикл.")}


def extract_starter_specs_reply(engine, question, candidates):
    """Resolve the requested starter fields by the exact part heading."""
    fields = {
        key: (label, unit) for key, label, unit, terms in (
            ("voltage", "Номинальное напряжение", "В", r"\bнапряжен\w*\b"),
            ("power", "Номинальная мощность", "кВт", r"\bмощност\w*\b"),
        ) if re.search(terms, question, re.I)
    }
    if (not fields or not STARTER_REQUEST.search(question) or PUMP_INSTANCE.search(question)
            or TRAVEL.search(question) or mentioned_engines(question) - {engine}):
        return None
    identifiers = {_table_identifier(part[0]) for part in PART_NUMBER.finditer(question)}
    wanted = set(TABLE_REFERENCE.findall(question))
    if len(identifiers) != 1 or len(wanted) > 1:
        return None
    identifier = next(iter(identifiers))
    claims = {}
    for hit in candidates:
        if not _indexed_text(hit, engine):
            continue
        for table in STARTER_TABLE.finditer(hit["text"]):
            if wanted and table["number"] not in wanted:
                continue
            parts = [_table_identifier(part[0]) for part in PART_NUMBER.finditer(table["parts"])]
            if identifier not in parts or len(parts) != len(set(parts)):
                continue
            index = parts.index(identifier)
            values = {}
            for field in fields:
                cells = table[field].split()
                if len(cells) == len(parts):
                    values[field] = cells[index]
                elif (len(cells) == 1 and field == "voltage"
                      and "nominal_voltage" in hit.get("table_shared_fields", ())):
                    values[field] = cells[0]
            if values.keys() != fields.keys():
                continue
            first = hit["text"].count("\n", 0, table.start()) + 1
            quote = table[0]
            claims.setdefault((table["number"], tuple(values.values())), hit | {
                "quote": quote, "quoted_lines": [first, first + quote.count("\n")],
            })
    if len(claims) != 1:
        return None
    (number, values), source = next(iter(claims.items()))
    lines = "\n".join(f"- {label} — {value} {unit}" for (label, unit), value in zip(fields.values(), values, strict=True))
    return {"kind": "evidence", "subject": "extracted_norm", "evidence": [source],
            "text": f"Стартер {identifier}, таблица {number}.\n\n{lines}"}


def _designation(token, alias, footnotes):
    if PART_NUMBER.fullmatch(token):
        return _table_identifier(token), None
    if not alias or not token.endswith(")"):
        return None
    # An alias after the reference distinguishes a footnote suffix from the closing parenthesis of the list item.
    matches = []
    for marker in footnotes:
        if token.endswith(marker + ")"):
            code = token[:-(len(marker) + 1)].rstrip()
            if PART_NUMBER.fullmatch(code):
                matches.append((_table_identifier(code), marker))
    return matches[0] if len(matches) == 1 else None


def _rail_options(text, footnotes):
    prefix, *bullets = RAIL_BULLET.split(text)
    if prefix.strip() or not bullets:
        return None
    options = []
    for bullet in bullets:
        match = RAIL_OPTION.fullmatch(" ".join(bullet.split()))
        if not match:
            return None
        rail = _designation(match["rail"], match["rail_alias"], footnotes)
        injector = _designation(match["injector"], match["injector_alias"] and match["injector_close"], footnotes)
        if not rail or not injector or rail[0] == injector[0]:
            return None
        options.append((match["rail_maker"], rail, match["injector_maker"], injector))
    return options


def _literal_window(hit):
    return hit | {"quote": hit["text"], "quoted_lines": [1, len(hit["text"].splitlines())]}


def extract_fuel_rail_catalogue_reply(engine, question, candidates):
    """List applicable rail designations for an exact injector reference in a single-model source."""
    if (not RAIL_REQUEST.search(question) or PUMP_INSTANCE.search(question) or TRAVEL.search(question)
            or re.search(r"\b(?:у меня|на (?:этой|конкретн\w*) машин\w*)\b", question, re.I)
            or mentioned_engines(question) - {engine}):
        return None
    requests = list(RAIL_INJECTOR_REQUEST.finditer(question))
    if len(requests) != 1:
        return None
    request, = requests
    injector_code = _table_identifier(request["code"])
    if {_table_identifier(part[0]) for part in RAIL_QUERY_NUMBER.finditer(question)} != {injector_code}:
        return None
    injector_maker = (request["maker"] or "").casefold()
    wants_pair = bool(re.search(r"\bдве\s+(?:топливн\w*\s+)?рамп\w*\b", question, re.I))
    hits = [hit for hit in candidates if _indexed_text(hit, engine)]
    footnote_pages = {}
    for hit in hits:
        if note := DESIGNATION_FOOTNOTE.fullmatch(hit["text"]):
            key = hit["manual_id"], hit["pdf_page"], hit["source_sha256"]
            footnote_pages.setdefault(key, {}).setdefault(note["mark"], {})[hit["text"]] = hit
    claims = {}
    for hit in hits:
        if hit["engine_scope"] != [engine] or mentioned_engines(hit["text"]) - {engine}:
            continue
        fitments = list(RAIL_FITMENT.finditer(hit["text"]))
        if len(fitments) != 1 or _table_identifier(fitments[0]["engine"]) != _table_identifier(engine):
            continue
        key = hit["manual_id"], hit["pdf_page"], hit["source_sha256"]
        footnotes = {marker: next(iter(notes.values())) for marker, notes in footnote_pages.get(key, {}).items()
                     if len(notes) == 1}
        options = _rail_options(hit["text"][fitments[0].end():], footnotes)
        if options is None:
            continue
        matching = [(maker, rail) for maker, rail, maker_of_injector, injector in options if injector[0] == injector_code
                    and (not injector_maker or injector_maker == (maker_of_injector or "").casefold())]
        variants = tuple((maker, rail[0]) for maker, rail in matching)
        if not variants or (wants_pair and len(variants) != 2) or len({part for _, part in variants}) != len(variants):
            continue
        markers = {part[1] for _, rail, _, injector in options for part in (rail, injector) if part[1] is not None}
        claims.setdefault(variants, [_literal_window(source) for source in [hit, *(footnotes[m] for m in sorted(markers))]])
    if len(claims) != 1:
        return None
    variants, sources = next(iter(claims.items()))
    lines = "\n".join(f"- {maker} — {part}" for maker, part in variants)
    return {"kind": "evidence", "subject": "extracted_norm", "evidence": sources,
            "text": f"По руководству для {engine} с форсунками {injector_code} указаны топливные рампы.\n\n{lines}"}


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
