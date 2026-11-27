import asyncio
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg.types.json import Jsonb
from pydantic import Field, StringConstraints, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.agent.photo_inspection import (
    ASSESSMENT_TEXT, ENGINE, MAX_BODY_BYTES, MAX_PHOTO_BYTES, RESHOOT_DRAIN, InspectionFinding, PhotoObservation,
    followup_instruction, inspection_context, inspection_instruction, normalize_photo, result_instruction,
)
from app.api.dependencies import Profile, profile
from app.api.sessions import (
    Version, assistant_message, claim_turn, dialog_response, get_dialog, release_turn, save_turn,
)
from app.integrations.vision import observe_photo

router = APIRouter(prefix="/dialogs")
PRIVATE = {"Cache-Control": "private, no-store"}
RETRY = "Фотоосмотр сейчас недоступен. Повторите попытку."


class PhotoFields(Version):
    photo_id: UUID
    caption: str = Field(max_length=1000)
    inspection_photo_id: UUID | None = None
    origin: Literal["vehicle", "reference"] | None = None


class Confirmation(Version):
    decision: Literal["confirmed", "rejected"]


class InspectionResult(Version):
    result_id: UUID
    finding: InspectionFinding = "unclear"
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


def latest_photo_id(row):
    return next((message["photo_id"] for message in reversed(row["messages"])
                 if message.get("photo_added_at") and not message.get("photo_reference")), None)


def enabled(request):
    if not request.app.state.settings.photo_chat_enabled:
        raise HTTPException(404, "Фотоосмотр выключен.")


def same_engine(row):
    if row["engine"] != ENGINE:
        raise HTTPException(422, "В карточке ТС указан другой двигатель. Фотоосмотр доступен для ЯМЗ-536.")


def require_photo_claim(conn, user, row):
    current = get_dialog(conn, user, row["dialog_id"], locked=True, lock_vehicle=True)
    same_engine(current)
    if current["version"] != row["version"] or current["pending_step"] != "photo":
        raise HTTPException(409, "Диалог обновился. Откройте актуальную версию.")


@router.get("/photo-capability")
def capability(request: Request, response: Response, user: Profile = Depends(profile)):
    response.headers.update(PRIVATE)
    return {"enabled": request.app.state.settings.photo_chat_enabled}


def preflight(pool, user, dialog_id):
    with pool.connection() as conn:
        same_engine(get_dialog(conn, user, dialog_id))


async def read_form(request):
    if request.headers.get("content-type", "").partition(";")[0].lower() != "multipart/form-data":
        raise HTTPException(422, "Выберите снимок JPEG или PNG.")
    length = request.headers.get("content-length")
    if length and length.isdecimal() and int(length) > MAX_BODY_BYTES:
        raise HTTPException(413, "Размер снимка должен быть не больше 5 МиБ.")

    async def bounded_stream():
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_BODY_BYTES:
                raise HTTPException(413, "Размер снимка должен быть не больше 5 МиБ.")
            yield chunk

    try:
        form = await MultiPartParser(request.headers, bounded_stream(), max_files=1, max_fields=5).parse()
        try:
            keys = {"version", "photo_id", "caption", "photo"}
            keys.update({"inspection_photo_id", "origin"}.intersection(form.keys()))
            if (len(form.multi_items()) != len(keys) or set(form.keys()) != keys
                    or not isinstance(form["photo"], UploadFile)
                    or any(not isinstance(form[key], str) for key in keys - {"photo"})):
                raise ValueError("Invalid form fields")
            fields = PhotoFields(
                version=form["version"], photo_id=form["photo_id"], caption=form["caption"].strip(),
                inspection_photo_id=form.get("inspection_photo_id"), origin=form.get("origin"),
            )
            if fields.origin == "reference" and fields.inspection_photo_id:
                raise HTTPException(422, "Справочный кадр нельзя привязать к осмотру машины.")
            file = form["photo"]
            data = await file.read(MAX_PHOTO_BYTES + 1)
            if len(data) > MAX_PHOTO_BYTES:
                raise HTTPException(413, "Размер снимка должен быть не больше 5 МиБ.")
            return fields, data, file.content_type
        finally:
            await form.close()
    except (MultiPartException, ValidationError, ValueError) as exc:
        raise HTTPException(422, "Не удалось прочитать вложение. Выберите один снимок JPEG или PNG.") from exc


