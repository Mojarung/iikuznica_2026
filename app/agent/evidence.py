import re


NO_EVIDENCE = (
    "В применимых руководствах не найдено достаточного основания для ответа. "
    "Уточните узел и условия проверки либо передайте машину на дефектовку."
)

TRAVEL = re.compile(r"перег(?:он|нат|н[ая])|д[оое]ехать|самоход|своим ходом|выпуск.{0,12}лини", re.I)


def make_reply(engine: str, candidates: list[dict], question: str, automatic=False) -> dict:
    applicable = [e for e in candidates if engine in e["engine_scope"]]
    verified = next((e for e in applicable if e.get("verified") and e.get("answer_text")), None)
    if verified:
        prefix = "Проверка для предполагаемого узла. " if automatic else ""
        return {"kind": "evidence", "text": prefix + verified["answer_text"], "evidence": [verified]}
    # An unreviewed excerpt can be opened as a source candidate. It does not establish a procedure or a limit.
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
