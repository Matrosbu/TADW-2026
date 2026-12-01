import os
from dataclasses import dataclass


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    mongo_host: str
    mongo_port: int
    mongo_user: str
    mongo_password: str
    mongo_db: str
    rabbitmq_host: str
    rabbitmq_port: int
    rabbitmq_user: str
    rabbitmq_password: str
    llm_service_url: str
    llm_timeout: float
    llm_batch_size: int
    version: int
    dry_run: bool
    progress_interval: int

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            mongo_host=os.getenv("MONGO_HOST", "mongo"),
            mongo_port=_env_int("MONGO_PORT", 27017),
            mongo_user=os.getenv("MONGO_USER", "flix_admin"),
            mongo_password=os.getenv("MONGO_PASSWORD", "dev_only_change_me"),
            mongo_db=os.getenv("MONGO_DB", "peliculas-proyectos"),
            rabbitmq_host=os.getenv("RABBITMQ_HOST", "rabbitmq"),
            rabbitmq_port=_env_int("RABBITMQ_PORT", 5672),
            rabbitmq_user=os.getenv("RABBITMQ_USER", "flix"),
            rabbitmq_password=os.getenv("RABBITMQ_PASSWORD", "dev_only_change_me"),
            llm_service_url=os.getenv("LLM_SERVICE_URL", "http://llm-service:8000").rstrip("/"),
            llm_timeout=_env_float("CLEANER_LLM_TIMEOUT", 900.0),
            llm_batch_size=max(1, min(_env_int("CLEANER_LLM_BATCH_SIZE", 25), 50)),
            version=_env_int("CLEANER_VERSION", 1),
            dry_run=_env_bool("CLEANER_DRY_RUN", False),
            progress_interval=max(1, _env_int("CLEANER_PROGRESS_INTERVAL", 250)),
        )