def start_photo(pool, user, dialog_id, fields, digest):
    with pool.connection() as conn, conn.transaction():
        row = get_dialog(conn, user, dialog_id, locked=True)
        same_engine(row)
        existing = conn.execute(
            "SELECT input_digest FROM dialog_photo_turns WHERE dialog_id = %s AND photo_id = %s",
            (dialog_id, fields.photo_id),
        ).fetchone()
        if existing:
            if existing["input_digest"] != digest:
                raise HTTPException(409, "Снимок с таким идентификатором уже сохранён.")
            return None, dialog_response(conn, row)
        if fields.inspection_photo_id:
            step = (inspection_context(row["messages"]) or {}).get("confirmed_step")
            if not step or step["photo_id"] != str(fields.inspection_photo_id):
                raise HTTPException(409, "Шаг осмотра изменился. Откройте актуальный диалог.")
        count = conn.execute(
            "SELECT count(*) AS total FROM dialog_photo_turns WHERE dialog_id = %s", (dialog_id,),
        ).fetchone()["total"]
        if count >= 20:
            raise HTTPException(422, "В диалоге уже 20 снимков. Откройте новый чат для следующего осмотра.")
        claim_turn(conn, row, fields.version, step="photo")
        return row, None


def save_photo(pool, user, row, fields, jpeg, observation: PhotoObservation | None, digest, *, vision_failed=False):
    if observation is None:
        assessment = "confirm_candidate"
        text = "Фото сохранено. Подтвердите, если на снимке водяной насос выбранной машины."
        if vision_failed:
            text = "Фото сохранено. Анализ снимка недоступен. Подтвердите насос вручную, если он на выбранной машине."
        structured_observation = {}
    else:
        assessment = observation.assessment()
        text = ASSESSMENT_TEXT[assessment]
        if assessment == "confirm_candidate" and observation.view == "context_missing":
            text = ASSESSMENT_TEXT["context_missing"] + " Можно подтвердить вручную, если вы узнаёте насос выбранной машины."
        structured_observation = observation.model_dump()
    if fields.origin == "reference":
        assessment = "reference_photo"
        text = ASSESSMENT_TEXT[assessment]
    with pool.connection() as conn, conn.transaction():
        require_photo_claim(conn, user, row)
        created = conn.execute(
            """INSERT INTO dialog_photo_turns (dialog_id, photo_id, input_digest, image_jpeg, assessment, observation)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING created_at""",
            (row["dialog_id"], fields.photo_id, digest, jpeg, assessment, Jsonb(structured_observation)),
        ).fetchone()["created_at"]
        photo = {"kind": "photo", "photo_id": str(fields.photo_id)}
        if assessment == "reference_photo":
            photo["photo_reference"] = True
        elif fields.inspection_photo_id:
            photo["inspection_photo_id"] = str(fields.inspection_photo_id)
            if observation is None:
                text = "Кадр добавлен к осмотру. Запишите, что удалось увидеть или измерить."
                if vision_failed:
                    text = ("Кадр сохранён. Анализ недоступен. " + RESHOOT_DRAIN
                            + " Если уже проверили участок очно, запишите результат вручную.")
            else:
                context = inspection_context(row["messages"]) or {}
                text = followup_instruction(observation, context.get("latest_result"))
            assessment = "followup_photo"
        messages = [
            photo | {"role": "user", "text": fields.caption or (
                "Фото для сравнения" if fields.origin == "reference" else "Фото для осмотра"
            ),
                     "photo_added_at": created.isoformat(), "photo_audio_checked_at": row["checked_at"].isoformat()},
            assistant_message(photo | {"text": text, "photo_stage": assessment, "evidence": []}),
        ]
        return dialog_response(conn, row | save_turn(conn, row, messages, row["diagnosis"]))


