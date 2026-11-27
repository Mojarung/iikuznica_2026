import asyncio
from io import BytesIO
from pathlib import Path
from threading import Event
from uuid import uuid4

import httpx
from PIL import Image
import pytest

from app.agent.photo_inspection import MANUAL_DIGEST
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
    def search(self, fleet, engine, *_args, **_kwargs):
        assert (fleet, engine) == ("demo", "ЯМЗ-536")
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
                assert photo.json()["messages"][-1]["photo_stage"] == "confirm_candidate"
                assert photo.json()["messages"][-1]["evidence"] == []
                assert photo.json()["diagnosis"] is None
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
