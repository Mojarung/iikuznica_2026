from base64 import b64decode
import asyncio
from contextlib import closing
from hashlib import sha256
from io import BytesIO
import json

import httpx
from PIL import Image
import pypdfium2 as pdfium
import pytest

from app.agent.photo_inspection import GuidedPhotoObservation, followup_instruction
from eval.photo import vision_eval
from app.config import A6_VISION_MODEL, A6_VISION_URL, Settings
from app.integrations.vision import observe_photo
from eval.photo.vision_eval import BASELINE, PhotoObservation, a6_endpoint, evaluate, prepare_images


@pytest.mark.parametrize(("part", "expected"), [
    ("other", "на фото другой узел"),
    ("unknown", "Добавьте общий план насоса"),
    ("possible_water_pump", "По этому ракурсу дренаж не различим"),
])
def test_followup_checks_the_part_before_recommending_a_drain_closeup(part, expected):
    observation = GuidedPhotoObservation(view="local", part=part, trace="none", drain_visibility="unclear")
    assert expected in followup_instruction(observation, None)


@pytest.mark.parametrize(("observation", "vision_failed", "detail"), [
    (None, False, ""),
    (None, True, "Анализ нового снимка недоступен"),
    (GuidedPhotoObservation(view="local", part="other", trace="none", drain_visibility="unclear"),
     False, "возможно, другой узел"),
    (GuidedPhotoObservation(view="too_wide", part="unknown", trace="unclear", drain_visibility="unclear"),
     False, ""),
])
def test_attachment_preserves_the_mechanics_confirmed_result(observation, vision_failed, detail):
    answer = followup_instruction(observation, {"finding": "coolant_from_drain"}, vision_failed=vision_failed)
    assert "с вашим результатом проверки для ответственного механика" in answer
    if detail:
        assert detail in answer
    assert "снимите" not in answer.casefold() and "запишите" not in answer.casefold()


def test_visual_cue_fixture_limits_output_to_visible_labels():
    def invoke(answer):
        def respond(request):
            body = json.loads(request.content)
            assert set(body["format"]["required"]) == {"view", "mark"}
            assert body["format"]["additionalProperties"] is False
            return httpx.Response(200, json={"message": {"content": json.dumps(answer)}})

        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            return evaluate(client, "http://fixture.invalid", "fixture", "cues", b"fixture")

    accepted = {"view": "detail_visible", "mark": "droplet_shape"}
    assert invoke(accepted)["observation"] == accepted
    assert invoke(accepted | {"cue": "Виден зубчатый вал"})["error"] == "ValidationError"
    assert invoke({"view": "detail_visible", "mark": "confirmed_coolant_leak"})["error"] == "ValidationError"


def test_frame_only_fixture_cannot_return_a_visual_finding():
    def fixture(request):
        body = json.loads(request.content)
        fields = set(body["format"]["required"])
        payload = {"frame": "need_closeup"}
        if fields == {"frame", "mark"}:
            payload["mark"] = "not_distinguishable"
        elif fields != {"frame"}:
            raise AssertionError(fields)
        return httpx.Response(200, json={"message": {"content": json.dumps(payload)}})

    with httpx.Client(transport=httpx.MockTransport(fixture)) as client:
        isolated = evaluate(client, "http://fixture.invalid", "fixture", "suitability", b"fixture")
        joint = evaluate(client, "http://fixture.invalid", "fixture", "suitability_joint", b"fixture")
    assert isolated["observation"] == {"frame": "need_closeup"}
    assert joint["observation"] == {"frame": "need_closeup", "mark": "not_distinguishable"}


def test_a6api_cli_uses_flash_lite_by_default(monkeypatch, tmp_path):
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}")
    report = tmp_path / "report.jsonl"
    monkeypatch.setenv("A6API_API_KEY", "fixture-token")
    monkeypatch.setenv("A6API_BASE_URL", "https://api.a6api.vip/v1")
    monkeypatch.setattr("sys.argv", [
        "vision_eval", "--backend", "a6api", "--manifest", str(manifest),
        "--pdf-dir", str(tmp_path), "--output", str(report), "--variants", "baseline",
    ])
    monkeypatch.setattr(vision_eval, "prepare_images", lambda *_: [({"id": "fixture"}, "source", b"jpeg")])

    def evaluate_fixture(client, base_url, model, variant, jpeg, *, a6_api_key):
        assert (model, variant, jpeg) == ("gemini-3.5-flash-lite", "baseline", b"jpeg")
        assert a6_api_key == "fixture-token"
        return {"observation": {"view": "local", "part": "unknown", "trace": "unclear"}}

    monkeypatch.setattr(vision_eval, "evaluate", evaluate_fixture)
    vision_eval.main()
    assert json.loads(report.read_text())["model"] == "gemini-3.5-flash-lite"