@router.post("/{dialog_id}/photo-messages")
async def upload_photo(dialog_id: UUID, request: Request, user: Profile = Depends(profile)):
    enabled(request)
    state = request.app.state
    await run_in_threadpool(preflight, state.pool, user, dialog_id)
    fields, data, media_type = await read_form(request)
    caption = fields.caption.encode("utf-8")
    digest = sha256()
    if fields.origin == "reference":
        digest.update(b"\xff\xff\xff\xfe")
    if fields.inspection_photo_id:
        # Reserve a prefix larger than any allowed caption length.
        digest.update(b"\xff\xff\xff\xff" + fields.inspection_photo_id.bytes)
    digest.update(len(caption).to_bytes(4, "big") + caption + data)
    digest = digest.hexdigest()
    if not state.photo_slots.acquire(blocking=False):
        raise HTTPException(503, RETRY)
    cancelled = False
    network = None

    async def process():
        nonlocal network
        row = None
        saved = False
        try:
            try:
                jpeg = await run_in_threadpool(normalize_photo, data, media_type)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            if len(jpeg) > 1024**2:
                raise HTTPException(413, "Снимок слишком большой после сжатия. Выберите другой.")
            if cancelled:
                return
            row, replay = await run_in_threadpool(start_photo, state.pool, user, dialog_id, fields, digest)
            if replay is not None or cancelled:
                return replay
            observation = None
            vision_failed = False
            if not state.settings.photo_chat_manual_only and fields.origin != "reference" and not cancelled:
                network = asyncio.create_task(observe_photo(state.vision_http, state.settings, jpeg))
                try:
                    observation = await network
                except (TimeoutError, httpx.HTTPError, TypeError, ValueError, KeyError, IndexError) as exc:
                    if not state.settings.photo_guidance_v2:
                        raise HTTPException(503, RETRY) from exc
                    vision_failed = True
            if cancelled:
                return
            result = await run_in_threadpool(
                save_photo, state.pool, user, row, fields, jpeg, observation, digest, vision_failed=vision_failed,
            )
            saved = True
            return result
        finally:
            try:
                if row is not None and not saved:
                    await run_in_threadpool(release_turn, state.pool, row)
            finally:
                state.photo_slots.release()

    owner = asyncio.create_task(process())
    try:
        return await asyncio.shield(owner)
    except asyncio.CancelledError:
        cancelled = True
        if network is not None:
            network.cancel()
        while not owner.done():
            try:
                await asyncio.shield(owner)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not owner.cancelled():
            owner.exception()
        raise


@router.get("/{dialog_id}/photos/{photo_id}")
def read_photo(dialog_id: UUID, photo_id: UUID, request: Request, user: Profile = Depends(profile)):
    enabled(request)
    with request.app.state.pool.connection() as conn:
        get_dialog(conn, user, dialog_id)
        photo = conn.execute(
            "SELECT image_jpeg FROM dialog_photo_turns WHERE dialog_id = %s AND photo_id = %s",
            (dialog_id, photo_id),
        ).fetchone()
    if photo is None:
        raise HTTPException(404, "Снимок недоступен.")
    return Response(photo["image_jpeg"], media_type="image/jpeg",
                    headers=PRIVATE | {"X-Content-Type-Options": "nosniff"})


