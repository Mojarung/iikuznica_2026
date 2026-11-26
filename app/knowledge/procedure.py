"""Select a complete, directly applicable operation with a stated method or condition."""

import math
import re
from collections import Counter

from app.agent.evidence import ENGINE, SHORT_ENGINE, TRAVEL, mentioned_engines
from app.knowledge.catalog import MANUALS, applicable_engines
from app.knowledge.extract_norm import CONDITIONAL_PREFIX, CONTEXT, EXCEPTION, _applicable, _is_start, _terms


ACTIONS = (
    r"проверк\w*|провер\w*|контрол\w*|проконтрол\w*",
    r"измер\w*|замер\w*", r"установ\w*", r"замен\w*",
    r"снят\w*|сним\w*", r"отверн\w*|отворачи\w*",
    r"очист\w*|очища\w*", r"слив\w*|сли(?:ть|вают|вать)",
    r"затяж\w*|затяг\w*|затян\w*",
    r"собра\w*|сборк\w*|подсобра\w*|подсбор\w*",
)
ACTIONS = tuple(re.compile(rf"\b(?:{verb})\b", re.I) for verb in ACTIONS)
REQUEST = re.compile(r"\b(?:как|чем|каким|какой|какую|куда|посредством|порядок|последовательность)\b", re.I)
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


def procedure_reply(engine, question, candidates):
    if (not REQUEST.search(question) or CASE.search(question) or TRAVEL.search(question)
            or mentioned_engines(question) - {engine}):
        return None
    question = ENGINE.sub(" ", SHORT_ENGINE.sub(" ", question))
    operations, objects = _operation(question), _objects(question)
    if len(operations) != 1 or not objects:
        return None
    hits = [hit for hit in candidates if _applicable(hit, engine)]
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
    source = next(iter(choices.values()))
    return {"kind": "evidence", "subject": "procedure",
            "text": f"Цитата из руководства. «{source['quote']}»", "evidence": [source]}
