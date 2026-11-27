import re
from unicodedata import normalize

from pydantic import BaseModel, Field

from app.agent.limitations import TRAVEL_SELF_PROPELLED
from app.integrations.ml import diagnosis_conflict
from app.knowledge.catalog import (
    MANUALS, ROTATION_AMOUNT, VALVE_TOPIC, YAMZ_236_COLD_CLEARANCE, YAMZ_236_PRESS_FIT_PAGES,
    YAMZ_236_PRESS_FIT_TOPIC, YAMZ_236_VALVE_PAGES, applicable_engines,
    catalogue_scope_question, matches_reviewed_topic,
    supports_requested_property,
)
from app.knowledge.norms import TechnicalNorm


NO_EVIDENCE = (
    "В применимых руководствах не найдено достаточного основания для ответа. "
    "Уточните узел и условия проверки либо передайте машину на дефектовку."
)
NO_TICKET_EVIDENCE = (
    "Для этого двигателя и предполагаемого узла не найдена подтверждённая страница с операциями. "
    "Для дефектовки вне сервиса передайте ответственному механику запись и описание признака. "
    "Перечень работ определит механик после очной проверки."
)
CONFIDENCE_MINIMUM = 0.50

TRAVEL = re.compile(
    rf"перег(?:он|нат|н[ая])|доехать|самоход|{TRAVEL_SELF_PROPELLED}|выпуск.{{0,12}}лини|"
    r"можно\s+(?:ли\s+)?(?:ездить|ехать|выезжать|выехать)|"
    r"выпустить\s+(?:машину\s+)?(?:на\s+линию|в\s+рейс)|"
    r"(?:можно|нельзя|безопасно|допустим\w*|запрещ\w*)\b.{0,30}эксплуатац|"
    r"эксплуатац\w*\s+(?:запрещ\w*|допустим\w*)", re.I,
)
ENGINE = re.compile(
    r"\b(ямз|yamz|змз|zmz)\s*[-‐‑‒–—−]?\s*"
    r"(\d{3,5}(?:\s*[мm]\s*\d+|[а-яa-z]+\d*|[.,]\d+|[-–]\d+)?)\b",
    re.I,
)
ENGINE_BRANDS = {"ямз": "ЯМЗ", "yamz": "ЯМЗ", "змз": "ЗМЗ", "zmz": "ЗМЗ"}
SHORT_ENGINE = re.compile(
    r"\b(?:на|для|у|двигател\w*|мотор\w*)\s+"
    r"(236(?:[мm]2)?|238(?:[мm]2)?|536|4090[45]?(?:[.,]10)?|5234(?:[.,]10)?)"
    r"(?:[-‐–](?:м|й|го|му))?(?![\w.,-])",
    re.I,
)
VALVE, CLEARANCE = (re.compile(pattern, re.I) for pattern in VALVE_TOPIC)
OTHER_TOPIC = re.compile(
    r"давлен|редукцион|предохранительн|перепускн|обратн|работающ|на\s+ходу|"
    r"момент\s+затяж|диамет|износ\s+сед|подбор\s+детал|" + ROTATION_AMOUNT, re.I,
)
TEMPERATURE_FOLLOW_UP = re.compile(
    r"^(?:а\s+)?(?:(?:можно\s+(?:ли\s+)?)?на\s+(?:горячем|прогретом|холодном)(?:\s+двигателе)?|"
    r"при\s+какой\s+температуре|через\s+сколько\s+(?:(?:времени|минут)\s+)?после\s+остановки)"
    r"\s*[?.!]*$", re.I,
)
VALVE_TIMING_CLAUSE = re.compile(
    r"(?:когда\s+(?:(?:е[её]|его|их|это)\s+)?(?:проверять|регулировать|выполнять|начинать|делать)"
    r"(?:\s+(?:е[её]|его|их|это|регулировку|проверку))?|"
    r"когда|через\s+сколько\s+(?:времени\s+|минут\s+)?после\s+остановки)", re.I,
)
VALVE_CLEARANCE = "valve_clearance"
MEASUREMENT = re.compile(
    r"температур|давлен|зазор|момент\s+затяж|диамет|масса|напряжени|частот|расстояни|размер|"
    r"минимальн|максимальн|сколько|числ|уровен|октан", re.I,
)
QUANTITY = re.compile(
    r"\d\s*(?:°\s*[CcСс]|мм\b|см\b|кПа\b|МПа\b|бар\b|кг\b|В\b|"
    r"Н\s*[·⋅*]?\s*м\b|мин\b|об/мин\b|%)", re.I,
)
PARAGRAPH_NUMBER = re.compile(
    r"^\s*(?:(?:\d+[.)]|\d+(?:\.\d+)+\.?)\s+(?=[а-яёa-z])|\d{1,2}\s+(?=(?-i:[А-ЯЁA-Z])))", re.I,
)
POSITION_QUESTION = re.compile(
    r"\b(?:где|куда|в\s+какую\s+сторону|в\s+какое\s+отверстие|как\s+(?:с)?ориентир\w*)\b", re.I,
)
POSITION_CLAUSE = re.compile(
    r"\b(?:располага\w*|располож\w*|размещ\w*|находит\w*|установлен\w*|устанавлива\w*|направлен\w*|"
    r"со\s+стороны|справа|слева|сверху|снизу|в\s+(?:верхн|нижн|передн|задн)\w*\s+части)\b", re.I,
)
SETUP = re.compile(r"\b(?P<state>без|при\s+отсутствии|при\s+наличии)\s+(?P<part>[^,?.!;]{3,90})", re.I)
UNIDENTIFIED = re.compile(r"\b(?:неизвестн|неопознанн|неуказанн)\w*\b", re.I)
ADDITIONAL_QUESTION = re.compile(r"\bи\s+(?:что|какие|какой|сколько|как|почему|зачем)\b", re.I)
MEASURED_PROPERTY_QUESTION = re.compile(
    r"\b(?:какие|какую|какой)\s+(?:(?:два|две|три)\s+)?(?:параметр|величин|показател)\w*"
    r"[^?.!]{0,60}\b(?:измер|переда|контрол|регистрир)\w*", re.I,
)
MEASUREMENT_DECLARATION = re.compile(
    r"\b(?:предназначен\w*\s+для|служит\s+для)\s+(?:измерен|контрол|регистрац)\w*\b", re.I,
)
CLAUSE_FILLER = re.compile(
    r"\b(?:сколько|что|он|она|оно|они|его|е[её]|их|обычно|именно|предусмотр\w*|"
    r"требу\w*|нужн\w*|долж\w*|допуска\w*|провер\w*|контролир\w*)\b", re.I,
)
COUNT_ANSWER = re.compile(
    r"(?<![\w.,-])(?:\d{1,3}|од(?:ин|на|но)|дв[ае]|тр[иё]|четыре|пять|шесть|семь|восемь|девять|десять)"
    r"\s+[а-яё]", re.I,
)
CHECK_QUESTION = re.compile(r"^что\s+(?:нужно\s+)?(?:провер|контролир)\w*", re.I)
CHECK_ANSWER = re.compile(r"\b(?:провер|контролир|проконтролир)\w*", re.I)
PLACEMENT_QUESTION = re.compile(r"^что\s+(?:подложен|подкладыва)\w*\b", re.I)
PLACEMENT_EVIDENCE = re.compile(r"\b(?:подложен|подкладыва)\w*\b", re.I)
TIME_ORDER = re.compile(r"\b(?:до|перед|после|во\s+время)\b", re.I)


