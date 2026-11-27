import asyncio
from io import BytesIO
from pathlib import Path
import json
from threading import Event
from uuid import uuid4

import httpx
from PIL import Image
import pytest

from app.agent.photo_inspection import COOLANT_QUERY, MANUAL_DIGEST
from app.config import Settings
from app.db import migrate
from app.fleet.seed import read_fleet, seed_fleet
from app.integrations import vision
from app.main import create_app


def jpeg():
    buffer = BytesIO()
    Image.new("RGB", (320, 240)).save(buffer, "JPEG")
    return buffer.getvalue()


def photo_body(version, *, photo_id=None):
    return {
        "data": {"version": str(version), "photo_id": str(photo_id or uuid4()), "caption": "След влаги"},
        "files": {"photo": ("pump.jpg", jpeg(), "image/jpeg")},
    }


def seed(pg):
    with pg.connection() as conn:
        seed_fleet(conn, "demo", read_fleet(Path("vendor/neurodvs/data/vehicles.json")))


async def create_dialog(client):
    response = await client.post("/api/dialogs", json={"vehicle_id": "O727CA198", "session_id": "S-0051"})
    assert response.status_code == 201
    return "/api/dialogs/" + response.json()["dialog_id"]


def visible_pump(_):
    return httpx.Response(200, json={"message": {"content": (
        '{"view":"local","part":"possible_water_pump","trace":"possible_moisture"}'
    )}})


class Manual:
    def search(self, fleet, engine, query, **_kwargs):
        assert (fleet, engine) == ("demo", "ЯМЗ-536")
        if query == COOLANT_QUERY:
            return [{
                "source_id": "pump-223", "manual_id": "yamz-536-re", "manual": "536.3902150 РЭ",
                "verified": True, "pdf_page": 223, "source_sha256": MANUAL_DIGEST,
                "engine_scope": [engine],
                "text": "21.1 Подтекает ОЖ из дренажного отверстия водяного насоса\nЗаменить водяной насос",
            }]
        return [{
            "source_id": "pump-162", "manual_id": "yamz-536-re", "manual": "536.3902150 РЭ",
            "verified": True, "pdf_page": 162, "source_sha256": MANUAL_DIGEST,
            "engine_scope": [engine], "text": "Проверить отсутствие течи из дренажного отверстия. Конденсат.",
        }]

    def original(self, *_):
        return Path(__file__)


def test_migration_preserves_photos_saved_before_structured_observations(pg):
    seed(pg)
    dialog_id, photo_id, photo_bytes = uuid4(), uuid4(), jpeg()
    with pg.connection() as conn:
        conn.execute("ALTER TABLE dialog_photo_turns DROP COLUMN observation")
        conn.execute("DELETE FROM schema_migrations WHERE name = '008_dialog_photo_observation.sql'")
        conn.execute("""INSERT INTO dialogs (dialog_id, fleet_id, owner, vehicle_id, session_id)
                        VALUES (%s, 'demo', 'mechanic', 'O727CA198', 'S-0051')""", (dialog_id,))
        conn.execute("""INSERT INTO dialog_photo_turns
                        (dialog_id, photo_id, input_digest, image_jpeg, assessment)
                        VALUES (%s, %s, %s, %s, 'no_visible_trace')""",
                     (dialog_id, photo_id, "a" * 64, photo_bytes))
        migrate(conn)
        row = conn.execute("""SELECT image_jpeg, assessment, observation FROM dialog_photo_turns
                              WHERE dialog_id = %s AND photo_id = %s""", (dialog_id, photo_id)).fetchone()
    assert row == {"image_jpeg": photo_bytes, "assessment": "no_visible_trace", "observation": {}}


