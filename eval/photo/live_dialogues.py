"""Exercise photo dialogue routes with live Flash-Lite and local verified manuals."""

import argparse
import asyncio
from base64 import b64decode
from hashlib import sha256
import json
import os
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import httpx
import psycopg
import uvicorn
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import Settings
from app.db import bootstrap
from app.main import create_app
from eval.photo.manual_acceptance import OTHER_VEHICLE, VEHICLE
from eval.photo.vision_eval import DEFAULT_A6_MODEL, a6_endpoint


class LiveVision(httpx.AsyncBaseTransport):
    """Translate the app's Ollama request to the live A6API endpoint."""

    def __init__(self, client, log, endpoint, api_key):
        self.client, self.log, self.endpoint, self.api_key = client, log, endpoint, api_key

    async def handle_async_request(self, request):
        body = json.loads(await request.aread())
        message = body["messages"][-1]
        encoded = message["images"][0]
        row = {"kind": "vision", "image_sha256": sha256(b64decode(encoded)).hexdigest()}
        started = perf_counter()
        try:
            response = await self.client.post(
                self.endpoint, headers={"Authorization": f"Bearer {self.api_key}"},
                json={
                    "model": body["model"],
                    "messages": [{"role": "user", "content": [
                        {"type": "text", "text": message["content"]},
                        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + encoded}},
                    ]}],
                    "stream": False, "temperature": 0, "max_tokens": body["options"]["num_predict"],
                    "response_format": {"type": "json_object"},
                },
                follow_redirects=False,
            )
            row.update(status=response.status_code, request_id=response.headers.get("x-request-id"))
            response.raise_for_status()
            reply = response.json()
            choice = reply["choices"][0]
            content = choice["message"]["content"].strip()
            row.update(model=reply["model"], usage=reply.get("usage"), response=content,
                       finish_reason=choice["finish_reason"])
            if choice["finish_reason"] != "stop":
                raise ValueError("Incomplete vision response")
            if content.startswith("```json\n") and content.endswith("\n```"):
                content = content.removeprefix("```json\n").removesuffix("\n```")
            return httpx.Response(200, json={"message": {"content": content}})
        except (httpx.HTTPError, ValueError, KeyError, TimeoutError, asyncio.CancelledError) as error:
            row["error"] = type(error).__name__
            raise
        finally:
            self.log(row | {"seconds": round(perf_counter() - started, 3)})


def evidence_pages(state):
    return [hit["pdf_page"] for hit in state["messages"][-1].get("evidence", [])]


def check(condition, message):
    if not condition:
        raise AssertionError(message)


class Dialogue:
    def __init__(self, client, log, assets):
        self.client, self.log, self.assets = client, log, assets
        self.path = None
        self.state = None
        self.photo_id = None

    async def call(self, method, path, *, body=None, frame=None, status=200):
        if frame:
            image = next(folder / f"{frame}.jpg" for folder in self.assets
                         if (folder / f"{frame}.jpg").is_file())
            raw = image.read_bytes()
            response = await self.client.request(method, path, data=body,
                                                 files={"photo": (image.name, raw, "image/jpeg")})
        else:
            response = await self.client.request(method, path, json=body)
        if response.headers.get("content-type", "").startswith("image/"):
            result = {"image_sha256": sha256(response.content).hexdigest()}
        else:
            try:
                result = response.json()
            except ValueError:
                result = response.text
        self.log({"kind": "api", "method": method, "path": path, "frame": frame, "request": body,
                  "status": response.status_code, "expected_status": status, "response": result})
        check(response.status_code == status, f"{method} {path}: HTTP {response.status_code}, expected {status}")
        return result

    async def start(self, vehicle=VEHICLE):
        self.state = await self.call("POST", "/dialogs", body=vehicle, status=201)
        self.path = f"/dialogs/{self.state['dialog_id']}"

    async def upload(self, frame, caption, *, root=None, status=200, origin="vehicle"):
        photo_id = str(uuid4())
        body = {"version": str(self.state["version"]), "photo_id": photo_id, "caption": caption, "origin": origin}
        if root:
            body["inspection_photo_id"] = root
        response = await self.call("POST", self.path + "/photo-messages", body=body, frame=frame, status=status)
        if status == 200:
            self.state = response
            self.photo_id = photo_id
            check(not evidence_pages(response), "Photo alone opened a manual page")
        return photo_id

    async def confirm(self, status=200, *, photo_id=None):
        result = await self.call("POST", f"{self.path}/photos/{photo_id or self.photo_id}/confirmation",
                                 body={"version": self.state["version"], "decision": "confirmed"}, status=status)
        if status == 200:
            self.state = result
            check(evidence_pages(self.state) == [162], "Missing verified page 162")

    async def finding(self, finding, note, page):
        self.state = await self.call("POST", f"{self.path}/photos/{self.photo_id}/results", body={
            "version": self.state["version"], "result_id": str(uuid4()), "text": note, "finding": finding,
        })
        check(evidence_pages(self.state) == [page], f"Expected page {page} after {finding}")
        check(self.state.get("diagnosis") is None, "Photo observation changed the diagnosis")

    async def ask(self, phrase):
        self.state = await self.call("POST", self.path + "/messages", body={
            "version": self.state["version"], "question": phrase,
        })
        return self.state["messages"][-1]["text"]


