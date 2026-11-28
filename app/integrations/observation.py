"""Published observations from the reviewed Mock ML demonstration data."""

import json
from functools import lru_cache
from pathlib import Path


UNKNOWN_DESCRIPTION = "Подробности признака по этой записи не подтверждены."
SELECTED_RECORD_DESCRIPTION_PREFIX = "По выбранной записи: "


@lru_cache(maxsize=1)
def reviewed_descriptions():
    path = Path("vendor/neurodvs/data/reviewed_descriptions.json")
    try:
        data = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return frozenset()
    return frozenset(tuple(entry) for entry in json.loads(data))


@lru_cache(maxsize=1)
def fault_titles():
    data = Path("vendor/neurodvs/data/fault_types.json").read_text(encoding="utf-8")
    return {entry["code"]: entry["title"] for entry in json.loads(data)}


def public_observation(result):
    if result is None:
        return None
    code = result.get("anomaly_type")
    status = result.get("status")
    description = result.get("description")
    accepted = (
        result.get("model_version") == "mock-v1"
        and isinstance(description, str)
        and (status, code or "", description) in reviewed_descriptions()
    )
    title = fault_titles().get(code) if status == "anomaly" else None
    return result | {"description": description if accepted else UNKNOWN_DESCRIPTION,
                     "anomaly_title": title}


def public_history(messages, *observations):
    """Suppress verbatim unreviewed diagnosis details in saved assistant messages."""
    replacements = {}
    for raw in observations:
        if not raw:
            continue
        clean = public_observation(raw)
        description = raw.get("description")
        if description and description != clean["description"]:
            for prefix in ("Наблюдение модели. ", "Норма. ", SELECTED_RECORD_DESCRIPTION_PREFIX,
                           f"По записи {raw.get('session_id')}: "):
                replacements[prefix + description.rstrip(".")] = prefix + clean["description"].rstrip(".")
        title = raw.get("anomaly_title")
        if title and title != clean["anomaly_title"]:
            for prefix in ("Рабочая гипотеза — ", "Инженерная гипотеза — "):
                replacements[prefix + title] = prefix + (clean["anomaly_title"] or "узел не определён")
    if not replacements:
        return messages
    result = []
    for message in messages:
        if message.get("role") == "assistant" and isinstance(message.get("text"), str):
            text = message["text"]
            for old, new in replacements.items():
                text = text.replace(old, new)
            message = message | {"text": text}
        result.append(message)
    return result
