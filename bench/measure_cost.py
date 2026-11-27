"""Profile synthetic fleet workflows through real API handlers, using the running demo services."""
import argparse
from collections import Counter
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from functools import wraps
import json
import hashlib
import logging
from pathlib import Path
import sys
from time import perf_counter, sleep
from unittest.mock import patch
from urllib.parse import urlparse
from uuid import uuid4

from fastapi.testclient import TestClient
from langchain_core.callbacks import BaseCallbackHandler

sys.path.insert(0, str(Path.cwd()))
from app.config import Settings
from app.agent import graph
from app.agent.chat_completion import log as usage_log
from app.knowledge.embeddings import model_path
from app.knowledge import retrieve
from app.main import create_app

DATA = Path("vendor/neurodvs/data/vehicles.json")
QUESTIONS = {
    "normal": ["Какой тепловой зазор клапанов на холодном двигателе?",
               "Покажи историю машины", "Как устроен масляный насос по руководству по ремонту?"],
    "anomaly": ["Какой тепловой зазор клапанов на холодном двигателе?",
                "Можно ли перегнать машину своим ходом?", "Где находится масляный насос и как он приводится?"],
    "check_failed": ["Покажи историю машины", "Можно ли перегнать машину своим ходом?",
                     "Как проверить исправность термостата по руководству?"],
}