def test_photo_commit_confirmation_and_owner(pg):
    seed(pg)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(visible_pump)) as model:
            app = create_app(Settings(photo_chat_enabled=True), pool=pg, knowledge=Manual(), vision_http=model)
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test",
            ) as client:
                url = await create_dialog(client)
                body = photo_body(1)
                photo = await client.post(url + "/photo-messages", **body)
                assert photo.status_code == 200
                state = photo.json()
                first_reply = state["messages"][-1]
                assert first_reply["photo_stage"] == "confirm_candidate"
                assert first_reply["text"].startswith("На фото может быть водяной насос.")
                assert "Если сомневаетесь, добавьте новый ракурс" in first_reply["text"]
                assert "корпус насоса и место его установки" in first_reply["text"]
                assert first_reply["evidence"] == []
                assert state["photo_inspection"]["confirmed_step"] is None
                assert not state["photo_inspection"]["result_available"]
                assert state["diagnosis"] is None
                assert (await client.post(url + "/photo-messages", **body)).json() == photo.json()
                image_url = url + "/photos/" + body["data"]["photo_id"]
                image = await client.get(image_url)
                assert image.headers["content-type"] == "image/jpeg"
                assert image.headers["cache-control"] == "private, no-store"
                foreign = {"X-Demo-Profile": "chief"}
                assert (await client.get(image_url, headers=foreign)).status_code == 404
                decision = {"version": 2, "decision": "confirmed"}
                assert (await client.post(image_url + "/confirmation", json=decision, headers=foreign)).status_code == 404
                set_engine = """UPDATE vehicles SET profile = jsonb_set(profile, '{engine_model}', to_jsonb(%s::text))
                                WHERE fleet_id = 'demo' AND vehicle_id = 'O727CA198'"""
                with pg.connection() as conn:
                    conn.execute(set_engine, ("ЯМЗ-236М2",))
                assert (await client.post(image_url + "/confirmation", json=decision)).status_code == 422
                other_engine = (await client.get(url)).json()
                assert "photo_inspection" not in other_engine
                assert other_engine["messages"] == photo.json()["messages"]
                with pg.connection() as conn:
                    conn.execute(set_engine, ("ЯМЗ-536",))
                confirmed = await client.post(image_url + "/confirmation", json=decision)
                assert confirmed.status_code == 200
                assert confirmed.json()["messages"][-1]["evidence"][0]["pdf_page"] == 162
                assert confirmed.json()["ticket"] is None
                assert (await client.post(image_url + "/confirmation", json=decision)).json() == confirmed.json()
                assert (await client.post(image_url + "/confirmation", json=decision | {"decision": "rejected"})).status_code == 409
                result = {"version": 3, "result_id": str(uuid4()), "text": "Две капли за 3 минуты."}
                recorded = await client.post(image_url + "/results", json=result)
                assert recorded.status_code == 200
                assert recorded.json()["photo_inspection"]["latest_result"]["text"] == result["text"]
                assert (await client.post(image_url + "/results", json=result)).json() == recorded.json()

                other = await create_dialog(client)
                assert "photo_inspection" not in (await client.get(other)).json()
                other_image = other + "/photos/" + body["data"]["photo_id"]
                assert (await client.get(other_image)).status_code == 404
                assert (await client.post(other_image + "/results", json=result)).status_code == 409

                frame = photo_body(4)
                frame["data"]["inspection_photo_id"] = body["data"]["photo_id"]
                assert (await client.post(other + "/photo-messages", **frame)).status_code == 409
                switched = await client.post("/api/dialogs", json={"vehicle_id": "B418HK98", "session_id": "S-0009"})
                assert switched.status_code == 201
                switched_url = "/api/dialogs/" + switched.json()["dialog_id"]
                assert "photo_inspection" not in switched.json()
                assert (await client.get(switched_url + "/photos/" + body["data"]["photo_id"])).status_code == 404
                assert (await client.post(switched_url + "/photo-messages", **frame)).status_code == 422
                followed = await client.post(url + "/photo-messages", **frame)
                assert followed.status_code == 200
                assert followed.json()["messages"][-1]["photo_stage"] == "followup_photo"
                state = followed.json()["photo_inspection"]
                assert state["latest_photo_id"] == frame["data"]["photo_id"]
                assert state["confirmed_step"]["photo_id"] == body["data"]["photo_id"]
                assert state["confirmed_step"]["pdf_page"] == 162
                assert state["latest_result"]["text"] == result["text"]
                assert state["result_available"]
                assert (await client.get(url)).json() == followed.json()

                next_result = {"version": 5, "result_id": str(uuid4()), "text": "Повторное наблюдение: сухо."}
                assert (await client.post(image_url + "/results", json=next_result)).status_code == 409
                followup_url = url + "/photos/" + frame["data"]["photo_id"]
                after = await client.post(followup_url + "/results", json=next_result)
                assert after.status_code == 200
                assert after.json()["photo_inspection"]["latest_result"]["text"] == next_result["text"]
                assert after.json()["photo_inspection"]["confirmed_step"]["photo_id"] == body["data"]["photo_id"]
    asyncio.run(run())