CLAUSE_BREAK = re.compile(
    r"(?:\s+(?:и|а)\s+|\?\s+)(?=(?:(?:при|до|в|из|с|от|на)\s+како|"
    r"как\w*\b|что\b|где\b|куда\b|когда\b|сколько\b|чем\b|зачем\b|почему\b|"
    r"[а-яё]+\s+ли\b|(?:уточните|укажите|назовите|добавьте)\s+(?:также|ещ[её])\b))", re.I,
)


def question_parts(question):
    parts = [part.strip(" ,?") for part in CLAUSE_BREAK.split(question)]
    if len(parts) == 2 and re.search(r"распредвал|распределительн\w*\s+вала?\b", parts[0], re.I):
        parts[1] = re.sub(r"^(как\s+)вал\b", r"\1распределительный вал", parts[1], flags=re.I)
    return parts if 2 <= len(parts) <= 3 and all(parts) else []


def reviewed_clause(reply, part):
    """Reuse a verified sentence only when it covers the dependent question's anchors."""
    from app.knowledge.retrieve import lexical_terms

    placement = PLACEMENT_QUESTION.search(part)
    if placement:
        predicate = PLACEMENT_EVIDENCE
    elif POSITION_QUESTION.search(part):
        predicate = POSITION_CLAUSE
    elif re.match(r"^сколько\b", part, re.I):
        predicate = COUNT_ANSWER
    elif CHECK_QUESTION.search(part):
        predicate = CHECK_ANSWER
    else:
        return None

    def anchors(text):
        text = re.sub(r"\bмаксимальн\w*\b", "наибольший", text, flags=re.I)
        if placement:
            text = re.sub(r"\b(?:них|под)\b", " ", PLACEMENT_EVIDENCE.sub(" ", text), flags=re.I)
        return set(lexical_terms(CLAUSE_FILLER.sub(" ", text)))

    requested = anchors(part)
    if not requested:
        return None
    stages = {"до" if item == "перед" else item for item in TIME_ORDER.findall(part.lower())}
    for source in reply["evidence"]:
        if not source.get("verified"):
            continue
        text = source.get("text", "") if placement else source.get("answer_text", "")
        for sentence in re.split(r"(?<=[.!?])\s+(?=[А-ЯЁA-Z])", text):
            stated = {"до" if item == "перед" else item for item in TIME_ORDER.findall(sentence.lower())}
            if predicate.search(sentence) and requested <= anchors(sentence) and stages <= stated:
                return reply
    return None


