import os
from dataclasses import dataclass


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    mongo_host: str = os.getenv("MONGO_HOST", "mongo")
    mongo_port: int = _env_int("MONGO_PORT", 27017)
    mongo_user: str = os.getenv("MONGO_USER", "flix_admin")
    mongo_password: str = os.getenv("MONGO_PASSWORD", "dev_only_change_me")
    mongo_db: str = os.getenv("MONGO_DB", "peliculas-proyectos")
    rabbit_host: str = os.getenv("RABBITMQ_HOST", "rabbitmq")
    rabbit_port: int = _env_int("RABBITMQ_PORT", 5672)
    rabbit_user: str = os.getenv("RABBITMQ_USER", "flix")
    rabbit_password: str = os.getenv("RABBITMQ_PASSWORD", "dev_only_change_me")
    version: int = _env_int("RECSYS_VERSION", 1)
    neighbors: int = _env_int("RECSYS_NEIGHBORS", 40)
    user_recommendations: int = _env_int("RECSYS_USER_RECS", 100)
    max_plot_chars: int = _env_int("RECSYS_MAX_PLOT_CHARS", 1200)
    cache_path: str = os.getenv("RECSYS_CACHE_PATH", "/var/lib/recsys/index.json.gz")
    log_level: str = os.getenv("RECSYS_LOG_LEVEL", "INFO")

    @classmethod
    def from_env(cls) -> "Settings":
        return cls()