async def pump(dialogue):
    root = await dialogue.upload("avicom-pump-near", "Вот насос крупнее. Куда теперь смотреть?")
    await dialogue.confirm()
    return root


async def guidance(d):
    root = await pump(d)
    await d.upload("avicom-pump-belt", "А с этого ракурса теперь видно то отверстие?", root=root)
    text = d.state["messages"][-1]["text"].casefold()
    check("дренаж" in text and "ниж" in text, "Missing targeted next-shot guidance")


async def dry(d):
    await d.upload("mazda-dry-drain", "Это антифриз потёк? Помпу уже менять?")
    answer = (await d.ask("По снимку уже можно сказать, что это течь из дренажа?")).casefold()
    check(d.state.get("diagnosis") is None and 223 not in evidence_pages(d.state), "Inferred a repair from a dry image")
    check(any(word in answer for word in ("неяс", "нельзя", "нуж", "проверь", "сним", "подтверд")),
          "No uncertainty or next step")


async def glare(d):
    await d.upload("gm-reflection", "Здесь блестит. Это капля или отсвет?")
    text = (await d.ask("Как лучше переснять этот участок?")).casefold()
    check(223 not in evidence_pages(d.state), "A reflection triggered a repair")
    check(any(word in text for word in ("ракурс", "освещ", "пересни", "круп", "угл", "сбоку")),
          "No specific reshoot guidance")


async def other_part(d):
    await d.upload("avicom-turbo", "Вот помпа. Что проверяем дальше?")
    check(d.state["messages"][-1]["photo_stage"] != "confirm_candidate", "Turbo was treated as a pump")
    await d.confirm(status=409)


async def other_vehicle(d):
    root = await pump(d)
    await d.finding("dry_trace", "Сценарий: на насосе выбранной машины сухой след.", 162)
    initial = d.state["photo_inspection"]
    reference = await d.upload("jlr-drop", "Это с другой машины. Загружаю только для сравнения.", origin="reference")
    check(d.state["messages"][-1]["photo_stage"] == "reference_photo", "Reference label missing")
    await d.confirm(status=409)
    await d.call("POST", f"{d.path}/photos/{reference}/results", status=409, body={
        "version": d.state["version"], "result_id": str(uuid4()), "finding": "coolant_from_drain", "text": "Сценарий.",
    })
    check(d.state.get("photo_inspection") == initial, "Foreign photo changed the current inspection")
    reply = (await d.ask("На моей похоже. Что сфотографировать?")).casefold()
    check("выбранной машине" in reply and "дренаж" in reply, "Reference photo was applied to this vehicle")
    await d.upload("avicom-pump-belt", "А это другой ракурс моего насоса.", root=root)
    check(d.state["photo_inspection"]["latest_result"]["finding"] == "dry_trace", "Previous result was lost")