@router.post("/{dialog_id}/photos/{photo_id}/confirmation")
def confirm_photo(dialog_id: UUID, photo_id: UUID, body: Confirmation, request: Request,
                  user: Profile = Depends(profile)):
    enabled(request)
    state = request.app.state
    with state.pool.connection() as conn, conn.transaction():
        row = get_dialog(conn, user, dialog_id, locked=True)
        same_engine(row)
        photo = conn.execute(
            "SELECT assessment, confirmation FROM dialog_photo_turns WHERE dialog_id = %s AND photo_id = %s",
            (dialog_id, photo_id),
        ).fetchone()
        if photo is None:
            raise HTTPException(404, "Снимок недоступен.")
        if photo["confirmation"] == body.decision:
            return dialog_response(conn, row)
        if photo["confirmation"] or photo["assessment"] != "confirm_candidate" or latest_photo_id(row) != str(photo_id):
            raise HTTPException(409, "Подтверждение для этого снимка недоступно. Откройте актуальный диалог.")
        claim_turn(conn, row, body.version, step="photo")
    saved = False
    try:
        if body.decision == "confirmed":
            label = "Подтвердить насос"
            try:
                text, evidence = inspection_instruction(state.knowledge, row["fleet_id"], row["engine"])
            except Exception as exc:
                raise HTTPException(503, "Руководство временно недоступно. Повторите подтверждение.") from exc
        else:
            label = "Другой узел"
            text, evidence = "Сфотографируйте водяной насос и участок под ним.", []
        common = {"kind": "photo", "photo_id": str(photo_id)}
        messages = [
            common | {"role": "user", "text": label},
            assistant_message(common | {"text": text, "photo_stage": body.decision, "evidence": evidence}),
        ]
        with state.pool.connection() as conn, conn.transaction():
            require_photo_claim(conn, user, row)
            conn.execute(
                "UPDATE dialog_photo_turns SET confirmation = %s WHERE dialog_id = %s AND photo_id = %s",
                (body.decision, dialog_id, photo_id),
            )
            response = dialog_response(conn, row | save_turn(conn, row, messages, row["diagnosis"]))
        saved = True
        return response
    finally:
        if not saved:
            release_turn(state.pool, row)


@router.post("/{dialog_id}/photos/{photo_id}/results")
def record_result(dialog_id: UUID, photo_id: UUID, body: InspectionResult, request: Request,
                  user: Profile = Depends(profile)):
    enabled(request)
    state = request.app.state
    result_id = str(body.result_id)
    photo_id_text = str(photo_id)
    with state.pool.connection() as conn, conn.transaction():
        row = get_dialog(conn, user, dialog_id, locked=True)
        same_engine(row)
        for message in reversed(row["messages"]):
            if message.get("photo_result_id") == result_id:
                if (message.get("photo_id") != photo_id_text or message["text"] != body.text
                        or message.get("photo_finding", "unclear") != body.finding):
                    raise HTTPException(409, "Результат с таким идентификатором уже сохранён.")
                return dialog_response(conn, row)

        context = inspection_context(row["messages"]) or {}
        confirmed_step = context.get("confirmed_step")
        if context.get("latest_photo_id") != photo_id_text or not context.get("result_available") or not confirmed_step:
            raise HTTPException(409, "Сначала подтвердите узел и откройте шаг осмотра.")
        claim_turn(conn, row, body.version, step="photo")

    saved = False
    try:
        try:
            text, evidence = result_instruction(state.knowledge, row["fleet_id"], row["engine"], body.finding)
        except Exception as exc:
            raise HTTPException(503, "Руководство временно недоступно. Повторите сохранение результата.") from exc
        common = {"kind": "photo", "photo_id": photo_id_text, "inspection_photo_id": confirmed_step["photo_id"]}
        messages = [
            common | {"role": "user", "text": body.text, "photo_result_id": result_id, "photo_finding": body.finding},
            assistant_message(common | {"text": text, "photo_stage": "result_recorded", "evidence": evidence}),
        ]
        with state.pool.connection() as conn, conn.transaction():
            require_photo_claim(conn, user, row)
            response = dialog_response(conn, row | save_turn(conn, row, messages, row["diagnosis"]))
        saved = True
        return response
    finally:
        if not saved:
            release_turn(state.pool, row)
