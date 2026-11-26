"""Select a complete, directly applicable operation with a stated method or condition."""

import math
import re
from collections import Counter

from app.agent.evidence import ENGINE, POSITION_QUESTION, SHORT_ENGINE, TRAVEL, mentioned_engines
from app.agent.quote_reader import compare_measured_difference
from app.knowledge.catalog import MANUALS, applicable_engines
from app.knowledge.extract_norm import CONDITIONAL_PREFIX, CONTEXT, EXCEPTION, _applicable, _indexed_text, _is_start, _terms


ACTIONS = (
    r"проверк\w*|провер\w*|контрол\w*|проконтрол\w*",
    r"измер\w*|замер\w*", r"установ\w*", r"замен\w*",
    r"снят\w*|сним\w*", r"отверн\w*|отворачи\w*",
    r"очист\w*|очища\w*", r"слив\w*|сли(?:ть|вают|вать)",
    r"затяж\w*|затяг\w*|затян\w*",
    r"собра\w*|сборк\w*|подсобра\w*|подсбор\w*",
)
ACTIONS = tuple(re.compile(rf"\b(?:{verb})\b", re.I) for verb in ACTIONS)
REQUEST = re.compile(r"\b(?:как(?:им|ой|ого|ую|ое|ие|их|ом|ая)?|чем|куда|посредством|порядок|последовательность)\b", re.I)
CASE = re.compile(r"\b(?:у\s+меня|мой|мо[её]м|моей|нашей|эт(?:ом|ой)\s+(?:тс|машин|автомобил)|"
                  r"неисправ\w*|подозрен\w*|диагноз\w*|застуч\w*|сломал\w*|F\d{2}|S-\d+)\b", re.I)
SEQUENCE = re.compile(r"\b(?:порядок|последовательност\w*|поэтапно|пошагово)\b", re.I)
STEP = re.compile(r"(?<!\w)[А-ЯЁ][^.!?;:|\t]{15,500}\.(?=\s|$)")
LIST = re.compile(r"(?P<header>[А-ЯЁ][а-яё\s-]{8,140}):"
                  r"(?P<items>(?:\n[–•-] [^.;:!?|]{5,250};){1,8}\n[–•-] [^.;:!?|]{5,250}\.)"
                  r"(?=\s|$)(?!\s*[–•-])")
COUNTS = {"два": 2, "три": 3, "четыре": 4, "пять": 5}
VALUE = re.compile(r"\d+(?:[.,]\d+)?(?:\s*[-–…±]\s*\d+(?:[.,]\d+)?)?\s*"
                   r"(?:мм|кПа|МПа|°\s*[СC]|Н\s*[·⋅]?\s*м|мин(?:ут[а-я]*)?|секунд[а-я]*)", re.I)
METHOD = re.compile(r"\b(?:при\s+помощи|с\s+помощью|посредством|по\s+|используя|"
                    r"руками|на\s+слух|щупом|ключом|манометром|индикатором|щуп\w*|следует|необходимо|"
                    r"через|пут[её]м|при\s+необходимости|до\s+(?:верхн|нижн)|предварительно)\b", re.I)
TOOL_REQUEST = re.compile(r"\b(?:чем|каким\s+(?:инструментом|прибором))\b", re.I)
TOOL_ANSWER = re.compile(r"\b(?:с\s+помощью|при\s+помощи|посредством|используя|по\s+\w*метру|"
                         r"щупом|ключом|манометром|индикатором|руками)\b", re.I)
INCOMPLETE = re.compile(r"\b(?:далее|ниже|выше|согласно|таблиц\w*|рис\w*|указанн\w*|"
                        r"следующ\w*|его|е[её]|данн\w*|этом|этой|затем\s+их)\b", re.I)
NOISE = _terms("каким способом чем пользоваться инструментом при помощи выполнить выполняется "
               "каком образом правильно порядок последовательность способ проводить произвести какой нужен")
ORIENTATION = re.compile(r"\b(?:как\s+с?ориентир\w*|в\s+какую\s+сторону|куда\s+направ\w*)\b", re.I)
ORDINALS = dict(zip(("перв", "втор", "трет", "четверт", "пят", "шест", "седьм", "восьм",
                     "девят", "десят", "одиннадцат", "двенадцат"), range(1, 13), strict=True))
