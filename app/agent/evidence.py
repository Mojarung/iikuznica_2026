import re
from unicodedata import normalize


NO_EVIDENCE = (
    "В применимых руководствах не найдено достаточного основания для ответа. "
    "Уточните узел и условия проверки либо передайте машину на дефектовку."
)

TRAVEL = re.compile(
    r"перег(?:он|нат|н[ая])|доехать|самоход|своим ходом|выпуск.{0,12}лини|"
    r"можно\s+(?:ли\s+)?(?:ездить|ехать|выезжать)", re.I,
)
ENGINE = re.compile(
    r"\b(ямз|yamz|змз|zmz)\s*[-‐‑‒–—−]?\s*"
    r"(\d{3,5}(?:\s*[мm]\s*\d+|[а-яa-z]+\d*|[.,]\d+|[-–]\d+)?)\b",
    re.I,
)
ENGINE_BRANDS = {"ямз": "ЯМЗ", "yamz": "ЯМЗ", "змз": "ЗМЗ", "zmz": "ЗМЗ"}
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


def mentioned_engines(question: str) -> set[str]:
    return {
        f"{ENGINE_BRANDS[brand.casefold()]}-{''.join(model.upper().split()).replace('M', 'М').replace(',', '.')}"
        for brand, model in ENGINE.findall(normalize("NFKC", question))
    }


def make_reply(engine: str, candidates: list[dict], question: str, automatic=False) -> dict:
    applicable = [e for e in candidates if engine in e["engine_scope"]]
    if OTHER_TOPIC.search(question):
        # A verified valve procedure does not support an unrelated measurement or operating condition.
        applicable = [e for e in applicable if e.get("fault_code") != "F01"]
    valve_question = bool(VALVE.search(question) and CLEARANCE.search(question))
    verified = next((
        e for e in applicable if e.get("verified") and e.get("answer_text")
        and e.get("fault_code") == "F01" and valve_question
    ), None)
    if verified:
        prefix = "Проверка для предполагаемого узла. " if automatic else ""
        return {"kind": "evidence", "subject": VALVE_CLEARANCE,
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
