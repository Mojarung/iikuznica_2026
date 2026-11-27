"""Bind technical quantities to scoped source clauses before publishing an answer."""

import re
from decimal import Decimal

from app.knowledge.norms import TechnicalNorm
from app.knowledge.retrieve import lexical_terms


WORDS = {"один": 1, "одну": 1, "одной": 1, "два": 2, "две": 2, "двух": 2,
         "три": 3, "трех": 3, "трёх": 3, "четыре": 4, "четырех": 4, "четырёх": 4,
         "пять": 5, "пяти": 5, "десять": 10, "десяти": 10}
NUMBER = rf"(?:(?:[−-]|минус\s+)?\d+(?:[.,]\d+)?|{'|'.join(WORDS)})"
MEASURE = re.compile(
    r"(?<![\w.,])(?:(?P<bound>не\s+(?:более|менее|выше|ниже))\s+|"
    r"не\s+(?P<time_bound>ранее|раньше|позднее|позже)(?:,?\s+чем)?(?:\s+через)?\s+)?"
    rf"(?P<first>{NUMBER})"
    rf"(?:\s*(?P<operator>[-–—…±∓\uf0b1]|\.\.\.|до)\s*(?P<last>{NUMBER}))?\s*"
    r"(?P<unit>кгс\s*[·⋅* .]?\s*м|н\s*[·⋅* .]?\s*м|об\s*/\s*мин|мин\s*(?:[-−]1|⁻¹)|"
    r"(?:[°º]\s*[сc]|градус\w*\s+цельсия)|мпа|кпа|мкм|ком|ом|бар|мм|см|кн|н|мв|в|(?-i:[КK])|мл|л|кг|%|"
    r"мин(?:ут\w*)?|сек(?:унд\w*)?|час\w*|с)(?![\w/])",
    re.I,
)
CRITICAL_REQUEST = re.compile(
    r"давлен|температур|зазор|люфт|прогиб|диаметр|момент|затяг|затяж|"
    r"сопротивлен|напряжен|частот|оборот|усили|толщин|глубин|длин[ауые]|износ|"
    r"сколько\s+(?:минут|секунд|времени)|как\s+долго|длительност", re.I,
)
VALUE_QUESTION = re.compile(
    r"\b(?:како[йеяю]|каков\w*|каки[ех]|каким)\s+(?:[а-яё-]+\s+){0,2}"
    r"(?:давлен|температур|зазор|люфт|прогиб|диаметр|момент|сопротивлен|"
    r"напряжен|частот|усили|толщин|глубин)\w*\b|\bв\s+каких\s+пределах\b", re.I,
)
MODES = (
    (r"холост\w*\s+(?:ход|оборот)\w*", r"номинальн\w*\s+(?:режим|оборот|нагрузк|частот)\w*"),
    (r"холодн\w*\s+(?:двигател|мотор)\w*", r"(?:горяч|прогрет)\w*\s+(?:двигател|мотор)\w*"),
    (r"предварительн\w*[^.!?]{0,36}(?:затя[гнж]|заверн)\w*|(?:затя[гнж]|заверн)\w*[^.!?]{0,36}предварительн\w*",
     r"окончательн\w*[^.!?]{0,36}(?:затя[гнж]|заверн)\w*|(?:затя[гнж]|заверн)\w*[^.!?]{0,36}окончательн\w*"),
    (r"впускн\w*(?:\s+и\s+выпускн\w*)?\s+клапан\w*|\b(?:для|у)\s+впускн\w*|\bвпускн\w*(?=\s*[:—–-]?\s*\d)",
     r"выпускн\w*(?:\s+и\s+впускн\w*)?\s+клапан\w*|\b(?:для|у)\s+выпускн\w*|\bвыпускн\w*(?=\s*[:—–-]?\s*\d)"),
    (r"в\s+свободн\w*\s+состояни\w*|без\s+нагрузки",
     r"под\s+нагрузкой|при\s+сжати\w*"),
)
MODE_TERMS = re.compile("|".join(f"(?:{mode})" for group in MODES for mode in group), re.I)
CLAUSES = re.compile(r"(?<=[.!?;])\s+|\n(?=\s*[-–•]\s)|,\s*(?=(?:(?:для|у)\s+)?(?:впускн|выпускн)\w*)", re.I)
COMPONENTS = tuple(re.compile(pattern, re.I) for pattern in (
    r"\b(?:коробк\w*\s+(?:переключени\w*\s+)?передач\w*|кпп)\b",
    r"\b(?:бензонасос\w*|(?:топливн|бензинов)\w*\s+насос\w*|насос\w*\s+бензинов\w*)\b",
    r"\b(?:маслонасос\w*|маслян\w*\s+насос\w*)\b",
    r"\b(?:водян\w*\s+насос\w*|насос\w*\s+водян\w*)\b",
))
GENERIC = set(lexical_terms(
    "двигатель мотор ямз змз какой каких каков норма норматив допустимый рабочий режим значение предел диапазон "
    "давать руководство проверка указано указать должно быть температура давление момент затяжка зазор сопротивление напряжение "
    "частота обороты диаметр длина глубина толщина размер прогиб уровень усилие время минут секунды"
))