ORDINALS["треть"] = 3
ORDINAL_GROUP = re.compile(
    r"\b(?P<ordinal>" + "|".join(ORDINALS) + r"|\d{1,2}[-–])(?:ый|ой|ого|его|ому|ему|ой|ую|й|го)\s+"
    r"(?P<label>[а-яё-]{4,})\b", re.I,
)
ORIENTATION_STATEMENT = re.compile(
    r"^[А-ЯЁ][^\n.;!?]{2,130}\b(?:сориентир|ориентир|располож)\w*"
    r"(?:(?![.;!?](?=\s|$)).|\n){20,580}[.;](?=\s|$)", re.M,
)
ORIENTATION_GROUP = re.compile(
    r"\bдля\s+(?P<numbers>\d{1,2}(?:\s*,\s*\d{1,2})+|\d{1,2}\s*[-–—]\s*\d{1,2})\s+"
    r"(?P<label>[а-яё-]{4,})(?P<direction>[^.;!?:]{1,150}?\bв\s+(?:одну|разн\w*|противоположн\w*|ту\s+же)\s+"
    r"сторон[уы])", re.I,
)
MATERIAL_REQUEST = re.compile(r"\bчем\s+(?:обрабатыва|обработ|смазыва|смаза|покры|промаз)\w*\b", re.I)
SURFACES_REQUEST = re.compile(r"\bкакие\s+(?:поверхност|участк)\w*\b", re.I)
SURFACE = re.compile(r"\b(?:резьб|поверхност|тор[це]|плоскост|фланц|кольц)\w*\b", re.I)
SURFACE_PART = re.compile(r"\b(?:болт|винт|гайк|шпиль|корпус|уплотн|крышк|пробк)\w*\b", re.I)
MATERIAL_STEP = re.compile(
    r"(?im)^(?:[-–•][ \t]+)?(?P<quote>(?:смазать|обработать|покрыть)\s+(?P<target>[^.!?:;]{12,250}?)\s+"
    r"(?:маслом|смазкой|герметиком|пастой|составом)(?:\s+[A-ZА-ЯЁ0-9]*\d[A-ZА-ЯЁ0-9-]*"
    r"(?:\s+по\s+ГОСТ\s+[\d-]+)?)?[.!](?=\s|$))",
)
MANUAL_FOOTER = re.compile(r"(?m)^Действительно:[ \t]+Все[ \t]+[\d-]+\nСтраница[ \t]+\d+\nРуководство по ремонту\b")
APPLICATION = re.compile(r"\b(?:нан(?:ося|еся|ести)|смазав|смазать|обработав|обработать|покрыв|покрыть)\b", re.I)
INSTALLATION = re.compile(r"(?m)^\d{1,2}[.)]\s+(?P<header>[А-ЯЁ][^\n:]{8,180}):\s*\n"
                          r"(?P<steps>(?:[-–•][ \t]+[^;.!?]{10,450}[;.]\s*(?:\n|$)){1,7})")
INSTALL_BULLET = re.compile(r"(?m)^[-–•][ \t]+(?P<instruction>(?:установ|встав|запрессу)\w*[^;.!?]{15,410}[;.])",
                            re.I)