def test_reference_photo_does_not_replace_the_inspection(pg):
    seed(pg)
    calls = []

    def vision_request(request):
        calls.append(request)
        return visible_pump(request)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(vision_request)) as model:
            app = create_app(Settings(photo_chat_enabled=True), pool=pg, knowledge=Manual(), vision_http=model)
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test",
            ) as client:
                url = await create_dialog(client)
                candidate = photo_body(1)
                first = (await client.post(url + "/photo-messages", **candidate)).json()
                first_id = candidate["data"]["photo_id"]
                reference = photo_body(2)
                reference["data"]["origin"] = "reference"
                reference_id = reference["data"]["photo_id"]
                invalid = reference | {"data": reference["data"] | {"inspection_photo_id": first_id}}
                assert (await client.post(url + "/photo-messages", **invalid)).status_code == 422

                response = await client.post(url + "/photo-messages", **reference)
                assert response.status_code == 200
                state = response.json()
                assert state["messages"][-2]["photo_reference"] is True
                assert state["messages"][-1]["photo_stage"] == "reference_photo"
                assert state["messages"][-1]["evidence"] == []
                assert state["photo_inspection"] == first["photo_inspection"]
                assert (await client.post(url + "/photo-messages", **reference)).json() == state
                changed = reference | {"data": reference["data"] | {"origin": "vehicle"}}
                assert (await client.post(url + "/photo-messages", **changed)).status_code == 409
                ref_url = f"{url}/photos/{reference_id}"
                assert (await client.get(ref_url)).status_code == 200
                decision = {"version": state["version"], "decision": "confirmed"}
                assert (await client.post(ref_url + "/confirmation", json=decision)).status_code == 409

                confirmed = await client.post(f"{url}/photos/{first_id}/confirmation", json=decision)
                assert confirmed.status_code == 200
                state = confirmed.json()
                assert state["photo_inspection"]["latest_photo_id"] == first_id
                result = {"version": state["version"], "result_id": str(uuid4()), "finding": "coolant_from_drain",
                          "text": "ОЖ подтверждена"}
                assert (await client.post(ref_url + "/results", json=result)).status_code == 409
                assert (await client.get(url)).json() == state
                assert len(calls) == 1
    asyncio.run(run())


def test_total_model_deadline_releases_photo_turn(pg, monkeypatch):
    seed(pg)
    monkeypatch.setattr(vision, "DEADLINE_SECONDS", .05)

    class Drip(httpx.AsyncByteStream):
        closed = False

        async def __aiter__(self):
            for _ in range(100):
                await asyncio.sleep(.01)
                yield b" "

        async def aclose(self):
            self.closed = True

    drip = Drip()

    async def run():
        def upstream(request):
            if drip.closed:
                return visible_pump(request)
            return httpx.Response(200, stream=drip)

        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as model:
            app = create_app(Settings(photo_chat_enabled=True), pool=pg, knowledge=Manual(), vision_http=model)
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test",
            ) as client:
                url = await create_dialog(client)
                body = photo_body(1)
                response = await client.post(url + "/photo-messages", **body)
                assert response.status_code == 503
                assert drip.closed
                saved = (await client.get(url)).json()
                assert saved["messages"] == [] and not saved["pending"] and saved["version"] == 1
                response = await client.post(url + "/photo-messages", **body)
                assert response.status_code == 200
    asyncio.run(run())