def combine_answers(replies):
    evidence = {}
    lines = []
    for index, reply in enumerate(replies, 1):
        if not reply or not reply.get("evidence"):
            lines.append(f"Для части вопроса №{index} недостаточно подтверждённых данных.")
            continue
        numbers = []
        for hit in reply["evidence"]:
            source_id = hit["source_id"]
            if source_id not in evidence:
                evidence[source_id] = (len(evidence) + 1, hit)
            numbers.append(str(evidence[source_id][0]))
        line = f"{reply['text']} [{', '.join(numbers)}]"
        if line not in lines:
            lines.append(line)
    if evidence:
        return {"kind": "evidence", "text": "\n\n".join(lines),
                "evidence": [hit for _, hit in evidence.values()]}


class ReferenceChoice(BaseModel):
    passage: int = Field(ge=0, le=24, description="Номер выдержки, 0 при отсутствии ответа")
    start_line: int = Field(default=0, ge=0, description="Первая строка включительно, счёт с единицы")
    end_line: int = Field(default=0, ge=0, description="Последняя строка включительно")


CLUTCH_LABEL = re.compile(r"\bсцеплен\w*\s+(?:модели\s+)?[«\"]?$", re.I)


def mentioned_engines(question: str) -> set[str]:
    text = normalize("NFKC", question)
    named = set()
    for match in ENGINE.finditer(text):
        brand, model = match.groups()
        name = f"{ENGINE_BRANDS[brand.casefold()]}-{''.join(model.upper().split()).replace('M', 'М').replace(',', '.')}"
        if name.replace("K", "К") == "ЯМЗ-236К" and CLUTCH_LABEL.search(text[:match.start()]):
            continue
        named.add(name)
    for short in SHORT_ENGINE.findall(text):
        model = short.upper().replace("M", "М").replace(",", ".")
        brand = "ЗМЗ" if model.startswith(("4090", "5234")) else "ЯМЗ"
        named.add(f"{brand}-{model}")
    return named