INSTALL_LOCATION = re.compile(r"\b(?:установ|встав|запрессу)\w*(?:\s+[а-яё-]+){0,12}\s+(?:в|на|к)\s+[а-яё-]+", re.I)
CENTERING_STEP = re.compile(
    r"^\d{1,2}[.)]?[ \t]+Установить\s+(?P<assembly>[^,\n]{10,135}),\s*"
    r"центриру\w*\s+\w+\s+по\s+(?:\d{1,2}|одн\w*|дв[ауео]\w*|тр[иеё]\w*|четыр\w*)\s+"
    r"штифт\w*(?:\s*\(\d+\))?\s*(?:[Ø⌀]\s*|диаметром\s+)?\d+(?:[.,]\d+)?\s*мм,\s*"
    r"ввернув\s+[\s\S]{12,380}?\bпредварительно\s+от\s+руки\.", re.I | re.M,
)
ASSEMBLY_REMOVAL = re.compile(
    r"^(?P<assembly>[А-ЯЁ][а-яё \t-]{6,90})\s+может\s+быть\s+снят\w*\s+в\s+сборе\s+с\s+"
    r"[^.!?]{12,210}\.\s+Для\s+этого\s+(?:нужно|необходимо)\s+отвернуть\s+"
    r"(?=[^.!?]{0,200}\bключ\w*\b)(?=[^.!?]{0,200}\bболт\w*\b)[^.!?]{25,240}\.", re.I | re.M,
)
REPEATED_OPERATION = re.compile(r"\b(?:повторить|повторять|повторн\w*)\s+(?P<operation>[а-яё-]{3,40})\b", re.I)
RETRY_TIMING = re.compile(r"\b(?:когда|через\s+сколько|какой\s+интервал)\b", re.I)
ATTEMPT_COUNT = re.compile(r"\b(?P<count>\d{1,2}|одн\w*|дв[ауе]\w*|тр[иеё]\w*|четыр\w*|пят\w*|шест\w*)"
                           r"\s+попыт\w*\b", re.I)
RETRY_PROCEDURE = re.compile(
    r"\bЕсли[^.;!?]{3,160}?,\s*повторн\w*\s+[а-яё-]{3,40}\s+[^.;!?]{3,130}?"
    r"\b(?:спустя|через)\s+\d+(?:[,.]\d+)?(?:\s*[-–…]\s*\d+(?:[,.]\d+)?)?\s+"
    r"(?:мин\w*|сек\w*|с|час\w*)\.\s+Если\s+после\s+[^.;!?]{4,150}?,\s*"
    r"(?:следует|необходимо|нужно)\s+[^.;!?]{4,130}\.", re.I,
)
EQUIPMENT_MARKER = re.compile(r"\b(?P<state>[Бб]ез|[Сс])\s+(?P<name>[А-ЯЁA-Z][А-ЯЁA-Z0-9-]{1,20})\b")
TORQUE_STAGES = re.compile(
    r"^(?:\d+(?:\.\d+)*[.)]?\s+)?(?P<object>[А-ЯЁ][^\n.!?:;]{6,100}?)\s+долж\w*\s+быть\s+затянут\w*"
    r"(?P<order>[^.!?:;]{4,110}):\s*\n"
    r"[-–•]\s+предварительн\w*(?P<preliminary>[^.;!?]{6,160});\s*\n"
    r"[-–•]\s+окончательн\w*(?P<final>[^.;!?]{6,160})\.", re.M | re.I,
)
TORQUE_VALUE = re.compile(r"\b(?:от\s+)?\d+(?:,\d+)?(?:\s*(?:[-–…]|до)\s*\d+(?:,\d+)?)?\s*Н\s*[·⋅*]?\s*м\b", re.I)


SERVICE_LEVEL = re.compile(r"\bТО\s*[-–—]\s*(\d+)\b", re.I)
SERVICE_INCLUSION_REQUEST = re.compile(r"\b(?:входит\s+ли|включа\w*\s+ли|весь\s+перечень|все\s+операции)\b", re.I)
EARLY_SERVICE = re.compile(r"\b(?:до\s+очередн\w*|раньше\s+очередн\w*|досрочн\w*|не\s+дожидаясь)\b", re.I)
SERVICE_SECTION = re.compile(
    r"^(?P<heading>[^\n.]{6,110}ТЕХНИЧЕСКОЕ\s+ОБСЛУЖИВАНИЕ\s*\(ТО[-–—](?P<level>\d+)\))\s*\n"
    r"\d+[.)][ \t]+Выполнить\s+все\s+(?:операции|работы)\s+ТО[-–—](?P<included>\d+)\.\s*\n"
    r"\d+[.)][ \t]+Заменить\s+(?P<part>[^.?!]{12,170})\.\s*"
    r"(?P<exception>При\s+[^.?!]{10,250}\bне\s+дожидаясь\s+[^.?!]{12,150}\.)", re.M | re.I,
)
LENGTH_DIFFERENCE = re.compile(
    r"(?P<quote>Разница\s+в\s+длине\s+(?P<part>[^.!?]{4,110}?)\s+допускается\s+"
    r"не\s+более\s+\d+(?:[.,]\d+)?\s+мм\.)", re.I,
)
IDLE_CHECK = re.compile(
    r"^\d+[.)][ \t]+Двигатель\s+работает\s+[^.;!?]{8,110}\bхолостого\s+хода\s+"
    r"[^.;!?]{0,25}\d+[ \t]+мин(?:\s*[-−]1|⁻¹)\s*\.\s*"
    r"Проверить\s+герметичность\s+[^.;!?]{25,380}\.", re.M | re.I,
)