@pytest.mark.parametrize("worker", ["normalize_photo", "start_photo"])
def test_cancel_during_worker_releases_pending_and_both_slots(pg, monkeypatch, worker):
    from app.api import photos

    seed(pg)
    entered = Event()
    release = Event()
    original = getattr(photos, worker)

    def blocked_worker(*args):
        result = original(*args)
        entered.set()
        assert release.wait(5)
        return result

    monkeypatch.setattr(photos, worker, blocked_worker)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(visible_pump)) as model:
            app = create_app(Settings(photo_chat_enabled=True), pool=pg, knowledge=Manual(), vision_http=model)
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test",
            ) as client:
                url = await create_dialog(client)
                body = photo_body(1)
                call = asyncio.create_task(client.post(url + "/photo-messages", **body))
                try:
                    assert await asyncio.to_thread(entered.wait, 5)
                    call.cancel()
                    await asyncio.sleep(0)
                    call.cancel()
                finally:
                    release.set()
                completed = await asyncio.gather(call, return_exceptions=True)
                assert isinstance(completed[0], asyncio.CancelledError)
                saved = (await client.get(url)).json()
                assert saved["messages"] == [] and not saved["pending"] and saved["version"] == 1
                for _ in range(2):
                    assert app.state.photo_slots.acquire(blocking=False)
                for _ in range(2):
                    app.state.photo_slots.release()
                assert (await client.post(url + "/photo-messages", **body)).status_code == 200
    asyncio.run(run())


def test_photo_confirmation_without_verified_source_cannot_open_inspection_step(pg):
    seed(pg)

    class UnverifiedManual(Manual):
        def search(self, *args, **kwargs):
            return [hit | {"verified": False} for hit in super().search(*args, **kwargs)]

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(visible_pump)) as model:
            app = create_app(Settings(photo_chat_enabled=True), pool=pg, knowledge=UnverifiedManual(), vision_http=model)
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test",
            ) as client:
                url = await create_dialog(client)
                body = photo_body(1)
                assert (await client.post(url + "/photo-messages", **body)).status_code == 200
                image_url = url + "/photos/" + body["data"]["photo_id"]
                reply = await client.post(image_url + "/confirmation", json={"version": 2, "decision": "confirmed"})
                assert reply.status_code == 200
                assert reply.json()["messages"][-1]["evidence"] == []
                assert "не удалось подтвердить страницу" in reply.json()["messages"][-1]["text"]
                assert reply.json()["photo_inspection"]["confirmed_step"] is None
                assert not reply.json()["photo_inspection"]["result_available"]
                result = {"version": 3, "result_id": str(uuid4()), "text": "Две капли за 3 минуты."}
                assert (await client.post(image_url + "/results", json=result)).status_code == 409
    asyncio.run(run())


