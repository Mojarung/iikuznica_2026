from io import BytesIO
from typing import Literal

from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict

ENGINE = "ЯМЗ-536"
MAX_PHOTO_BYTES = 5 * 1024**2
MAX_BODY_BYTES = 6 * 1024**2
CANONICAL_QUERY = (
    "Проверка водяного насоса: как проверить отсутствие течи через дренажное отверстие "
    "и отличить кратковременный конденсат на непрогретом двигателе?"
)
MANUAL_DIGEST = "402bc070b9f63d9aab3058e44e8418fcfaf5b9198f7a22a4cc93d9bbef94a7c3"
NO_SOURCE = (
    "Для этой проверки не удалось подтвердить страницу руководства. "
    "Передайте снимок ответственному механику."
)

ASSESSMENT_TEXT = {
    "confirm_candidate": "На фото может быть водяной насос. Подтвердите узел, если узнаёте его на выбранной машине.",
    "dark_or_blurry": "Снимок тёмный или смазанный. Переснимите при хорошем освещении.",
    "too_wide": "Снимите ближе, чтобы были видны насос и участок под ним.",
    "context_missing": "Добавьте общий план, чтобы был виден узел и участок вокруг него.",
    "other": "Похоже, на фото другой узел. Сфотографируйте водяной насос и участок под ним.",
    "no_visible_trace": "По этому кадру влажный след не различим. Снимите место, где вы его заметили.",
}


class PhotoObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    view: Literal["local", "too_wide", "context_missing", "dark_or_blurry"]
    part: Literal["possible_water_pump", "other", "unknown"]
    trace: Literal["possible_moisture", "none", "unclear"]

    def assessment(self):
        if self.view != "local":
            return self.view
        if self.part == "other":
            return "other"
        if self.part == "unknown":
            return "context_missing"
        return "confirm_candidate"


def normalize_photo(data: bytes, content_type: str | None) -> bytes:
    formats = {"image/jpeg": "JPEG", "image/png": "PNG"}
    if content_type not in formats:
        raise ValueError("Выберите JPEG или PNG.")
    try:
        with Image.open(BytesIO(data), formats=list(formats.values())) as source:
            if source.format != formats[content_type] or source.width * source.height > 24_000_000:
                raise ValueError("Формат или размеры снимка не поддерживаются.")
            if getattr(source, "n_frames", 1) != 1:
                raise ValueError("Выберите неподвижный снимок.")
            image = ImageOps.exif_transpose(source).convert("RGBA")
            image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            background = Image.new("RGB", image.size, "white")
            background.paste(image, mask=image.getchannel("A"))
            output = BytesIO()
            background.save(output, "JPEG", quality=82)
            return output.getvalue()
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Не удалось открыть снимок. Выберите JPEG или PNG.") from exc


def inspection_instruction(knowledge, fleet_id, engine):
    for hit in knowledge.search(fleet_id, engine, CANONICAL_QUERY, mode="lexical", limit=10):
        normalized = " ".join(hit.get("text", "").casefold().split())
        if (hit.get("verified") is True and hit.get("manual_id") == "yamz-536-re"
                and hit.get("pdf_page") == 162 and hit.get("source_sha256") == MANUAL_DIGEST
                and engine in hit.get("engine_scope", [])
                and "проверить отсутствие течи из дренажного отверстия" in normalized
                and "конденсат" in normalized
                and knowledge.original(fleet_id, engine, hit["source_id"]) is not None):
            return (
                "При очном осмотре проверьте, есть ли течь из нижнего дренажного отверстия насоса. "
                "На непрогретом двигателе кратковременные капли могут быть конденсатом.",
                [hit | {"quote": hit["text"]}],
            )
    return NO_SOURCE, []


def inspection_context(messages):
    latest_photo = None
    inspection_photo_id = None
    confirmed = None
    results = {}
    for message in reversed(messages):
        if message.get("kind") != "photo":
            continue
        photo_id = message.get("photo_id")
        if latest_photo is None and message.get("photo_added_at"):
            latest_photo = photo_id
            inspection_photo_id = message.get("inspection_photo_id") or photo_id
        if message.get("photo_result_id"):
            result_inspection_id = message.get("inspection_photo_id") or photo_id
            results.setdefault(result_inspection_id, {"photo_id": photo_id, "text": message["text"]})
        if confirmed is None and message.get("photo_stage") == "confirmed" and message.get("evidence"):
            source = message["evidence"][0]
            confirmed = {
                "photo_id": photo_id, "part": "water_pump", "step": message["text"],
                "source_id": source["source_id"], "pdf_page": source["pdf_page"],
            }
        if latest_photo and confirmed and confirmed["photo_id"] in results:
            break
    if latest_photo:
        return {
            "latest_photo_id": latest_photo,
            "confirmed_step": confirmed,
            "latest_result": results.get(confirmed["photo_id"]) if confirmed else None,
            "result_available": bool(confirmed and confirmed["photo_id"] == inspection_photo_id),
        }
    return None
