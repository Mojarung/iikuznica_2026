import re
from unicodedata import normalize

from pydantic import BaseModel, Field

from app.knowledge.catalog import matches_reviewed_topic


NO_EVIDENCE = (
    "В применимых руководствах не найдено достаточного основания для ответа. "
    "Уточните узел и условия проверки либо передайте машину на дефектовку."
)

TRAVEL = re.compile(
    r"перег(?:он|нат|н[ая])|доехать|самоход|своим ходом|выпуск.{0,12}лини|"
    r"можно\s+(?:ли\s+)?(?:ездить|ехать|выезжать|выехать)|"
    r"выпустить\s+(?:машину\s+)?(?:на\s+линию|в\s+рейс)", re.I,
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
VALVE = re.compile(r"\bклапан\w*\b", re.I)
CLEARANCE = re.compile(r"\b(?:зазор\w*|регулир\w*|отрегулир\w*)\b", re.I)
OTHER_TOPIC = re.compile(
    r"давлен|редукцион|предохранительн|перепускн|обратн|работающ|на\s+ходу|"
    r"момент\s+затяж|диамет|износ\s+сед|подбор\s+детал", re.I,
)
TEMPERATURE_FOLLOW_UP = re.compile(
    r"^(?:а\s+)?(?:(?:можно\s+(?:ли\s+)?)?на\s+(?:горячем|прогретом|холодном)(?:\s+двигателе)?|"
    r"при\s+какой\s+температуре|через\s+сколько\s+(?:(?:времени|минут)\s+)?после\s+остановки)"
    r"\s*[?.!]*$", re.I,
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


class ReferenceChoice(BaseModel):
    passage: int = Field(ge=0, le=5, description="Номер выдержки, 0 при отсутствии ответа")
    start_line: int = Field(default=0, ge=0, description="Первая строка включительно, счёт с единицы")
    end_line: int = Field(default=0, ge=0, description="Последняя строка включительно")


def mentioned_engines(question: str) -> set[str]:
    text = normalize("NFKC", question)
    named = {
        f"{ENGINE_BRANDS[brand.casefold()]}-{''.join(model.upper().split()).replace('M', 'М').replace(',', '.')}"
        for brand, model in ENGINE.findall(text)
    }
    for short in SHORT_ENGINE.findall(text):
        model = short.upper().replace("M", "М").replace(",", ".")
        brand = "ЗМЗ" if model.startswith(("4090", "5234")) else "ЯМЗ"
        named.add(f"{brand}-{model}")
    return named


def cited_excerpt(engine: str, question: str, choices: list[dict], choice: ReferenceChoice) -> dict | None:
    from app.knowledge.retrieve import lexical_terms

    if choice is None or not 1 <= choice.passage <= len(choices):
        return None
    evidence = choices[choice.passage - 1]
    lines = evidence["text"].splitlines()
    if not (1 <= choice.start_line <= choice.end_line <= len(lines)
            and choice.end_line - choice.start_line < 9):
        return None
    excerpt = "\n".join(lines[choice.start_line - 1:choice.end_line]).strip()
    if not 25 <= len(excerpt) <= 950 or mentioned_engines(excerpt) - {engine}:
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


def make_reply(engine: str, candidates: list[dict], question: str, automatic=False) -> dict:
    applicable = [e for e in candidates if engine in e["engine_scope"]]
    if OTHER_TOPIC.search(question):
        # A verified valve procedure does not support an unrelated measurement or operating condition.
        applicable = [e for e in applicable if e.get("fault_code") != "F01"]
    valve_question = bool(VALVE.search(question) and CLEARANCE.search(question))
    verified = next((
        e for e in applicable if e.get("verified") and e.get("answer_text")
        and ((e.get("fault_code") == "F01" and valve_question)
             or (not automatic and matches_reviewed_topic(e, question)))
    ), None)
    if verified:
        prefix = "Проверка для предполагаемого узла. " if automatic else ""
        subject = VALVE_CLEARANCE if verified.get("fault_code") == "F01" else f"reviewed:{verified['source_id']}"
        return {"kind": "evidence", "subject": subject,
                "text": prefix + verified["answer_text"], "evidence": [verified]}
    # An unreviewed excerpt can be opened as a source candidate. It does not establish a procedure or a limit.
    applicable = [e for e in applicable if not e.get("verified")]
    if applicable:
        return {
            "kind": "evidence", "text": NO_EVIDENCE + " Ниже приведён фрагмент для сверки.",
            "evidence": applicable[:1],
        }
    return {"kind": "evidence", "text": NO_EVIDENCE, "evidence": []}


def make_verdict(result: dict) -> dict:
    titles = {"anomaly": "Подозрение на неисправность", "normal": "Норма", "check_failed": "Запись непригодна"}
    next_steps = {
        "anomaly": "Нужна проверка предполагаемого узла. Ищу применимое руководство.",
        "normal": "Продолжить штатную эксплуатацию в пределах этой акустической проверки.",
        "check_failed": "Повторите запись и выберите новую сессию.",
    }
    status = result["status"]
    text = f"{titles[status]}. {result['description']}. {next_steps[status]}"
    if result["anomaly_title"]:
        text += f" Предполагаемый узел — {result['anomaly_title']}."
    if result["signal_quality"] == "warning":
        text += " В записи есть помехи, уверенность модели снижена."
    return {"kind": "verdict", "text": text}