def cited_excerpt(engine: str, question: str, choices: list[dict], choice: ReferenceChoice) -> dict | None:
    from app.knowledge.retrieve import figure_legend_matches, lexical_terms

    if choice is None or not 1 <= choice.passage <= len(choices):
        return None
    evidence = choices[choice.passage - 1]
    lines = evidence["text"].splitlines()
    if not (1 <= choice.start_line <= choice.end_line <= len(lines)
            and choice.end_line - choice.start_line < 9):
        return None
    excerpt = "\n".join(lines[choice.start_line - 1:choice.end_line]).strip()
    complete = excerpt.endswith((".", "!", "?", ";")) or (
        excerpt.endswith(":") and MEASURED_PROPERTY_QUESTION.search(question)
        and MEASUREMENT_DECLARATION.search(excerpt)
    )
    if not re.match(r"(?:\d+[.)]\s*)?[А-ЯЁA-Z]", excerpt) or not complete:
        return None
    if not 25 <= len(excerpt) <= 950 or not supports_requested_property({"answer_text": excerpt}, question):
        return None
    if not figure_legend_matches(question, excerpt, evidence["text"]):
        return None
    if POSITION_QUESTION.search(question):
        setup = SETUP.search(question)
        if UNIDENTIFIED.search(question):
            return None
        if setup:
            present = setup["state"].lower().endswith("наличии")
            component = set(lexical_terms(setup["part"]))
            if not any(other["state"].lower().endswith("наличии") == present
                       and component <= set(lexical_terms(other["part"])) for other in SETUP.finditer(excerpt)):
                return None
    if mentioned_engines(excerpt) - {engine}:
        manual = MANUALS.get(evidence.get("manual_id"))
        if manual is None or applicable_engines(manual, excerpt, evidence.get("pdf_page")) != [engine]:
            return None
    terms = set(lexical_terms(question))
    matched = terms.intersection(lexical_terms(excerpt))
    if len(matched) < max(2, (len(terms) + 2) // 3):
        return None
    # Numeric rows need reviewed applicability and measurement conditions. Verbatim prose can be quoted.
    if QUANTITY.search(excerpt) or (MEASUREMENT.search(question) and re.search(r"\d", excerpt)):
        return None
    return {
        "kind": "evidence", "text": f"Цитата из руководства. «{excerpt}»",
        "evidence": [evidence | {"quote": excerpt, "quoted_lines": [choice.start_line, choice.end_line]}],
    }


def ranked_excerpts(engine: str, question: str, sources: list[dict]):
    from app.knowledge.retrieve import lexical_terms

    terms = set(lexical_terms(question))
    if re.search(r"в каком диапазоне|каков\w* (?:диапазон|предел)|сколько\s+(?:мм|ом|кпа)", question, re.I):
        # A prose-only citation cannot establish a requested numerical limit.
        return [], False
    location_and_measurements = POSITION_QUESTION.search(question) and MEASURED_PROPERTY_QUESTION.search(question)
    position = bool(POSITION_QUESTION.search(question)
                    and (location_and_measurements or not ADDITIONAL_QUESTION.search(question)))
    ranked = []
    for passage, source in enumerate(sources, 1):
        lines = source["text"].splitlines()
        candidates = []
        for start, first in enumerate(lines):
            if not first.strip():
                continue
            for end in range(start, min(start + (9 if location_and_measurements else 7), len(lines))):
                line = lines[end]
                if end > start and (not line.strip() or PARAGRAPH_NUMBER.match(line)):
                    break
                text = "\n".join(lines[start:end + 1])
                if len(text) > (950 if location_and_measurements else 700):
                    break
                if location_and_measurements and not (POSITION_CLAUSE.search(text)
                                                      and MEASUREMENT_DECLARATION.search(text)):
                    continue
                matches = len(terms.intersection(lexical_terms(text)))
                if matches < max(2, (len(terms) + 2) // 3):
                    continue
                endings = (".", "!", "?", ";", ":") if location_and_measurements else (".", "!", "?", ";")
                score = (position and bool(POSITION_CLAUSE.search(text)), matches,
                         text.rstrip().endswith(endings), -len(text))
                candidates.append((score, ReferenceChoice(passage=passage, start_line=start + 1, end_line=end + 1)))
        for score, choice in sorted(candidates, key=lambda candidate: candidate[0], reverse=True):
            if reply := cited_excerpt(engine, question, sources, choice):
                ranked.append((score, choice, reply))
                break
    return sorted(ranked, key=lambda candidate: candidate[0], reverse=True)[:3], position


def yamz_236_valve_reply(candidates, automatic):
    verified = {(hit.get("manual_id"), hit.get("pdf_page")): hit for hit in candidates
                if hit.get("verified") and hit.get("answer_text")}
    sources = [verified[key] for key in YAMZ_236_VALVE_PAGES if key in verified]
    operation, obkatka, acceptance = (verified.get(key) for key in YAMZ_236_VALVE_PAGES)
    answer = NO_TICKET_EVIDENCE if automatic else NO_EVIDENCE
    if operation:
        # The active index can still hold the previous summary while a new version is being indexed.
        operation = operation | {"answer_text": YAMZ_236_COLD_CLEARANCE}
        sources[0] = operation
        answer = YAMZ_236_COLD_CLEARANCE
        if automatic:
            answer = "Проверка предполагаемого узла по руководству. " + answer
            sources = [operation]
        elif obkatka and acceptance:
            answer += (
                "\n\nРЭ, стр. 31. При обычной эксплуатации регулировку делают на холодном двигателе "
                "или менее чем через 15 минут после остановки."
                f"\n\n{obkatka['answer_text']}\n\n{acceptance['answer_text']}"
                "\n\nФормулировки противоречат друг другу по выдержке после остановки и относятся "
                "к разным этапам работ. Для проверки в гараже дождитесь, пока двигатель остынет. "
                "Само ожидание 15 минут не подтверждает остывание. Для этой модификации и этапа "
                "работ уточните процедуру у профильного специалиста или производителя."
            )
        else:
            answer += " Для сверки условий ремонтного руководства недостаточно подтверждённых страниц."
    return {"kind": "evidence", "subject": VALVE_CLEARANCE, "text": answer,
            "evidence": [source | {"quote": source.get("text", "")} for source in sources]}


def conditional_catalogue_reply(engine, question, candidates):
    if not catalogue_scope_question(question):
        return None
    part_numbers = set(re.findall(r"\b\d{4,7}\.\d{3,8}\b", question))
    if len(part_numbers) != 1:
        return None
    part_number, = part_numbers
    choices = {}
    for hit in candidates:
        quote = hit.get("text", "")
        if (engine in hit["engine_scope"] and hit.get("conditional_engine_scope")
                and part_number in re.findall(r"\b\d{4,7}\.\d{3,8}\b", quote)):
            choices.setdefault(quote, hit | {"quote": quote, "quoted_lines": [1, quote.count("\n") + 1]})
    if len(choices) == 1:
        quote, hit = next(iter(choices.items()))
        return {"kind": "evidence", "subject": "catalogue_scope", "text": f"По руководству. «{quote}»",
                "evidence": [hit]}
    return None


def press_fit_conflict_reply(engine, question, candidates):
    if engine != "ЯМЗ-236М2" or not all(re.search(term, question, re.I) for term in YAMZ_236_PRESS_FIT_TOPIC):
        return None
    verified = {(hit["manual_id"], hit["pdf_page"]): hit for hit in candidates
                if hit.get("verified") and engine in hit["engine_scope"] and hit.get("answer_text")}
    sources = [verified[key] for key in YAMZ_236_PRESS_FIT_PAGES if key in verified]
    if len(sources) != len(YAMZ_236_PRESS_FIT_PAGES):
        return {"kind": "evidence", "text": "Для сверки температуры нужны обе страницы РК, PDF 100 и 225.",
                "evidence": [source | {"quote": source["text"]} for source in sources]}
    paragraphs = [source["answer_text"] for source in sources]
    paragraphs.append("В градусах Цельсия обе страницы указывают 135–185 °C. Диапазоны в кельвинах "
                      "расходятся. Пересчёту 135–185 °C соответствует диапазон со стр. 100. "
                      "Перед работой уточните расхождение у производителя для этой сборки.")
    if re.search(r"гайк|стопор|затяж", question, re.I):
        paragraphs.append("По РК, стр. 225, после затяжки выступ замковой шайбы отгибают в паз гайки.")
    return {"kind": "evidence", "text": "\n\n".join(paragraphs),
            "evidence": [source | {"quote": source["text"]} for source in sources]}


def make_reply(engine: str, candidates: list[dict], question: str, automatic=False) -> dict:
    applicable = [e for e in candidates if engine in e["engine_scope"]]
    other_topic = OTHER_TOPIC.search(question)
    if other_topic:
        # A verified valve procedure does not support an unrelated measurement or operating condition.
        applicable = [e for e in applicable if e.get("fault_code") != "F01"
                      and (e.get("manual_id"), e.get("pdf_page")) not in YAMZ_236_VALVE_PAGES]
    valve_question = bool(VALVE.search(question) and CLEARANCE.search(question))
    if engine == "ЯМЗ-236М2" and valve_question and not other_topic:
        return yamz_236_valve_reply(applicable, automatic)
    verified = next((
        e for e in applicable if e.get("verified") and (e.get("answer_text") or e.get("norm"))
        and ((e.get("fault_code") == "F01" and valve_question)
             or (not automatic and matches_reviewed_topic(e, question)))
    ), None)
    if verified:
        prefix = "Проверка предполагаемого узла по руководству. " if automatic else ""
        subject = VALVE_CLEARANCE if verified.get("fault_code") == "F01" else f"reviewed:{verified['source_id']}"
        answer = verified.get("answer_text", "")
        if norm := verified.get("norm"):
            measurement = TechnicalNorm(**norm)
            answer = " ".join(filter(None, (measurement.render(), measurement.compare_observation(question), answer)))
        source = verified | {"quote": verified["text"]} if verified.get("text") else verified
        return {"kind": "evidence", "subject": subject, "text": prefix + answer, "evidence": [source]}
    # An unreviewed excerpt can be opened as a source candidate. It does not establish a procedure or a limit.
    applicable = [e for e in applicable if not e.get("verified")]
    refusal = NO_TICKET_EVIDENCE if automatic else NO_EVIDENCE
    if applicable:
        return {
            "kind": "evidence", "text": refusal + " Ниже приведён фрагмент для сверки.",
            "evidence": applicable[:1],
        }
    return {"kind": "evidence", "text": refusal, "evidence": []}


def unusable_diagnosis_reason(result: dict, engine: str = "", fuel: str = "") -> str | None:
    if conflict := diagnosis_conflict(result, engine, fuel):
        return conflict
    if result.get("status") == "check_failed" or result.get("signal_quality") == "bad":
        return "Запись непригодна. Повторите запись и выберите новую проверку."
    confidence = result.get("confidence")
    if confidence is not None and confidence < CONFIDENCE_MINIMUM:
        return "Уверенность модели ниже 0,50. Повторите запись и выберите новую проверку."
    return None


def make_verdict(result: dict, engine: str = "", fuel: str = "") -> dict:
    if reason := unusable_diagnosis_reason(result, engine, fuel):
        text = reason
    elif result["status"] == "anomaly":
        text = (f"Наблюдение модели. {result['description'].rstrip('.')}. "
                f"Инженерная гипотеза — {result['anomaly_title']}. "
                "Нужна очная проверка предполагаемого узла. Ищу применимое руководство.")
    else:
        text = (f"Норма. {result['description'].rstrip('.')}. "
                "Продолжить эксплуатацию в рамках штатных проверок.")
    if result["signal_quality"] == "warning":
        text += " В записи есть помехи."
    return {"kind": "verdict", "text": text}