def test_application_sends_photos_to_a6api_only_at_the_configured_gateway(monkeypatch):
    monkeypatch.setenv("PHOTO_VISION_PROVIDER", "a6api")
    monkeypatch.setenv("PHOTO_VISION_API_KEY", "fixture-token")
    monkeypatch.delenv("PHOTO_VISION_MODEL", raising=False)
    monkeypatch.delenv("PHOTO_VISION_BASE_URL", raising=False)
    settings = Settings(photo_guidance_v2=True)
    observation = {"view": "local", "part": "possible_water_pump", "trace": "none", "drain_visibility": "unclear"}

    def respond(request):
        assert request.url == a6_endpoint(A6_VISION_URL)
        assert request.headers["Authorization"] == "Bearer fixture-token"
        body = json.loads(request.content)
        assert body["model"] == A6_VISION_MODEL
        assert body["messages"][0]["content"][1]["image_url"]["url"] == "data:image/jpeg;base64,anBlZw=="
        envelope = {"choices": [{"finish_reason": "stop", "message": {
            "content": "```json\n" + json.dumps(observation) + "\n```",
        }}]}
        return httpx.Response(200, json=envelope)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            result = await observe_photo(client, settings, b"jpeg")
            assert result.model_dump() == observation
            unsafe = Settings(photo_vision_base_url="https://example.invalid/v1")
            with pytest.raises(ValueError, match="issuing A6API gateway"):
                await observe_photo(client, unsafe, b"jpeg")

    asyncio.run(run())



def test_prepare_can_crop_a_selected_embedded_photo(tmp_path):
    path = tmp_path / "fixture.pdf"
    with pdfium.PdfDocument.new() as document:
        with closing(document.new_page(90, 60)) as page:
            for offset, color in [(0, (240, 20, 30)), (45, (15, 90, 200))]:
                data = BytesIO()
                Image.new("RGB", (40, 30), color).save(data, "JPEG")
                data.seek(0)
                image = pdfium.PdfImage.new(document)
                image.load_jpeg(data)
                image.set_matrix(pdfium.PdfMatrix().scale(40, 30).translate(offset, 0))
                page.insert_obj(image)
            page.gen_content()
            document.save(path)

    entry = {
        "url": "https://fixture.invalid/photo#page=1", "page": 1, "embedded_image": 1,
        "sha256": sha256(path.read_bytes()).hexdigest(),
        "cases": [{"id": "crop", "crop": [5, 5, 25, 15], "jpeg_size": [20, 10]}],
    }
    [(_, source, encoded)] = prepare_images({"fixture": entry}, tmp_path)
    assert source == entry["url"]
    with Image.open(BytesIO(encoded)) as crop:
        red, _, blue = crop.getpixel((0, 0))
        assert blue > 180 and red < 30
    with pytest.raises(ValueError, match="Invalid embedded image index"):
        list(prepare_images({"fixture": entry | {"embedded_image": 2}}, tmp_path))


def test_a6api_vision_preserves_jpeg_schema_usage_and_provider_errors(jpeg=None):
    if jpeg is None:
        data = BytesIO()
        Image.new("RGB", (16, 16), "white").save(data, "JPEG")
        jpeg = data.getvalue()

    endpoint = a6_endpoint("https://api.a6api.vip/v1")
    expected = {"view": "local", "part": "possible_water_pump", "trace": "possible_moisture"}
    usage = {"prompt_tokens": 310, "completion_tokens": 25, "total_tokens": 335}

    def envelope(content, finish="stop"):
        return {"id": "fixture-completion", "model": "returned-model", "usage": usage,
                "choices": [{"message": {"content": content}, "finish_reason": finish}]}

    responses = iter([
        httpx.Response(200, json=envelope(json.dumps(expected)), headers={"x-request-id": "fixture-request"}),
        httpx.Response(200, json=envelope("```json\n" + json.dumps(expected) + "\n```")),
        httpx.Response(200, json=envelope(json.dumps(expected | {"extra": "unsupported"}))),
        httpx.Response(200, json=envelope("```json\n{}\n```")),
        httpx.Response(200, json=envelope(json.dumps(expected), finish="length")),
        httpx.Response(400, json={"error": {"code": "unsupported_image", "message": "Unsupported attachment"}}),
    ])

    def respond(request):
        assert request.method == "POST"
        assert request.url == endpoint
        assert request.headers["Authorization"] == "Bearer fixture-token"
        body = json.loads(request.content)
        assert body["model"] == "gemini-3.5-flash-lite"
        assert body["temperature"] == 0 and body["max_tokens"] == 128 and body["stream"] is False
        assert body["response_format"] == {"type": "json_object"}
        [user] = body["messages"]
        assert user["role"] == "user"
        prompt, attachment = user["content"]
        assert prompt == {"type": "text", "text": BASELINE + "\n" +
                          json.dumps(PhotoObservation.model_json_schema(), ensure_ascii=False)}
        assert attachment["type"] == "image_url"
        prefix, payload = attachment["image_url"]["url"].split(",", 1)
        assert prefix == "data:image/jpeg;base64" and b64decode(payload, validate=True) == jpeg
        return next(responses)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        records = [evaluate(client, endpoint, "gemini-3.5-flash-lite", "baseline", jpeg, a6_api_key="fixture-token")
                   for _ in range(6)]
    valid, valid_fenced, extra_field, fenced, truncated, unsupported = records
    assert valid["observation"] == expected
    assert valid_fenced["observation"] == expected
    assert valid_fenced["json_fenced"] is True
    assert valid_fenced["response"].startswith("```json\n")
    assert valid["upstream_model"] == "returned-model"
    assert valid["usage"] == usage
    assert valid["request_id"] == "fixture-request"
    assert extra_field["request_id"] == "fixture-completion"
    assert extra_field["error"] == fenced["error"] == "ValidationError"
    assert truncated["error"] == "ValueError"
    assert all("observation" not in record for record in records[2:])
    assert unsupported["http_status"] == 400 and unsupported["error"] == "HTTPStatusError"
    assert unsupported["request_id"] is None
    assert "provider_error" not in unsupported
