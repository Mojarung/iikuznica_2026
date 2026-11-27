import json

import httpx

from eval.photo.caption_provenance import CASES, CaptionDecision, evaluate, grade, read_cases


def test_caption_provenance_requires_support_from_current_assertion():
    cases = {case["id"]: case for case in read_cases(CASES)}
    assert len(cases) == 19
    corrected = cases["correction-to-other"]
    yes = CaptionDecision(decision="explicit_other", quote="загрузил фото снятой помпы с другой машины")
    assert grade(corrected, yes)["exact"]
    stale = yes.model_copy(update={"quote": "это наш насос"})
    assert grade(corrected, stale)["literal_contract"]
    assert not grade(corrected, stale)["exact"]
    paraphrase = yes.model_copy(update={"quote": "Фото сделано на другой машине"})
    assert not grade(corrected, paraphrase)["literal_contract"]

    question = cases["other-vehicle-question"]
    mistaken = CaptionDecision(decision="explicit_other", quote="не насос другой машины?")
    assert grade(question, mistaken)["false_block"]
    correct = CaptionDecision(decision="not_established", quote=None)
    assert grade(question, correct)["exact"]
    assert not grade(question, correct.model_copy(update={"quote": "другой машины"}))["literal_contract"]


def test_caption_request_excludes_reference_labels_and_rejects_extra_fields():
    case = read_cases(CASES)[0]

    def respond(request):
        body = json.loads(request.content)
        assert json.loads(body["messages"][-1]["content"]) == {"caption": case["caption"]}
        assert body["format"]["additionalProperties"] is False
        response = {"decision": "explicit_other", "quote": case["support"][0], "leak": True}
        return httpx.Response(200, json={"message": {"content": json.dumps(response)}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        row = evaluate(client, "http://fixture.invalid", "fixture", case)
    assert row["error"] == "ValidationError"
    assert not row["exact"] and not row["literal_contract"] and not row["false_block"]