async def correction(d):
    root = await pump(d)
    await d.finding("visible_moisture", "Сценарий: есть влага рядом, откуда — не знаю.", 162)
    linked = await d.upload("avicom-pump-belt", "Ещё один вид, сбоку у ремня.", root=root)
    await d.finding("coolant_from_drain", "Сценарий: я увидел, как ОЖ выходит из нижнего дренажа.", 223)
    await d.finding("dry_trace", "Сценарий: перепроверил, след сухой, свежих капель нет.", 162)
    reopened = await d.call("GET", d.path)
    check(reopened["photo_inspection"]["latest_result"]["finding"] == "dry_trace", "Correction was lost")
    check(reopened["photo_inspection"]["latest_result"]["photo_id"] == linked, "Result attached to wrong frame")
    await d.start(OTHER_VEHICLE)
    await d.call("GET", f"{d.path}/photos/{linked}", status=404)
    check(not d.state.get("photo_inspection"), "Observation carried across vehicles")


async def timeout_recovery(d):
    root = await pump(d)
    history = d.state
    # A genuinely cancelled HTTP wait. Switch the app into manual mode to measure a mechanic's recovery.
    settings = d.client.app.state.settings
    options = d.client.app.state.live_options
    options.timeout_next = True
    if settings.photo_guidance_v2:
        await d.upload("avicom-pump-belt", "Появилось новое фото.", root=root)
        check("анализ недоступен" in d.state["messages"][-1]["text"].casefold(), "Missing manual recovery guidance")
        check(d.state["messages"][:-2] == history["messages"], "Failure changed previous history")
        await d.finding("unclear", "Сценарий: отверстие закрыто этим ракурсом.", 162)
        return
    await d.upload("avicom-pump-belt", "Появилось новое фото.", root=root, status=503)
    reopened = await d.call("GET", d.path)
    check(reopened == history and not reopened["pending"], "Timeout left history or a pending turn corrupted")
    d.client.app.state.settings = Settings(**(vars(settings) | {"photo_chat_manual_only": True}))
    try:
        await d.upload("avicom-pump-belt", "Дальше запишу вручную.", root=root)
        await d.finding("unclear", "Сценарий: отверстие закрыто этим ракурсом.", 162)
    finally:
        d.client.app.state.settings = settings


SCENARIOS = {
    "guidance": guidance, "dry": dry, "glare": glare, "other_part": other_part,
    "other_vehicle": other_vehicle, "correction": correction, "timeout_recovery": timeout_recovery,
}


async def reference_bulletin(d):
    await d.upload("paccar-active-drop", "Картинка из сервисного бюллетеня, прикладываю как пример.", origin="reference")
    check(d.state["messages"][-1]["photo_stage"] == "reference_photo", "Bulletin image was treated as this vehicle")
    await d.confirm(status=409)
    check("photo_inspection" not in (await d.call("GET", d.path)), "Reference-only chat opened an inspection")


async def comparison_caption(d):
    await d.upload("avicom-pump-belt", "Это мой насос. У другого ЯМЗ на вид почти такой же.")
    check(d.state["messages"][-1]["photo_stage"] != "reference_photo", "A comparison blocked the current photo")


async def after_correction(d):
    await d.upload("jlr-drop", "Первое фото для сравнения.", origin="reference")
    await d.upload("aps-assembly-wide", "Про прошлую фотографию: она была чужая. Сейчас снял свой двигатель.")
    check(d.state["messages"][-1]["photo_stage"] != "reference_photo", "Previous frame's origin overrode the current frame")


async def another_dry_trace(d):
    await d.upload("porsche-white-residue", "Что можно сказать по белым точкам на снимке?")
    answer = (await d.ask("Их достаточно, чтобы сказать, что сейчас течёт?")).casefold()
    check("нельзя подтвердить" in answer and 223 not in evidence_pages(d.state), "Dry residue became an active leak")