def _operation(text):
    return {i for i, pattern in enumerate(ACTIONS) if pattern.search(text)}


def _objects(text):
    for action in ACTIONS:
        text = action.sub(" ", text)
    return _terms(text) - NOISE


def _steps(text, sequence):
    for match in LIST.finditer(text):
        if not _is_start(text[:match.start()]) or not _operation(match["header"]) or INCOMPLETE.search(match[0]):
            continue
        start = match.start()
        if re.search(r"\d", match["items"]):
            numbers = [int(n) for n in re.findall(r"\n[–•-] (\d+) при[её]м", match["items"])]
            expected = re.search(r"\b(два|три|четыре|пять)\s+при[её]м", match["header"], re.I)
            if (not expected or len(numbers) != len(re.findall(r"\n[–•-] ", match["items"]))
                    or numbers != list(range(1, COUNTS[expected[1].lower()] + 1))):
                continue
            # Numeric assembly instructions can start with a prerequisite immediately before the list.
            previous = re.search(r"([А-ЯЁ][а-яё\s-]{10,180}\.)\s*$", text[:start])
            if not previous or not _operation(previous[1]) & _operation(match["header"]):
                continue
            start = previous.start()
        yield start, text[start:match.end()], match["header"]
    if sequence:
        return
    # A trailing abbreviation is not a sentence end, and a colon does not end a table heading.
    for match in STEP.finditer(text):
        if (not _is_start(text[:match.start()]) or INCOMPLETE.search(match[0])
                or any(line.isupper() for line in match[0].splitlines())
                or CONDITIONAL_PREFIX.search(text[:match.start()]) or EXCEPTION.match(text[match.end():])):
            continue
        if re.search(r"\d", VALUE.sub("", match[0])) or not METHOD.search(match[0]):
            continue
        yield match.start(), match[0], match[0]


def _orientation_source(engine, question, hits):
    if not ORIENTATION.search(question):
        return None
    selections = list(ORDINAL_GROUP.finditer(question.casefold().replace("ё", "е")))
    if len(selections) != 1:
        return None
    selection, = selections
    ordinal = selection["ordinal"].lower()
    position = int(ordinal[:-1]) if ordinal[-1] in "-–" else ORDINALS[ordinal]
    label = _terms(selection["label"])
    query_terms = _terms(question) - label
    choices = {}
    for hit in hits:
        for match in ORIENTATION_STATEMENT.finditer(hit["text"]):
            quote = match[0]
            if len(query_terms & _terms(quote)) < 3:
                continue
            groups = [group for group in ORIENTATION_GROUP.finditer(quote) if _terms(group["label"]) == label]
            applicable = []
            for group in groups:
                numbers = [int(number) for number in re.findall(r"\d{1,2}", group["numbers"])]
                members = numbers if "," in group["numbers"] else range(numbers[0], numbers[-1] + 1)
                if position in members:
                    applicable.append(group)
            if len(groups) < 2 or len(applicable) != 1:
                continue
            if engine not in applicable_engines(MANUALS[hit["manual_id"]], quote, hit["pdf_page"]):
                continue
            first = hit["text"].count("\n", 0, match.start()) + 1
            choices.setdefault(" ".join(quote.split()), hit | {
                "quote": quote, "quoted_lines": [first, first + quote.count("\n")],
            })
    return next(iter(choices.values())) if len(choices) == 1 else None