@pytest.mark.parametrize(("finding", "note", "page", "response_fragment", "frame_fragment", "trace"), [
    ("unclear", "Место течи скрыто.", 162, "крупный кадр", "определить место выхода и тип жидкости", "possible_moisture"),
    ("visible_moisture", "Рядом с корпусом блестит, только не вижу откуда.", 162,
     "появляется ли свежая влага", "определить место выхода и тип жидкости", "possible_moisture"),
    ("dry_trace", "Пятнышко высохло.", 162, "появляются ли свежие капли", "Видели ли вы свежие капли", "possible_moisture"),
    ("coolant_from_drain", "Видел, как ОЖ выходит из нижнего отверстия.", 223,
     "руководство указывает замену", "с вашим результатом проверки для ответственного механика", "unclear"),
    ("coolant_from_drain", "ОЖ выходит из нижнего отверстия.", None,
     "не удалось подтвердить страницу", "с вашим результатом проверки для ответственного механика", "unclear"),
    ("visible_moisture", "Показалось, что рядом влага.", 162, "появляется ли свежая влага",
     "На кадре след различить не удалось", "unclear"),
    ("dry_trace", "Перепроверил, след сухой.", 162, "появляются ли свежие капли",
     "На кадре след различить не удалось", "unclear"),
])
def test_inspection_transitions(pg, tmp_path, finding, note, page, response_fragment, frame_fragment, trace):
    seed(pg)

    class SourceCatalogue(Manual):
        def search(self, fleet, engine, query, **kwargs):
            items = super().search(fleet, engine, query, **kwargs)
            if page is None and query == COOLANT_QUERY:
                return [item | {"source_sha256": "other revision"} for item in items]
            return items

    def observe_pump(_):
        content = json.dumps({"view": "local", "part": "possible_water_pump", "trace": trace})
        return httpx.Response(200, json={"message": {"content": content}})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(observe_pump)) as model:
            app = create_app(Settings(photo_chat_enabled=True), pool=pg, knowledge=SourceCatalogue(), vision_http=model)
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test",
            ) as client:
                url = await create_dialog(client)
                first_frame = photo_body(1)
                first_id = first_frame["data"]["photo_id"]
                assert (await client.post(url + "/photo-messages", **first_frame)).status_code == 200
                photo_url = url + "/photos/" + first_id
                confirmation = await client.post(photo_url + "/confirmation", json={"version": 2, "decision": "confirmed"})
                assert confirmation.status_code == 200
                result_body = {"version": 3, "result_id": str(uuid4()), "text": note, "finding": finding}
                reply = await client.post(photo_url + "/results", json=result_body)
                assert reply.status_code == 200
                state = reply.json()
                assert state["messages"][-2]["text"] == note
                assert state["messages"][-2]["photo_finding"] == finding
                assert [entry["pdf_page"] for entry in state["messages"][-1]["evidence"]] == ([page] if page else [])
                assert response_fragment in state["messages"][-1]["text"]
                assert state["ticket"] is None
                assert state["diagnosis"] is None
                changed_finding = "dry_trace" if finding != "dry_trace" else "unclear"
                replay = await client.post(photo_url + "/results", json=result_body | {"finding": changed_finding})
                assert replay.status_code == 409

                second_frame = photo_body(4)
                second_frame["data"]["inspection_photo_id"] = first_id
                next_read = await client.post(url + "/photo-messages", **second_frame)
                assert next_read.status_code == 200
                reopened = (await client.get(url)).json()
                assert reopened == next_read.json()
                followup = reopened["messages"][-1]
                assert frame_fragment in followup["text"]
                assert followup["evidence"] == []
                if trace == "unclear" and finding != "coolant_from_drain":
                    assert "нижнего дренажного отверстия" in followup["text"]
                    assert "участок сразу под ним" in followup["text"]
                assert reopened["photo_inspection"]["latest_result"]["finding"] == finding
                issued_pages = {entry["pdf_page"] for message in reopened["messages"] for entry in message.get("evidence", [])}
                assert (223 in issued_pages) == (page == 223)
                (tmp_path / "transcript.json").write_text(json.dumps(reopened, ensure_ascii=False, indent=2))
    asyncio.run(run())


