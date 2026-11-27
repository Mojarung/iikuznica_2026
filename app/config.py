import os
from dataclasses import dataclass, field
from pathlib import Path


def text_model(ollama_variable: str) -> str | None:
    if os.getenv("READER_PROVIDER") == "gigachat":
        return os.getenv("GIGACHAT_MODEL") or "GigaChat-3-Ultra"
    return os.getenv(ollama_variable) or None


@dataclass(frozen=True)
class Settings:
    ml_url: str = field(default_factory=lambda: os.getenv("MOCK_ML_URL", "http://127.0.0.1:8001"))
    toir_url: str = field(default_factory=lambda: os.getenv("MOCK_TOIR_URL", "http://127.0.0.1:8002"))
    database_url: str = field(default_factory=lambda: os.getenv(
        "DATABASE_URL", "postgresql://mechanic:mechanic@127.0.0.1:5433/mechanic"
    ))
    rabbitmq_url: str = field(default_factory=lambda: os.getenv(
        "RABBITMQ_URL", "amqp://mechanic:mechanic@127.0.0.1:5673/"
    ))
    qdrant_url: str = field(default_factory=lambda: os.getenv("QDRANT_URL", "http://127.0.0.1:6333"))
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://127.0.0.1:6380/0"))
    manuals_path: Path = field(default_factory=lambda: Path(os.getenv("MANUALS_PATH", "materials")))
    llm_base_url: str | None = field(default_factory=lambda: os.getenv("LLM_BASE_URL") or None)
    llm_api_key: str | None = field(default_factory=lambda: os.getenv("LLM_API_KEY") or None, repr=False)
    llm_model: str | None = field(default_factory=lambda: os.getenv("LLM_MODEL") or None)
    reader_provider: str = field(default_factory=lambda: os.getenv("READER_PROVIDER", "ollama"))
    reader_model: str | None = field(default_factory=lambda: text_model("READER_MODEL"))
    reader_base_url: str | None = field(default_factory=lambda: os.getenv("READER_BASE_URL") or None)
    dialog_context_model: str | None = field(default_factory=lambda: text_model("DIALOG_CONTEXT_MODEL"))
    gigachat_credentials: str = field(default_factory=lambda: os.getenv("GIGACHAT_CREDENTIALS", ""), repr=False)
    gigachat_scope: str = field(default_factory=lambda: os.getenv("GIGACHAT_SCOPE", "GIGACHAT_API_PERS"))
    gigachat_ca_pem: str | None = field(default_factory=lambda: os.getenv("GIGACHAT_CA_PEM") or None, repr=False)
    photo_chat_enabled: bool = field(default_factory=lambda: os.getenv("PHOTO_CHAT_ENABLED") == "1")
    photo_chat_manual_only: bool = field(default_factory=lambda: os.getenv("PHOTO_CHAT_MANUAL_ONLY") == "1")
    photo_guidance_v2: bool = field(default_factory=lambda: os.getenv("PHOTO_GUIDANCE_V2") == "1")
    photo_caption_classifier: bool = field(default_factory=lambda: os.getenv("PHOTO_CAPTION_CLASSIFIER") == "1")
    photo_vision_model: str = field(default_factory=lambda: os.getenv("PHOTO_VISION_MODEL", "qwen3.5:4b"))
    photo_vision_base_url: str = field(default_factory=lambda: os.getenv("PHOTO_VISION_BASE_URL", "http://ollama:11434"))