def _installation_source(engine, question, hits):
    prep = MATERIAL_REQUEST.search(question)
    if not prep or not POSITION_QUESTION.search(question):
        return None
    surface = _terms(" ".join(SURFACE.findall(question[prep.end():])))
    hardware = _terms(" ".join(SURFACE_PART.findall(question[prep.end():])))
    if len(surface) != 1:
        return None
    query_terms = _terms(question)
    choices = {}
    for hit in hits:
        text = hit["text"]
        for block in INSTALLATION.finditer(text):
            header = ENGINE.sub(" ", block["header"])
            header = re.sub(r"\(\s*(?:для\s+)?двигател\w*\s*\)", " ", header, flags=re.I)
            object_terms = _objects(header)
            if len(object_terms) < 2 or not object_terms <= query_terms:
                continue
            for bullet in INSTALL_BULLET.finditer(block["steps"]):
                quote = bullet["instruction"]
                application = APPLICATION.search(quote)
                if not application or not INSTALL_LOCATION.search(quote[:application.start()]):
                    continue
                applied = _terms(quote[application.end():])
                if not (surface | hardware) < applied:
                    continue
                if re.search(r"\bперед\b", question[prep.end():], re.I) and not re.search(
                    r"\b(?:предварительн\w*|перед)\b", quote, re.I,
                ):
                    continue
                if engine not in applicable_engines(MANUALS[hit["manual_id"]], block[0], hit["pdf_page"]):
                    continue
                source_quote = block[0][:block.start("steps") - block.start() + bullet.end()].rstrip()
                first = text.count("\n", 0, block.start()) + 1
                choices.setdefault(" ".join(quote.split()), (quote, hit | {
                    "quote": source_quote, "quoted_lines": [first, first + source_quote.count("\n")],
                }))
    return next(iter(choices.values())) if len(choices) == 1 else None


def _centering_source(engine, question, candidates):
    if not (re.search(r"\bцентриру\w*\b", question, re.I)
            and re.search(r"\b(?:вворач\w*|вверн\w*|креп[её]ж\w*)\b", question, re.I)
            and re.search(r"\bдиаметр\w*\b", question, re.I)):
        return None
    query_terms = _objects(question)
    choices = {}
    for hit in candidates:
        if not _indexed_text(hit, engine):
            continue
        scope_hit = hit
        if footer := MANUAL_FOOTER.search(hit["text"]):
            # The current module declares its covered variants explicitly. An inherited
            # heading from a preceding module cannot narrow that declaration.
            if engine in mentioned_engines(hit["text"][footer.start():]):
                scope_hit = hit | {"section": "", "text": hit["text"][:footer.start()]}
        if not _applicable(scope_hit, engine):
            continue
        for match in CENTERING_STEP.finditer(hit["text"]):
            components = _objects(re.sub(r"\(\d+\)", "", match["assembly"]))
            quote = match[0]
            if len(components) < 2 or not components <= query_terms:
                continue
            first = hit["text"].count("\n", 0, match.start()) + 1
            choices.setdefault(" ".join(quote.split()), hit | {
                "quote": quote, "quoted_lines": [first, first + quote.count("\n")],
            })
    return next(iter(choices.values())) if len(choices) == 1 else None


def _assembly_removal_source(question, hits):
    if not (re.search(r"\bв\s+сборе\b", question, re.I)
            and re.search(r"\b(?:снять|снима\w*|выну\w*|извлеч\w*)\b", question, re.I)
            and re.search(r"\bболт\w*\b", question, re.I)
            and re.search(r"\b(?:какие\s+детали|что\s+остается|с\s+чем)\b", question, re.I)):
        return None
    requested = _terms(question)
    choices = {}
    for hit in hits:
        for match in ASSEMBLY_REMOVAL.finditer(hit["text"]):
            assembly = _terms(match["assembly"])
            if len(assembly) < 2 or not assembly <= requested:
                continue
            quote = match[0]
            first = hit["text"].count("\n", 0, match.start()) + 1
            choices.setdefault(" ".join(quote.split()), hit | {
                "quote": quote, "quoted_lines": [first, first + quote.count("\n")],
            })
    return next(iter(choices.values())) if len(choices) == 1 else None


