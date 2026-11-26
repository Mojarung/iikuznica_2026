import logging
import re
import threading
from time import perf_counter
from typing import Literal, TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph

from app.agent.evidence import (
    NO_EVIDENCE, TEMPERATURE_FOLLOW_UP, TRAVEL, VALVE_CLEARANCE, make_reply, make_verdict, mentioned_engines,
)
from app.agent.tools import TOOLS
from app.integrations.ml import diagnose

log = logging.getLogger(__name__)
TICKET_REQUEST = re.compile(
    r"^(?:пожалуйста[, ]+|можно\s+)?(?:создай|создать|подготовь|подготовить|оформи|оформить|"
    r"сделай|сделать|составь|составить)\s+(?:мне\s+)?(?:черновик|заявку)\b", re.I,
)
DIAGNOSIS_REQUEST = re.compile(
    r"\b(?:проведи|запусти|повтори|получи|покажи|провести|повторить)\s+(?:результат\s+)?диагностик", re.I,
)
VALVE_QUERY = "Проверка и регулировка теплового зазора клапанов"


class Turn(TypedDict, total=False):
    intent: Literal["diagnose", "automatic", "question", "ticket"]
    fleet_id: str
    owner: str
    vehicle_id: str
    session_id: str
    engine: str
    question: str
    previous_subject: str | None
    diagnosis: dict | None
    tool: str
    search_question: str
    reply: dict
    trace_id: str
    model_status: str


