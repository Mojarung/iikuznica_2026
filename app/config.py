import os
from dataclasses import dataclass, field
from pathlib import Path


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
    reader_model: str | None = field(default_factory=lambda: os.getenv("READER_MODEL") or None)
    reader_base_url: str | None = field(default_factory=lambda: os.getenv("READER_BASE_URL") or None)
    dialog_context_model: str | None = field(default_factory=lambda: os.getenv("DIALOG_CONTEXT_MODEL") or None)
    photo_chat_enabled: bool = field(default_factory=lambda: os.getenv("PHOTO_CHAT_ENABLED") == "1")
    photo_chat_manual_only: bool = field(default_factory=lambda: os.getenv("PHOTO_CHAT_MANUAL_ONLY") == "1")
    photo_vision_model: str = field(default_factory=lambda: os.getenv("PHOTO_VISION_MODEL", "qwen3.5:4b"))
    photo_vision_base_url: str = field(default_factory=lambda: os.getenv("PHOTO_VISION_BASE_URL", "http://ollama:11434"))