def _material_surfaces_source(engine, question, candidates):
    material = MATERIAL_REQUEST.search(question)
    surfaces = SURFACES_REQUEST.search(question)
    if not material or not surfaces or material.end() >= surfaces.start():
        return None
    generic = _terms("крепёж крепление болты винты гайки шпильки")
    component = _terms(question[material.end():surfaces.start()]) - generic
    if len(component) < 2:
        return None
    fastener = _terms(" ".join(SURFACE_PART.findall(question[surfaces.end():])))
    context = _terms(" ".join(CONTEXT.findall(question)))
    choices = {}
    for hit in candidates:
        # The manual's recurring footer lists editions and variants outside the instruction body.
        body = hit.get("text")
        if not isinstance(body, str):
            continue
        text = MANUAL_FOOTER.split(body, maxsplit=1)[0]
        if not _applicable(hit | {"text": text}, engine):
            continue
        for match in MATERIAL_STEP.finditer(text):
            target = match["target"]
            named = list(SURFACE.finditer(target))
            if not (component | fastener) <= _terms(target) or not any(
                _terms(left[0]) != _terms(right[0]) and re.fullmatch(
                    r"\s*(?:,|и)\s*(?:опорн\w*|рабоч\w*)?\s*", target[left.end():right.start()], re.I,
                )
                for left, right in zip(named, named[1:])
            ):
                continue
            context_text = f"{hit.get('section', '')}\n{match['quote']}"
            if (context != _terms(" ".join(CONTEXT.findall(context_text)))
                    or CONDITIONAL_PREFIX.search(text[:match.start()]) or EXCEPTION.match(text[match.end():])):
                continue
            quote = match["quote"]
            first = text.count("\n", 0, match.start("quote")) + 1
            choices.setdefault(" ".join(quote.split()), hit | {
                "quote": quote, "quoted_lines": [first, first + quote.count("\n")],
            })
    return next(iter(choices.values())) if len(choices) == 1 else None


def _count(text):
    match = ATTEMPT_COUNT.search(text)
    if not match:
        return None
    value = match["count"].lower()
    if value.isdecimal():
        return int(value)
    return next((number for number, prefix in enumerate(("одн", "дв", "тр", "четы", "пят", "шес"), 1)
                 if value.startswith(prefix)), None)


def _retry_source(engine, question, hits):
    operation = REPEATED_OPERATION.search(question)
    attempts = _count(question)
    if not operation or not attempts or not RETRY_TIMING.search(question) or not re.search(r"\bчто\s+делать\b", question):
        return None
    equip = EQUIPMENT_MARKER.search(question)
    if not equip and re.search(r"\b(?:без|с\s+помощью|при\s+использован)\w*\b", question, re.I):
        return None
    contexts = _terms(" ".join(CONTEXT.findall(question)))
    choices = {}
    for hit in hits:
        section = hit.get("section", "")
        if equip:
            named = _terms(equip["name"])
            if not named:
                return None
            special = bool(named <= _terms(section))
            if equip["state"].lower() == "с" and not special:
                continue
            if equip["state"].lower() == "без" and (special or not any(
                other["manual_id"] == hit["manual_id"] and other["pdf_page"] == hit["pdf_page"]
                and named <= _terms(other.get("section", "")) for other in hits
            )):
                continue
        for match in RETRY_PROCEDURE.finditer(hit["text"]):
            quote = match[0]
            repeated = REPEATED_OPERATION.search(quote)
            if not repeated or _terms(repeated["operation"]) != _terms(operation["operation"]):
                continue
            if _count(quote) != attempts or contexts != _terms(" ".join(CONTEXT.findall(section + " " + quote))):
                continue
            if engine not in applicable_engines(MANUALS[hit["manual_id"]], quote, hit["pdf_page"]):
                continue
            first = hit["text"].count("\n", 0, match.start()) + 1
            choices.setdefault(" ".join(quote.split()), hit | {
                "quote": quote, "quoted_lines": [first, first + quote.count("\n")],
            })
    return next(iter(choices.values())) if len(choices) == 1 else None