def quantities(text):
    def number(raw):
        raw = raw.lower()
        if raw in WORDS:
            return Decimal(WORDS[raw])
        return Decimal(re.sub(r"минус\s+", "-", raw).replace("−", "-").replace(",", "."))

    for match in MEASURE.finditer(text):
        if re.search(r"\b[sс]\s*=\s*$", text[max(0, match.start() - 10):match.start()], re.I):
            continue
        unit = re.sub(r"[\s·⋅* .]", "", match["unit"].casefold()).replace("º", "°").replace("°c", "°с")
        if unit.startswith("градус"):
            unit = "°с"
        elif unit.startswith("мин") and "-" not in unit and "−" not in unit and "⁻" not in unit:
            unit = "мин"
        elif unit.startswith("сек"):
            unit = "с"
        elif unit.startswith("час"):
            unit = "ч"
        elif unit in {"мин-1", "мин−1", "мин⁻¹"}:
            unit = "об/мин"
        operator = match["operator"]
        bound = match["bound"] and ("upper" if re.search("более|выше", match["bound"], re.I) else "lower")
        if unit in {"мин", "с", "ч"} and match["time_bound"]:
            bound = "upper" if match["time_bound"].casefold() in {"позднее", "позже"} else "lower"
        yield (number(match["first"]), number(match["last"]) if match["last"] else None,
               ("±" if operator in {"±", "∓", "\uf0b1"} else "range") if operator else bound, unit)


def quantity_supported(claim, source):
    first, last, relation, unit = claim
    lower, upper, source_relation, source_unit = source
    if unit != source_unit:
        return False
    if last is not None:
        return (first, last, relation) == (lower, upper, source_relation)
    if relation:
        return (first == lower and relation == source_relation) or (
            source_relation == "range" and first == (upper if relation == "upper" else lower)
        )
    return first == lower or (source_relation == "range" and first == upper)


def modes(text):
    return tuple(frozenset(i for i, mode in enumerate(group) if re.search(mode, text, re.I)) for group in MODES)


def named_component(question):
    matches = [component for component in COMPONENTS if component.search(question)]
    return matches[0] if len(matches) == 1 else None


def scoped_norms_supported(question, reply, engine, *, context=None):
    requested_modes = [current or previous for current, previous in zip(modes(question), modes(context or ""), strict=True)]
    claims = []
    for clause in CLAUSES.split(reply["text"]):
        values = tuple(quantities(clause))
        if not values:
            continue
        claimed = modes(clause)
        required = []
        for requested, declared in zip(requested_modes, claimed, strict=True):
            if len(requested) == 1 and declared and declared != requested:
                return False
            required.append(requested if len(requested) == 1 else declared)
        claims.extend((quantity, tuple(required)) for quantity in values)
    if not claims:
        return not VALUE_QUESTION.search(question)
    topic = MODE_TERMS.sub(" ", context or question)
    subject = {term for term in lexical_terms(topic) if not term.isdecimal()} - GENERIC
    component = named_component(context or question)
    pending = set(claims)
    for hit in reply.get("evidence", []):
        if (engine not in hit.get("engine_scope", []) or not hit.get("source_id")
                or not hit.get("manual_id") or type(hit.get("pdf_page")) is not int or hit["pdf_page"] < 1):
            continue
        quote = hit.get("quote") or (hit.get("text", "") if hit.get("verified") else "")
        if hit.get("verified"):
            quote += "\n" + hit.get("answer_text", "")
            if hit.get("norm"):
                quote += "\n" + TechnicalNorm(**hit["norm"]).render()
        heading = hit.get("section", "")
        if component:
            quoted_component = named_component(quote)
            if (quoted_component and quoted_component != component) or not component.search(
                heading + "\n" + (hit.get("text") or quote)
            ):
                continue
        heading_modes, quote_modes = modes(heading), modes(quote)
        if subject and not subject.intersection(lexical_terms(heading + "\n" + quote)):
            continue
        for clause in CLAUSES.split(quote):
            values = tuple(quantities(clause))
            if not values:
                continue
            present = tuple(row or section or excerpt for row, section, excerpt in zip(
                modes(clause), heading_modes, quote_modes, strict=True,
            ))
            pending = {(claim, required) for claim, required in pending if
                       not (all(not expected or actual == expected for expected, actual in zip(required, present, strict=True))
                            and any(quantity_supported(claim, value) for value in values))}
    return not pending