def test_result_releases_database_locks_during_manual_lookup_and_can_retry(pg):
    seed(pg)
    entered = Event()
    release = Event()
    lookup_count = 0

    class FlakyManual(Manual):
        def search(self, fleet, engine, query, **kwargs):
            nonlocal lookup_count
            if query == COOLANT_QUERY:
                lookup_count += 1
                if lookup_count == 1:
                    entered.set()
                    if not release.wait(5):
                        raise TimeoutError("Test did not release lookup")
                    raise httpx.ConnectError("Catalogue unavailable")
            return super().search(fleet, engine, query, **kwargs)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(visible_pump)) as model:
            app = create_app(Settings(photo_chat_enabled=True), pool=pg, knowledge=FlakyManual(), vision_http=model)
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test",
            ) as client:
                url = await create_dialog(client)
                body = photo_body(1)
                assert (await client.post(url + "/photo-messages", **body)).status_code == 200
                photo_url = url + "/photos/" + body["data"]["photo_id"]
                confirmation = await client.post(photo_url + "/confirmation", json={"version": 2, "decision": "confirmed"})
                assert confirmation.status_code == 200
                snapshot = confirmation.json()
                result_url = photo_url + "/results"
                result = {
                    "version": snapshot["version"], "result_id": str(uuid4()),
                    "text": "ОЖ выходит из нижнего отверстия.", "finding": "coolant_from_drain",
                }
                call = asyncio.create_task(client.post(result_url, json=result))
                try:
                    assert await asyncio.to_thread(entered.wait, 5)
                    with pg.connection() as conn, conn.transaction():
                        row = conn.execute(
                            "SELECT pending_step FROM dialogs WHERE dialog_id = %s FOR UPDATE NOWAIT",
                            (snapshot["dialog_id"],),
                        ).fetchone()
                        assert row["pending_step"] == "photo"
                        conn.execute(
                            "SELECT vehicle_id FROM vehicles WHERE fleet_id = 'demo' AND vehicle_id = %s FOR UPDATE NOWAIT",
                            (snapshot["vehicle_id"],),
                        )
                    concurrent = await client.post(result_url, json=result)
                    assert concurrent.status_code == 409
                finally:
                    release.set()
                    failed = await call

                assert failed.status_code == 503
                assert (await client.get(url)).json() == snapshot
                retried = await client.post(result_url, json=result)
                assert retried.status_code == 200
                saved = retried.json()
                assert saved["messages"][-1]["evidence"][0]["pdf_page"] == 223
                assert (await client.post(result_url, json=result)).json() == saved
                assert lookup_count == 2
                assert sum(message.get("photo_result_id") == result["result_id"] for message in saved["messages"]) == 1
    asyncio.run(run())


def test_manual_photo_skips_vision_and_keeps_confirmation_and_validation(pg):
    seed(pg)

    def unexpected_vision(_):
        pytest.fail("Manual photo mode called vision")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected_vision)) as vision:
            app = create_app(Settings(photo_chat_enabled=True, photo_chat_manual_only=True),
                             pool=pg, knowledge=Manual(), vision_http=vision)
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test",
            ) as client:
                url = await create_dialog(client)
                body = photo_body(1)
                invalid = body | {"files": {"photo": ("broken.jpg", b"not a JPEG", "image/jpeg")}}
                assert (await client.post(url + "/photo-messages", **invalid)).status_code == 422
                assert (await client.get(url)).json()["version"] == 1

                uploaded = await client.post(url + "/photo-messages", **body)
                assert uploaded.status_code == 200
                state = uploaded.json()
                assert state["messages"][-1]["text"] == (
                    "Фото сохранено. Подтвердите, если на снимке водяной насос выбранной машины."
                )
                assert state["messages"][-1]["evidence"] == []
                assert state["photo_inspection"]["confirmed_step"] is None
                assert (await client.post(url + "/photo-messages", **body)).json() == state

                photo_id = body["data"]["photo_id"]
                with pg.connection() as conn:
                    observation = conn.execute(
                        "SELECT observation FROM dialog_photo_turns WHERE photo_id = %s", (photo_id,),
                    ).fetchone()
                assert observation["observation"] == {}
                photo_url = f"{url}/photos/{photo_id}"
                decision = {"version": state["version"], "decision": "confirmed"}
                foreign = {"X-Demo-Profile": "chief"}
                assert (await client.get(photo_url, headers=foreign)).status_code == 404
                assert (await client.post(photo_url + "/confirmation", json=decision, headers=foreign)).status_code == 404
                confirmed = await client.post(photo_url + "/confirmation", json=decision)
                assert confirmed.status_code == 200
                assert [item["pdf_page"] for item in confirmed.json()["messages"][-1]["evidence"]] == [162]

                next_frame = photo_body(confirmed.json()["version"])
                next_frame["data"]["inspection_photo_id"] = photo_id
                followed = await client.post(url + "/photo-messages", **next_frame)
                assert followed.status_code == 200
                assert followed.json()["messages"][-1]["text"] == "Кадр добавлен к осмотру. Запишите, что удалось увидеть или измерить."
                assert (await client.get(url)).json() == followed.json()
    asyncio.run(run())