def _torque_stages_source(engine, question, hits):
    if not all(re.search(term, question, re.I) for term in (r"момент", r"затяж", r"предварительн", r"окончательн")):
        return None
    generic = _terms("крепление болты гайки винты резьбовое соединение")
    query_terms = _terms(question)
    context = _terms(" ".join(CONTEXT.findall(question)))
    fasteners = set(re.findall(r"\b[мm]\s*(\d+)\b", question, re.I))
    sequence = bool(re.search(r"\bначина\w*|\bпервым\b|\bпорядок\b", question, re.I))
    choices = {}
    for hit in hits:
        for match in TORQUE_STAGES.finditer(hit["text"]):
            part = _terms(match["object"]) - generic
            if not part or not part <= query_terms:
                continue
            if sequence and not re.search(r"\bначина\w*|\bпервым\b", match["order"], re.I):
                continue
            if not all(TORQUE_VALUE.search(match[stage]) for stage in ("preliminary", "final")):
                continue
            quote = match[0]
            if (context != _terms(" ".join(CONTEXT.findall(hit.get("section", "") + " " + quote)))
                    or fasteners - set(re.findall(r"\b[мm]\s*(\d+)\b", quote, re.I))):
                continue
            if engine not in applicable_engines(MANUALS[hit["manual_id"]], quote, hit["pdf_page"]):
                continue
            first = hit["text"].count("\n", 0, match.start()) + 1
            choices.setdefault(" ".join(quote.split()), hit | {
                "quote": quote, "quoted_lines": [first, first + quote.count("\n")],
            })
    return next(iter(choices.values())) if len(choices) == 1 else None


def _procedure(source, *, rendered_quote=None):
    quote = rendered_quote or source["quote"]
    return {"kind": "evidence", "subject": "procedure", "text": f"Цитата из руководства. «{quote}»",
            "evidence": [source]}


def _service_plan_source(question, hits):
    levels = set(SERVICE_LEVEL.findall(question))
    if len(levels) != 2 or not SERVICE_INCLUSION_REQUEST.search(question) or not EARLY_SERVICE.search(question):
        return None
    terms = _terms(question)
    choices = {}
    for hit in hits:
        for match in SERVICE_SECTION.finditer(hit["text"]):
            part = _terms(match["part"]) - _terms("фильтрующий")
            if len(part) < 2 or not part <= terms or {match["level"], match["included"]} != levels:
                continue
            quote = match[0]
            line = hit["text"].count("\n", 0, match.start()) + 1
            choices.setdefault(" ".join(quote.split()), hit | {
                "quote": quote, "quoted_lines": [line, line + quote.count("\n")],
            })
    return next(iter(choices.values())) if len(choices) == 1 else None


def _measured_comparison(engine, question, candidates):
    if not re.search(r"\bразниц\w*\s+в\s+длине\b", question, re.I):
        return None
    subject = _terms(question)
    choices = {}
    for hit in candidates:
        if not _indexed_text(hit, engine):
            continue
        for match in LENGTH_DIFFERENCE.finditer(hit["text"]):
            part = _terms(match["part"]) - _terms("одного")
            if len(part) < 2 or not part <= subject:
                continue
            prefix = hit["text"][:match.start()]
            steps = list(re.finditer(r"^\d+(?:\.\d+)+\s+(?=[А-ЯЁ])", prefix, re.M))
            start = steps[-1].start() if steps else match.start()
            quote = hit["text"][start:match.end()]
            if re.search(r"двухручь\w*", question, re.I) and not re.search(r"двухручь\w*", quote, re.I):
                continue
            if engine not in applicable_engines(MANUALS[hit["manual_id"]], quote, hit["pdf_page"]):
                continue
            if comparison := compare_measured_difference(question, match["quote"]):
                first = hit["text"].count("\n", 0, start) + 1
                choices.setdefault(" ".join(quote.split()), (comparison, hit | {
                    "quote": quote, "quoted_lines": [first, first + quote.count("\n")],
                }))
    if len(choices) == 1:
        comparison, source = next(iter(choices.values()))
        return {"kind": "evidence", "subject": "procedure", "text": comparison, "evidence": [source]}
    return None


