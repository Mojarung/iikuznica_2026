import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import time
from uuid import UUID

import httpx
import pytest
from pydantic import BaseModel

from app.agent.chat_completion import COMPLETIONS, OAUTH, GigaChat, request_structured


class Decision(BaseModel):
    supported: bool


def test_gigachat_refreshes_an_expired_token_and_reuses_the_new_token():
    requests = []

    def respond(request):
        requests.append(request)
        if str(request.url) == OAUTH:
            assert request.headers["Authorization"] == "Basic fixture"
            assert UUID(request.headers["RqUID"]).version == 4
            assert request.content == b"scope=GIGACHAT_API_PERS"
            token = "old" if len(requests) == 1 else "new"
            return httpx.Response(200, json={"access_token": token, "expires_at": (time() + 900) * 1000})
        assert str(request.url) == COMPLETIONS
        auth = request.headers["Authorization"]
        if auth == "Bearer old":
            return httpx.Response(401)
        assert auth == "Bearer new"
        data = json.loads(request.content)
        assert data["response_format"]["schema"]["required"] == ["supported"]
        assert data["messages"][-1]["content"] == "Проверь фрагмент"
        assert data["max_tokens"] == 32
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"supported":true}'}}],
                                         "usage": {"prompt_tokens": 50, "completion_tokens": 8, "total_tokens": 58}})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        reader = GigaChat("fixture", "GIGACHAT_API_PERS", http=http)
        for _ in range(2):
            result, prompt_tokens = request_structured(
                reader, "http://unused", "GigaChat-3-Ultra", Decision, "Инструкция", "Проверь фрагмент",
                num_predict=32, timeout=1,
            )
            assert result.supported and prompt_tokens == 50

    assert [str(request.url) for request in requests] == [OAUTH, COMPLETIONS, OAUTH, COMPLETIONS, COMPLETIONS]


def test_gigachat_personal_serializes_calls_within_the_same_deadline():
    started, release = Event(), Event()
    completions = []

    def respond(request):
        if str(request.url) == OAUTH:
            return httpx.Response(200, json={"access_token": "fixture", "expires_at": (time() + 900) * 1000})
        completions.append(str(request.url))
        started.set()
        assert release.wait(5)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"supported":true}'}}]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http, ThreadPoolExecutor(max_workers=1) as pool:
        reader = GigaChat("fixture", "GIGACHAT_API_PERS", http=http)

        def complete(timeout):
            return reader.complete("GigaChat-3-Ultra", Decision, [], num_predict=32, timeout=timeout)

        active = pool.submit(complete, 5)
        try:
            assert started.wait(5)
            with pytest.raises(httpx.ReadTimeout, match="generation slot deadline exhausted"):
                complete(0.05)
            assert completions == [COMPLETIONS]
        finally:
            release.set()
        assert active.result(timeout=5)[0].supported
        assert complete(1)[0].supported