class Agent:
    def __init__(self, settings, http, knowledge, checkpointer=None):
        self.settings = settings
        self.http = http
        self.knowledge = knowledge
        self.selector = build_selector(settings)
        self.model_slots = threading.BoundedSemaphore(5)
        graph = StateGraph(Turn)
        graph.add_node("choose", self.choose)
        graph.add_node("diagnose", self.diagnose)
        graph.add_node("search_manuals", self.search)
        graph.add_node("prepare_ticket", self.prepare)
        graph.add_edge(START, "choose")
        graph.add_conditional_edges("choose", lambda state: state["tool"], {
            "diagnose": "diagnose",
            "search_manuals": "search_manuals",
            "prepare_ticket": "prepare_ticket",
            "refuse": END,
        })
        for step in ("diagnose", "search_manuals", "prepare_ticket"):
            graph.add_edge(step, END)
        self.graph = graph.compile(checkpointer=checkpointer)

    def turn(self, intent, *, thread_id=None, **context):
        return self.graph.invoke(
            {"intent": intent, **context},
            {"configurable": {"thread_id": thread_id or uuid4().hex}, "recursion_limit": 8},
        )

    def choose(self, state: Turn) -> dict:
        fixed = {"diagnose": "diagnose", "automatic": "search_manuals", "ticket": "prepare_ticket"}
        if state["intent"] in fixed:
            return {"tool": fixed[state["intent"]]}
        question = state["question"].strip()
        conflicting = sorted(mentioned_engines(question) - {state["engine"]})
        if conflicting:
            return {"tool": "refuse", "reply": {
                "kind": "evidence", "evidence": [],
                "text": f"Выбран двигатель {state['engine']}, в вопросе указан "
                        f"{', '.join(conflicting)}. Для норм другого двигателя выберите соответствующую машину.",
            }}
        if TRAVEL.search(question):
            return {
                "tool": "refuse",
                "reply": {
                    "kind": "evidence", "evidence": [],
                    "text": "Данных для решения о перегоне недостаточно. "
                            "Передайте решение ответственному механику и запланируйте дефектовку.",
                },
            }
        if TEMPERATURE_FOLLOW_UP.fullmatch(question):
            if state.get("previous_subject") == VALVE_CLEARANCE:
                return {"tool": "search_manuals", "search_question": f"{VALVE_QUERY}. {question}"}
            return {"tool": "refuse", "reply": {
                "kind": "evidence", "evidence": [],
                "text": "Уточните, для какого узла и какой проверки нужна температура.",
            }}
        requested = "search_manuals"
        if TICKET_REQUEST.search(question):
            requested = "prepare_ticket"
        elif DIAGNOSIS_REQUEST.search(question):
            requested = "diagnose"
        selection = self.choose_with_model(state, requested) if self.selector else {"model_status": "disabled"}
        if "tool" in selection:
            return selection
        return {**selection, "tool": requested, "search_question": question}

    def choose_with_model(self, state: Turn, requested: str) -> dict:
        if not self.model_slots.acquire(blocking=False):
            return {"model_status": "overloaded"}
        try:
            message = self.selector.invoke([
                ("system", "Выбери ровно один инструмент. Справка по узлу и нормам → search_manuals. "
                           "Явный запрос на получение результата акустической проверки → diagnose. "
                           "Явный запрос на черновик → prepare_ticket. Используй только переданные ID. "
                           "Не добавляй чисел или условий в формулировку поиска. "
                           f"Выбраны {state['vehicle_id']} и {state['session_id']}"),
                ("human", state["question"]),
            ])
            log.info(
                "model_route trace_id=%s usage=%s", state.get("trace_id"),
                getattr(message, "usage_metadata", None),
            )
            if len(message.tool_calls) != 1:
                return {"model_status": "invalid"}
            call = message.tool_calls[0]
            tool_name, args = call["name"], call["args"]
            if tool_name != requested:
                return {"model_status": "invalid"}
            if tool_name == "diagnose" and (args.get("vehicle_id"), args.get("session_id")) == (
                state["vehicle_id"], state["session_id"],
            ):
                return {"tool": tool_name, "model_status": "ok"}
            if tool_name == "prepare_ticket":
                return {"tool": tool_name, "model_status": "ok"}
            if tool_name == "search_manuals":
                # Preserve the original question's numbers, terms and measurement conditions.
                return {"tool": tool_name, "search_question": state["question"], "model_status": "ok"}
            return {"model_status": "invalid"}
        except Exception as exc:
            log.warning("model_unavailable trace_id=%s error=%s", state.get("trace_id"), type(exc).__name__)
            status = "timeout" if "timeout" in type(exc).__name__.lower() else "unavailable"
            return {"model_status": status}
        finally:
            self.model_slots.release()

    def diagnose(self, state: Turn) -> dict:
        log.info("tool=diagnose trace_id=%s", state.get("trace_id"))
        result = diagnose(self.http, self.settings.ml_url, state["vehicle_id"], state["session_id"])
        snapshot = result.model_dump(mode="json")
        return {"diagnosis": snapshot, "reply": make_verdict(snapshot)}

    def search(self, state: Turn) -> dict:
        log.info("tool=search_manuals trace_id=%s", state.get("trace_id"))
        automatic = state["intent"] == "automatic"
        diagnosis = state.get("diagnosis") or {}
        if automatic and diagnosis.get("anomaly_type") == "F01":
            question = VALVE_QUERY
        elif automatic:
            question = " ".join(filter(None, (diagnosis.get("anomaly_title"), diagnosis.get("description"))))
        else:
            question = state.get("search_question") or state["question"]
        start = perf_counter()
        try:
            candidates = self.knowledge.search(state["fleet_id"], state["engine"], question)
        except Exception as exc:
            log.warning("manual_search_unavailable trace_id=%s error=%s", state.get("trace_id"), type(exc).__name__)
            return {"reply": {"kind": "error", "evidence": [],
                              "text": "Поиск по руководствам сейчас недоступен. Повторите вопрос позже."}}
        log.info("search_complete trace_id=%s seconds=%.4f hits=%d", state.get("trace_id"),
                 perf_counter() - start, len(candidates))
        reply = make_reply(state["engine"], candidates, question, automatic)
        if not automatic and diagnosis.get("status") in {"normal", "check_failed"} and reply["text"] != NO_EVIDENCE:
            reply["text"] = "Справка по руководству. " + reply["text"]
        return {"reply": reply}

    def prepare(self, state: Turn) -> dict:
        log.info("tool=prepare_ticket trace_id=%s", state.get("trace_id"))
        return {"reply": {"kind": "ticket", "text": "Подготовка черновика дефектовки."}}


def build_selector(settings):
    if not settings.llm_model:
        return None
    if not settings.llm_api_key:
        from langchain_ollama import ChatOllama

        model = ChatOllama(
            model=settings.llm_model, base_url=settings.llm_base_url or "http://localhost:11434",
            temperature=0, reasoning=False, num_ctx=4096, num_predict=100,
            client_kwargs={"timeout": 7},
        )
    else:
        from langchain_openai import ChatOpenAI

        model = ChatOpenAI(
            model=settings.llm_model, base_url=settings.llm_base_url, api_key=settings.llm_api_key,
            temperature=0, timeout=7, max_retries=0,
        )
    return model.bind_tools(list(TOOLS))