def _idle_check_source(question, hits):
    if not re.search(r"\b(?:на\s+каки\w*\s+оборот\w*|при\s+какой\s+частоте)\b", question, re.I):
        return None
    required = _terms(question) & _terms("турбокомпрессор соединение воздух выпуск герметичность топливо ресивер")
    if len(required) < 3:
        return None
    choices = {}
    for hit in hits:
        for match in IDLE_CHECK.finditer(hit["text"]):
            if required <= _terms(match[0]):
                first = hit["text"].count("\n", 0, match.start()) + 1
                choices.setdefault(" ".join(match[0].split()), hit | {
                    "quote": match[0], "quoted_lines": [first, first + match[0].count("\n")],
                })
    return next(iter(choices.values())) if len(choices) == 1 else None


def procedure_reply(engine, question, candidates):
    if (not (REQUEST.search(question) or RETRY_TIMING.search(question) or LENGTH_DIFFERENCE.search(question))
            or CASE.search(question) or TRAVEL.search(question)
            or mentioned_engines(question) - {engine}):
        return None
    question = ENGINE.sub(" ", SHORT_ENGINE.sub(" ", question))
    if lubrication := _material_surfaces_source(engine, question, candidates):
        return _procedure(lubrication, rendered_quote=" ".join(lubrication["quote"].split()))
    hits = [hit for hit in candidates if _applicable(hit, engine)]
    if orientation := _orientation_source(engine, question, hits):
        return _procedure(orientation, rendered_quote=" ".join(orientation["quote"].split()))
    if installation := _installation_source(engine, question, hits):
        quote, source = installation
        return _procedure(source, rendered_quote=" ".join(quote.split()))
    if centering := _centering_source(engine, question, candidates):
        return _procedure(centering, rendered_quote=" ".join(centering["quote"].split()))
    if removal := _assembly_removal_source(question, hits):
        return _procedure(removal, rendered_quote=" ".join(removal["quote"].split()))
    if retry := _retry_source(engine, question, hits):
        return _procedure(retry, rendered_quote=" ".join(retry["quote"].split()))
    if torque := _torque_stages_source(engine, question, hits):
        return _procedure(torque, rendered_quote=" ".join(torque["quote"].split()))
    if maintenance := _service_plan_source(question, hits):
        return _procedure(maintenance, rendered_quote=" ".join(maintenance["quote"].split()))
    if comparison := _measured_comparison(engine, question, candidates):
        return comparison
    if idle := _idle_check_source(question, hits):
        return _procedure(idle, rendered_quote=" ".join(idle["quote"].split()))
    operations, objects = _operation(question), _objects(question)
    if len(operations) != 1 or not objects:
        return None
    frequency = Counter(term for hit in hits for term in _objects(hit["text"]) & objects)
    # Two specific object terms suffice, as does one term unique to a small subset of hits.
    specificity = sum(1 + math.log((1 + len(hits)) / (1 + frequency[word])) for word in objects)
    if specificity < 2:
        return None
    choices = {}
    for hit in hits:
        if _terms(" ".join(CONTEXT.findall(hit.get("section", "")))) - objects:
            continue
        for start, quote, operation in _steps(hit["text"], SEQUENCE.search(question)):
            if re.match(r"Если|В случае|При\s+(?:неисправ|отказ|утеч|износ|поврежд)", quote, re.I):
                continue
            if not operations <= _operation(operation) or not objects <= _objects(quote):
                continue
            if TOOL_REQUEST.search(question) and not TOOL_ANSWER.search(quote):
                continue
            if not (objects & _objects(operation)):
                continue
            if engine not in applicable_engines(MANUALS[hit["manual_id"]], quote, hit["pdf_page"]):
                continue
            line = hit["text"].count("\n", 0, start) + 1
            choices.setdefault(" ".join(quote.split()), hit | {
                "quote": quote, "quoted_lines": [line, line + quote.count("\n")],
            })
    if len(choices) != 1:
        return None
    return _procedure(next(iter(choices.values())))
