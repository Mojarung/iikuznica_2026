import logging
from contextlib import asynccontextmanager
from threading import BoundedSemaphore
from time import perf_counter
from uuid import uuid4

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from langgraph.checkpoint.postgres import PostgresSaver

from app.agent.chat_completion import GigaChat
from app.agent.graph import Agent
from app.api import fleet, photos, sessions, tickets
from app.config import Settings
from app.db import bootstrap, open_pool
from app.telemetry import Telemetry
from app.tickets.service import TicketError

log = logging.getLogger("uvicorn.error").getChild("mechanic")


def create_app(settings=None, *, pool=None, knowledge=None, http=None, vision_http=None) -> FastAPI:
    settings = settings or Settings()
    metrics = Telemetry()

    @asynccontextmanager
    async def lifespan(app):
        db_pool = pool or open_pool(settings)
        upstream = http or httpx.Client(trust_env=False)
        vision = vision_http
        text_client = None
        if knowledge is None:
            from app.knowledge.retrieve import Knowledge
            app.state.knowledge = Knowledge(settings)
        else:
            app.state.knowledge = knowledge
        try:
            if settings.reader_provider == "gigachat":
                text_client = GigaChat(settings.gigachat_credentials, settings.gigachat_scope, settings.gigachat_ca_pem)
            elif settings.reader_provider != "ollama":
                raise ValueError("READER_PROVIDER must be ollama or gigachat")
            if pool is None:
                db_pool.open(wait=True)
                bootstrap(db_pool)
            checkpoint = PostgresSaver(db_pool)
            # A deployment may start multiple API replicas simultaneously.
            with db_pool.connection() as conn:
                conn.execute("SELECT pg_advisory_lock(12126265)")
                try:
                    checkpoint.setup()
                finally:
                    conn.execute("SELECT pg_advisory_unlock(12126265)")
            app.state.pool = db_pool
            app.state.agent = Agent(settings, upstream, app.state.knowledge, checkpoint, text_http=text_client)
            if settings.photo_chat_enabled and not settings.photo_chat_manual_only and vision is None:
                vision = httpx.AsyncClient(trust_env=False)
            app.state.vision_http = vision
            yield
        finally:
            if text_client is not None:
                text_client.close()
            if vision_http is None and vision is not None:
                await vision.aclose()
            if http is None:
                upstream.close()
            if pool is None:
                db_pool.close()

    app = FastAPI(title="Цифровой механик", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.photo_slots = BoundedSemaphore(2)

    @app.middleware("http")
    async def trace(request: Request, call_next):
        request.state.trace_id = uuid4().hex
        start = perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Trace-ID"] = request.state.trace_id
            return response
        finally:
            route = getattr(request.scope.get("route"), "path", "unmatched")
            elapsed = perf_counter() - start
            metrics.record(route, status, elapsed)
            log.info("http trace_id=%s route=%s status=%s seconds=%.4f",
                     request.state.trace_id, route, status, elapsed)

    @app.exception_handler(TicketError)
    def ticket_error(request: Request, exc: TicketError):
        return JSONResponse(status_code=exc.status, content={"detail": str(exc)})

    @app.get("/health")
    def health():
        with app.state.pool.connection() as conn:
            conn.execute("SELECT 1")
        return {"status": "ok"}

    @app.get("/ready")
    def ready():
        with app.state.pool.connection() as conn:
            corpus = conn.execute(
                """SELECT v.version, v.expected_pages, count(p.pdf_page) AS checked_pages,
                          COALESCE(sum(p.fragment_count), 0) AS expected_points
                   FROM knowledge_versions v
                   LEFT JOIN knowledge_pages p USING (version)
                   WHERE v.active GROUP BY v.version"""
            ).fetchone()
        if not corpus or corpus["checked_pages"] != corpus["expected_pages"] or not corpus["expected_points"]:
            return JSONResponse(status_code=503, content={"status": "index_pending"})
        try:
            points = app.state.knowledge.client.count(f"manuals_{corpus['version']}", exact=True).count
        except Exception:
            return JSONResponse(status_code=503, content={"status": "index_unavailable"})
        if points != corpus["expected_points"]:
            return JSONResponse(status_code=503, content={"status": "index_incomplete"})
        return {"status": "ok", "corpus": corpus["version"], "pages": corpus["checked_pages"]}

    @app.get("/metrics", include_in_schema=False, response_class=PlainTextResponse)
    def prometheus():
        return metrics.export()

    for router in (fleet.router, photos.router, sessions.router, tickets.router):
        app.include_router(router, prefix="/api")
    return app


app = create_app()
