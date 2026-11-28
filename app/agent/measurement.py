"""Compare a mechanic's observation with a revision-checked maintenance rule."""

import hashlib
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from app.agent.chat_completion import request_structured
from app.agent.evidence import mentioned_engines
from app.agent.norm_evidence import quantities
from app.knowledge.retrieve import lexical_terms

ENGINE = "ЗМЗ-5234.10"
MANUAL = "zmz-5234-rk"
REVISION = "1abd24d9c7f81167a895bec4372bc439e85995aa6207349d8b6e8edb4eac9c09"


@dataclass(frozen=True)
class Rule:
    page: int
    start: str
    end: str
    clause_digest: str
    label: str
    component_terms: str


RULES = {
    "electrode_gap": Rule(65, "Величина зазора между электродами свечи", "(рис.39).",
                         "0dc6fb11b6fc8410b6736a621019ccaae63758f8ebfe18f9f1d1c139d340341d",
                         "Зазор между электродами свечи", "электрод свеча"),
    "valve_clearance": Rule(21, "Зазор на холодном двигателе должен быть", "мм на холодном двигателе.",
                           "48b90aea7880909853deebbfd2118ede9993114f0e8680f850546416c548f3f1",
                           "Тепловой зазор клапана", "клапан впускной выпускной коромысло"),
}

# Parse physical quantities only. Intent and subject are resolved separately.
LENGTH = re.compile(r"(?<![\w.,])([−+-]?\d+(?:[.,]\d+)?)\s*"
                    r"(микрометр(?:а|ов|ы)?|миллиметр(?:а|ов|ы)?|сантиметр(?:а|ов|ы)?|мкм|[µμ]m|мм|см)\b", re.I)


class Observation(BaseModel):
    subject: Literal["electrode_gap", "valve_clearance", "changed_parameter", "other"]
    continues_measurement: bool
    adjustment: Literal["cold", "warm", "unknown"]
    continuous_hot_edge_knock: Literal["yes", "no", "unknown"]
    valve: Literal["intake", "exhaust", "unknown"]
    cylinder: int = Field(ge=0, le=8, description="0 если цилиндр неизвестен")


PROMPT = """Разбери смысл вопроса механика. Не рассчитывай числа и не ставь диагноз.
electrode_gap — механик сверяет фактическое или предложенное расстояние между электродами свечи.
valve_clearance — такая же сверка теплового зазора клапана. other — любой иной запрос, в том числе
справка о норме без измерения, запрос результата диагностической записи, операция, источник.
Перевод единиц и проверка допуска того же замера — одна сверка. Между электродами — electrode_gap.
При одной поправке числа продолжай предмет предыдущей сверки. Если предмет неизвестен, выбирай other.
changed_parameter — явная поправка, что прошлый замер относился к иному параметру (например толщине детали).
continues_measurement=true только если пользователь уточняет предшествующее сравнение или исправляет запись
числа, в том числе меняет номер цилиндра при тех же условиях. Только тогда бери неизменённые поля
из previous. Для нового вопроса о другом замере не переноси условия.
adjustment — температура двигателя именно при установке или замере. Отдельно отметь наблюдался ли
непрерывный стук крайних клапанов на прогретом двигателе (yes только при наличии всех этих условий).
Определи сторону клапана и номер его цилиндра. Недостающие условия — unknown, номер — 0."""


# Ignore intervals supplied by the user: neither endpoint is an individual reading.
INTERVAL = re.compile(r"\d\s*(?:[-–—…±]|\.{2,}|до)\s*$", re.I)


def measured_lengths(question):
    values = []
    for match in LENGTH.finditer(question):
        number, unit = match.groups()
        if INTERVAL.search(question[:match.start()]):
            return []
        unit = unit.lower()
        factor = Decimal("0.001") if unit.startswith(("микро", "мк", "µ", "μ")) else (
            Decimal(10) if unit.startswith(("санти", "см")) else Decimal(1))
        values.append(Decimal(number.replace(",", ".").replace("−", "-")) * factor)
    return values