class Meter(BaseCallbackHandler, logging.Handler):
    """One sequential request at a time, including TestClient background tasks."""
    def __init__(self):
        logging.Handler.__init__(self)
        self.steps = []
        self.step = None

    def emit(self, record):
        if self.step is None or not record.msg.startswith("usage model="):
            return
        model, prompt, completion, total, schema, finish = record.args
        self.step["events"].append({"name": "gigachat_usage", "model": model, "input": prompt,
                                    "output": completion, "total": total, "schema": schema, "finish": finish})

    @contextmanager
    def phase(self, label):
        self.step = {"step": label, "events": []}
        self.steps.append(self.step)
        start = perf_counter()
        try:
            yield self.step
        finally:
            self.step["seconds"] = round(perf_counter() - start, 6)
            self.step = None

    def timed(self, name, fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            start = perf_counter()
            record = {"name": name}
            self.step["events"].append(record)
            try:
                result = fn(*args, **kwargs)
                if name == "cache":
                    record["hit"] = result is not None
                return result
            except Exception as error:
                record["error"] = type(error).__name__
                raise
            finally:
                record["seconds"] = round(perf_counter() - start, 6)
        return wrapper

    def on_llm_end(self, response, **kwargs):
        for choices in response.generations:
            for generation in choices:
                usage = getattr(getattr(generation, "message", None), "usage_metadata", None)
                if usage:
                    self.step["events"].append({"name": "usage", "input": usage["input_tokens"],
                                                "output": usage["output_tokens"]})


class MeteredModel:
    def __init__(self, model, name, meter):
        self.model = model
        self.meter = meter
        self.invoke_measured = meter.timed(name, self.call)

    def call(self, prompt, **kwargs):
        return self.model.invoke(prompt, config={"callbacks": [self.meter]}, **kwargs)

    def invoke(self, prompt, **kwargs):
        return self.invoke_measured(prompt, **kwargs)


def call(api, method, url, **kwargs):
    return api.request(method, "/api" + url, **kwargs).raise_for_status().json()


def measure(register):
    settings = Settings()
    gigachat = settings.reader_provider == "gigachat"
    if not gigachat and (settings.llm_api_key or not settings.llm_model):
        raise ValueError("Run against the configured GigaChat or local Ollama demo")
    if urlparse(settings.ml_url).hostname != "mock-ml" or (register and urlparse(settings.toir_url).hostname != "mock-toir"):
        raise ValueError("This workflow is for the bundled Compose mocks only")
    vehicles = json.loads(DATA.read_text(encoding="utf-8"))["vehicles"]
    latest = Counter(max(v["sessions"], key=lambda x: x["checked_at"])["status"] for v in vehicles)
    candidates = [(s, v["engine_model"]) for v in vehicles if v["engine_model"] in {"ЯМЗ-236М2", "ЯМЗ-536"}
                  for s in v["sessions"]]
    report = {"measured_at": datetime.now(timezone.utc).isoformat(),
              "model": settings.reader_model if gigachat else settings.llm_model,
              "embedding": retrieve.MODEL_REVISION, "fleet_size": len(vehicles), "latest_status": latest, "scenarios": {}}
    report["graph_sha256"] = hashlib.sha256(Path(graph.__file__).read_bytes()).hexdigest()
    app = create_app(settings)
    with TestClient(app, headers={"X-Demo-Profile": "training"}) as api:
        agent = app.state.agent
        knowledge = app.state.knowledge
        meter = Meter()
        original_vectors = retrieve.vectors
        tokenizer = None
        if gigachat:
            from tokenizers import Tokenizer

            tokenizer = Tokenizer.from_file(str(model_path() / "tokenizer.json"))

        def embed(texts, *, query):
            # The normal implementation does the work when its iterator advances.
            def submit():
                event = meter.step["events"][-1]
                if tokenizer is not None:
                    prefix = "query: " if query else "passage: "
                    event["input"] = sum(len(tokenizer.encode(prefix + text).ids) for text in texts)
                return next(original_vectors(texts, query=query))

            yield meter.timed("query_embedding", submit)()

        if agent.selector is not None:
            agent.selector = MeteredModel(agent.selector, "route_model", meter)
        if agent.citation_picker is not None:
            agent.citation_picker = MeteredModel(agent.citation_picker, "citation_model", meter)
        knowledge.search = meter.timed("search", knowledge.search)
        knowledge.page_passages = meter.timed("page_expansion", knowledge.page_passages)
        # Give this replay its own expiring keys, so previous test traffic cannot pre-fill the scenario.
        namespace = "cost:" + uuid4().hex + ":"
        get, setex = knowledge.cache.get, knowledge.cache.setex
        knowledge.cache.get = meter.timed("cache", lambda key: get(namespace + key))
        knowledge.cache.setex = lambda key, ttl, value: setex(namespace + key, ttl, value)
        agent.diagnose = meter.timed("mock_diagnosis", agent.diagnose)
        with app.state.pool.connection() as conn:
            version = conn.execute("""SELECT version, extract(epoch from indexed_at-requested_at)::float AS seconds
                                      FROM knowledge_versions WHERE active""").fetchone()
            if not version:
                raise ValueError("No active index")
            existing = {r["session_id"] for r in conn.execute("SELECT session_id FROM tickets WHERE fleet_id='training'")}
            counts = conn.execute("""SELECT count(*) AS pages, count(DISTINCT manual_id) AS manuals,
                                     sum(fragment_count)::int AS fragments FROM knowledge_pages WHERE version=%s""",
                                  (version["version"],)).fetchone()
        report["index"] = version | counts
        with ExitStack() as hooks:
            if gigachat:
                hooks.callback(usage_log.setLevel, usage_log.level)
                usage_log.setLevel(logging.INFO)
                usage_log.addHandler(meter)
                hooks.callback(usage_log.removeHandler, meter)
                hooks.enter_context(patch.object(agent.text_http, "complete",
                                                 meter.timed("gigachat_call", agent.text_http.complete)))
            hooks.enter_context(patch.object(retrieve, "vectors", embed))
            for fn in ("make_verdict", "make_reply", "combine_answers", "extract_norm_reply", "procedure_reply",
                       "ranked_excerpts", "cited_excerpt"):
                hooks.enter_context(patch.object(graph, fn, meter.timed("answer_code", getattr(graph, fn))))
            for status, questions in QUESTIONS.items():
                options = [(s, engine) for s, engine in candidates if s["status"] == status and
                           (status != "anomaly" or (s["anomaly_type"] == "F01" and
                            (not register or (s["session_id"] not in existing
                             and s["signal_quality"] != "bad" and (s.get("confidence") or 0) >= 0.5))))]
                if not options:
                    raise ValueError(f"No eligible unused {status} training session; use a fresh demo stand")
                sample, engine = options[0]
                report.setdefault("sample_engines", {})[status] = engine
                meter.steps = []
                with meter.phase("open"):
                    dialog = call(api, "POST", "/dialogs", json={k: sample[k] for k in ("vehicle_id", "session_id")})
                url = "/dialogs/" + dialog["dialog_id"]
                with meter.phase("diagnose_and_automatic"):
                    call(api, "POST", url + "/diagnose", json={"version": dialog["version"]})
                    dialog = call(api, "GET", url)
                    assert dialog["diagnosis"]["status"] == status and not dialog["pending"]
                for i, question in enumerate([*questions, questions[0]]):
                    with meter.phase(f"q{i+1}" if i < 3 else "repeat_q1") as step:
                        dialog = call(api, "POST", url + "/messages", json={"version": dialog["version"], "question": question})
                        message = dialog["messages"][-1]
                        step.update(kind=message["kind"], model_status=message.get("model_status"), references=len(message.get("evidence", [])))
                if status == "anomaly" and sample["session_id"] not in existing:
                    with meter.phase("draft"):
                        dialog = call(api, "POST", url + "/ticket", json={"version": dialog["version"]})
                    if register:
                        with meter.phase("confirm_to_receipt") as step:
                            ticket = call(api, "POST", url + "/ticket/confirm", json={
                                "version": dialog["ticket"]["version"], "dialog_version": dialog["version"],
                                "warning_acknowledged": dialog["diagnosis"]["signal_quality"] == "warning",
                            })
                            deadline = perf_counter() + 25
                            while ticket["state"] in {"queued", "sending"} and perf_counter() < deadline:
                                sleep(.1)
                                ticket = call(api, "GET", url + "/ticket")
                            if ticket["state"] != "registered":
                                raise RuntimeError("No confirmed Mock TOiR receipt: " + ticket["state"])
                            step["registered"] = True
                report["scenarios"][status] = meter.steps
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--register-mock-ticket", action="store_true",
                     help="Register one synthetic training-fleet ticket in the bundled Mock TOiR")
    print(json.dumps(measure(cli.parse_args().register_mock_ticket), ensure_ascii=False, indent=2))

