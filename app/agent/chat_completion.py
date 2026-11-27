import logging
import ssl
from threading import Lock
from time import monotonic, time
from uuid import uuid4

import httpx


OAUTH = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
COMPLETIONS = "https://api.giga.chat/v1/chat/completions"
log = logging.getLogger("uvicorn.error").getChild("text_completion")


class BlockedCompletion(ValueError):
    pass


class GigaChat:
    def __init__(self, credentials: str, scope: str, ca_pem: str | None = None, *, http=None):
        if not credentials:
            raise ValueError("GIGACHAT_CREDENTIALS is required for the GigaChat provider")
        self.credentials = credentials
        self.scope = scope
        if http is None:
            context = ssl.create_default_context()
            if ca_pem:
                context.load_verify_locations(cadata=ca_pem)
            http = httpx.Client(verify=context, trust_env=False)
        self.http = http
        self.lock = Lock()
        self.generation_slot = Lock() if scope == "GIGACHAT_API_PERS" else None
        self.token = ""
        self.expires_at = 0.0

    def close(self):
        self.http.close()

    def authorization(self, deadline: float, previous: str = "") -> str:
        if not self.lock.acquire(timeout=remaining(deadline)):
            raise httpx.ReadTimeout("GigaChat authorization deadline exhausted")
        try:
            if not self.token or self.token == previous or time() + 30 >= self.expires_at:
                response = self.http.post(OAUTH, timeout=remaining(deadline), data={"scope": self.scope},
                                          headers={"Authorization": "Basic " + self.credentials, "RqUID": str(uuid4())})
                response.raise_for_status()
                data = response.json()
                token, expires = data["access_token"], data["expires_at"]
                if not isinstance(token, str) or not token or not isinstance(expires, (int, float)):
                    raise ValueError("Invalid GigaChat authorization response")
                self.token, self.expires_at = token, expires / 1000
            return self.token
        finally:
            self.lock.release()

    def complete(self, model, schema, messages, *, num_predict, timeout):
        deadline = monotonic() + timeout
        slot = self.generation_slot
        if slot is not None and not slot.acquire(timeout=remaining(deadline)):
            raise httpx.ReadTimeout("GigaChat generation slot deadline exhausted")
        try:
            return self._complete(model, schema, messages, num_predict=num_predict, deadline=deadline)
        finally:
            if slot is not None:
                slot.release()

    def _complete(self, model, schema, messages, *, num_predict, deadline):
        token = self.authorization(deadline)
        payload = {
            "model": model, "messages": messages, "stream": False, "temperature": 0.01, "max_tokens": num_predict,
            "response_format": {"type": "json_schema", "schema": schema.model_json_schema(), "strict": True},
        }
        response = self.http.post(COMPLETIONS, timeout=remaining(deadline), json=payload,
                                  headers={"Authorization": "Bearer " + token})
        if response.status_code == 401:
            token = self.authorization(deadline, previous=token)
            response = self.http.post(COMPLETIONS, timeout=remaining(deadline), json=payload,
                                      headers={"Authorization": "Bearer " + token})
        return decode_completion(response, model, schema)


def decode_completion(response, model, schema):
    response.raise_for_status()
    body = response.json()
    usage = body.get("usage") or {}
    choices = body.get("choices") or []
    choice = choices[0] if choices else {}
    log.info("usage model=%s prompt=%s completion=%s total=%s schema=%s finish=%s", model,
             usage.get("prompt_tokens"), usage.get("completion_tokens"), usage.get("total_tokens"),
             schema.__name__, choice.get("finish_reason"))
    if choice.get("finish_reason") == "blacklist":
        raise BlockedCompletion("GigaChat blocked the completion")
    content = (choice.get("message") or {}).get("content")
    if not isinstance(content, str):
        raise ValueError("Completion response has no structured text")
    return schema.model_validate_json(content), usage.get("prompt_tokens") or 0


def remaining(deadline: float) -> float:
    delay = deadline - monotonic()
    if delay <= 0:
        raise httpx.ReadTimeout("GigaChat deadline exhausted")
    return delay


def request_structured(http, base_url, model, schema, prompt, data, *, num_predict, timeout):
    messages = [{"role": "system", "content": prompt}, {"role": "user", "content": data}]
    if isinstance(http, GigaChat):
        return http.complete(model, schema, messages, num_predict=num_predict, timeout=timeout)
    response = http.post(f"{base_url.rstrip('/')}/api/chat", timeout=timeout, json={
        "model": model, "stream": False, "think": False, "format": schema.model_json_schema(),
        "options": {"temperature": 0, "num_ctx": 8192, "num_predict": num_predict},
        "messages": messages,
    })
    response.raise_for_status()
    body = response.json()
    return schema.model_validate_json(body["message"]["content"]), body.get("prompt_eval_count") or 0