def proof(knowledge, fleet_id, engine, rule):
    anchor = {"engine_scope": [engine], "manual_id": MANUAL, "pdf_page": rule.page, "source_sha256": REVISION}
    for hit in knowledge.page_passages(fleet_id, engine, [anchor]):
        if (engine not in hit.get("engine_scope", ()) or hit.get("manual_id") != MANUAL or
                hit.get("pdf_page") != rule.page or hit.get("source_sha256") != REVISION or not hit.get("source_id")):
            continue
        text = " ".join(hit["text"].split())
        start = text.find(rule.start)
        end = text.find(rule.end, start)
        if start < 0 or end < 0:
            continue
        quote = text[start:end + len(rule.end)]
        if hashlib.sha256(quote.encode()).hexdigest() == rule.clause_digest:
            return hit | {"quote": quote}


def fmt(value):
    return format(value, "f").replace(".", ",")


def evaluate(observation, value, source):
    rule = RULES[observation.subject]
    ranges = [(lo, hi) for lo, hi, kind, unit in quantities(source["quote"]) if kind == "range" and unit == "мм"]
    conditional = observation.subject == "valve_clearance"
    if len(ranges) != (2 if conditional else 1):
        return None
    index = 0
    reason = ""
    if conditional:
        if observation.adjustment != "cold":
            return "Допуск указан для холодного двигателя. Уточните, при какой температуре измерен зазор."
        if value < ranges[0][0] and ranges[1][0] <= value <= ranges[1][1]:
            allowed = {"intake": {1, 8}, "exhaust": {4, 5}}
            possible = (not observation.cylinder or observation.valve == "unknown"
                        or observation.cylinder in allowed[observation.valve])
            if possible and observation.continuous_hot_edge_knock != "no":
                if (observation.continuous_hot_edge_knock != "yes" or not observation.cylinder
                        or observation.valve == "unknown"):
                    return ("Для уменьшенного зазора уточните номер цилиндра, впуск или выпуск и был ли "
                            "на прогретом двигателе непрерывный стук у края головки.")
                index = 1
                reason = " При описанном стуке руководство разрешает уменьшенный зазор для этого клапана."
            elif not possible:
                reason = " Этот клапан вне перечня для уменьшенного зазора."
    lo, hi = ranges[index]
    verdict = ("ниже нижней границы" if value < lo else "выше верхней границы" if value > hi
               else "в допуске, на нижней границе" if value == lo else
               "в допуске, на верхней границе" if value == hi else "в допуске")
    return f"{rule.label} {fmt(value)} мм — {verdict}. Диапазон по руководству {fmt(lo)}–{fmt(hi)} мм.{reason}"


def measurement_reply(agent, row, question):
    engine = row["engine"]
    if engine != ENGINE or not agent.settings.dialog_context_model or mentioned_engines(question) - {engine}:
        return None
    previous_turn = row["messages"][-1] if row["messages"] else {}
    previous = previous_turn.get("measurement") if previous_turn.get("role") == "assistant" else None
    values = measured_lengths(question)
    if len(values) > 1 or (not previous and not values):
        return None
    if not agent.model_slots.acquire(timeout=2):
        return None
    try:
        selection, _ = request_structured(
            agent.text_http, agent.settings.reader_base_url or agent.settings.llm_base_url or "http://127.0.0.1:11434",
            agent.settings.dialog_context_model, Observation, PROMPT,
            json.dumps({"question": question, "previous": previous}, ensure_ascii=False),
            num_predict=200, timeout=15,
        )
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None
    finally:
        agent.model_slots.release()
    if selection.subject == "changed_parameter" and previous:
        return {"kind": "evidence", "text": "Предыдущий вывод отменяется. Для нового параметра нужен отдельный допуск.",
                "evidence": []}
    rule = RULES.get(selection.subject)
    if not rule:
        return None
    continues = bool(previous and selection.continues_measurement and previous["subject"] == selection.subject)
    if not continues and not set(lexical_terms(question)).intersection(lexical_terms(rule.component_terms)):
        return None
    if values:
        value = values[0]
    elif continues:
        if re.search(r"(?<!\w)[−+-]?\d+(?:[.,]\d+)?", question):
            return {"kind": "evidence", "text": "Уточните новое измеренное значение и единицу измерения.",
                    "evidence": []}
        value = Decimal(previous["value_mm"])
    else:
        return None
    source = proof(agent.knowledge, row["fleet_id"], engine, rule)
    if source and (text := evaluate(selection, value, source)):
        return {"kind": "evidence", "text": text, "subject": rule.label, "evidence": [source],
                "measurement": selection.model_dump() | {"value_mm": str(value)}}
    return {"kind": "no_evidence", "text": "Для сравнения замера нужна подтверждённая страница с допуском.", "evidence": []}
