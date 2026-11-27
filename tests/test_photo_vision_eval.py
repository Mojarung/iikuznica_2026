import json

import httpx

from eval.photo.vision_eval import evaluate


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