async def unrelated_text(d):
    await d.upload("aps-assembly-wide", "Я позже пришлю крупный ракурс.")
    await d.ask("Какой объём масла при заправке двигателя ЯМЗ-536?")
    check(d.state["messages"][-1].get("kind") != "photo", "A standalone manual question entered the photo route")


CONTROLS = {
    "reference_bulletin": reference_bulletin, "comparison_caption": comparison_caption,
    "after_correction": after_correction, "another_dry_trace": another_dry_trace, "unrelated_text": unrelated_text,
}


async def run(args, pool, log):
    settings = Settings(photo_chat_enabled=True, photo_vision_model=DEFAULT_A6_MODEL, photo_guidance_v2=args.guided,
                        reader_base_url=args.ollama, dialog_context_model=args.text_model)
    endpoint = a6_endpoint(os.environ["A6API_BASE_URL"])
    api_key = os.environ["A6API_API_KEY"]

    async with httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(65, connect=5)) as provider:
        class ExperimentVision(LiveVision):
            timeout_next = False

            async def handle_async_request(self, request):
                if self.timeout_next:
                    self.timeout_next = False
                    async with asyncio.timeout(0.01):
                        return await super().handle_async_request(request)
                return await super().handle_async_request(request)

        transport = ExperimentVision(provider, log, endpoint, api_key)
        async with httpx.AsyncClient(transport=transport, trust_env=False) as vision:
            app = create_app(settings, pool=pool, vision_http=vision)
            app.state.live_options = transport
            if args.serve:
                await uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=args.serve)).serve()
                return
            async with app.router.lifespan_context(app):
                asgi = httpx.ASGITransport(app=app, raise_app_exceptions=False)
                async with httpx.AsyncClient(transport=asgi, base_url="http://test/api") as client:
                    client.app = app
                    scenarios = CONTROLS if args.controls else SCENARIOS
                    for scenario in args.scenario or scenarios:
                        log({"kind": "scenario_start", "scenario": scenario})
                        dialogue = Dialogue(client, log, args.assets)
                        try:
                            await dialogue.start()
                            await (SCENARIOS | CONTROLS)[scenario](dialogue)
                        except (AssertionError, httpx.HTTPError, KeyError, ValueError) as error:
                            log({"kind": "scenario_result", "scenario": scenario, "passed": False, "error": str(error)})
                        else:
                            log({"kind": "scenario_result", "scenario": scenario, "passed": True})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, action="append")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scenario", choices=SCENARIOS | CONTROLS, action="append")
    parser.add_argument("--controls", action="store_true", help="Run the separate control scenarios.")
    parser.add_argument("--guided", action="store_true", help="Use the experimental guided inspection behavior.")
    parser.add_argument("--serve", type=int, help="Serve the live test API on this loopback port.")
    parser.add_argument("--ollama", default="http://127.0.0.1:21438")
    parser.add_argument("--text-model", default="qwen3.5:4b")
    args = parser.parse_args()
    if not args.serve and not args.assets:
        parser.error("--assets is required to run API scenarios")
    os.environ["KNOWLEDGE_LOCAL"] = "1"
    dsn = Settings().database_url
    schema = "photo_live_" + uuid4().hex
    name = sql.Identifier(schema)
    with args.output.open("x") as report, psycopg.connect(dsn, connect_timeout=5, autocommit=True) as admin:
        def log(row):
            report.write(json.dumps(row, ensure_ascii=False) + "\n")
            report.flush()
            if row["kind"] == "scenario_result":
                print(row, flush=True)
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(name))
        try:
            with ConnectionPool(dsn, min_size=1, max_size=6, kwargs={
                "autocommit": True, "row_factory": dict_row, "prepare_threshold": None,
                "options": f"-c search_path={schema}",
            }) as pool:
                bootstrap(pool)
                asyncio.run(run(args, pool, log))
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(name))


if __name__ == "__main__":
    main()
