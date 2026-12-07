import gzip
import json
import logging
import os
import tempfile

from index import Index

logger = logging.getLogger("recsys")

CACHE_FORMAT_VERSION = 1


def cache_key(settings, run_id: str, interactions_revision: str) -> dict:
    return {
        "run_id": run_id,
        "recsys_version": settings.version,
        "neighbors": settings.neighbors,
        "user_recommendations": settings.user_recommendations,
        "max_plot_chars": settings.max_plot_chars,
        "interactions_revision": interactions_revision,
    }


def load_index(path: str, expected_key: dict) -> Index | None:
    if not os.path.isfile(path):
        return None

    try:
        with gzip.open(path, "rt", encoding="utf-8") as cache_file:
            payload = json.load(cache_file)
        if not isinstance(payload, dict) or payload.get("format_version") != CACHE_FORMAT_VERSION:
            logger.info("snapshot de recomendaciones incompatible; se reconstruirá")
            return None
        if payload.get("key") != expected_key:
            logger.info("snapshot de recomendaciones desactualizado; se reconstruirá")
            return None
        return Index.from_snapshot(payload.get("index"))
    except (OSError, EOFError, ValueError, TypeError, OverflowError) as exc:
        logger.warning("no se pudo leer el snapshot de recomendaciones (%s); se reconstruirá", exc)
        return None


def save_index(path: str, key: dict, index: Index) -> None:
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    payload = {
        "format_version": CACHE_FORMAT_VERSION,
        "key": key,
        "index": index.to_snapshot(),
    }
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=".recsys-index-",
            suffix=".tmp",
            dir=directory,
            delete=False,
        ) as temporary_file:
            temporary_path = temporary_file.name
            with gzip.GzipFile(fileobj=temporary_file, mode="wb") as compressed:
                compressed.write(
                    json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")
                )
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            try:
                os.unlink(temporary_path)
            except FileNotFoundError:
                pass
