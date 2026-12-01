import asyncio
import logging
from collections.abc import Awaitable, Callable

import httpx

from config import Settings
from errors import PipelineError

logger = logging.getLogger("cleaner")


class LLMUnavailable(Exception):
    pass


class RatingImputer:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = httpx.AsyncClient(
            base_url=settings.llm_service_url,
            timeout=httpx.Timeout(settings.llm_timeout),
        )

    async def wait_ready(
        self,
        timeout: float,
        on_wait: Callable[[], Awaitable[None]] | None = None,
    ) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            try:
                response = await self.client.get("/ready")
                if response.status_code == 200 and response.json().get("status") == "ready":
                    return True
            except (httpx.RequestError, ValueError):
                pass

            if loop.time() >= deadline:
                return False
            if on_wait is not None:
                await on_wait()
            await asyncio.sleep(5)

    async def rate_batch(self, comments: list[str]) -> list[dict]:
        try:
            response = await self.client.post(
                "/rating/batch",
                json={"comments": comments, "explain": True},
            )
        except httpx.RequestError as exc:
            raise LLMUnavailable("no se pudo conectar con llm-service") from exc

        if response.status_code == 503:
            raise LLMUnavailable("llm-service no está disponible")
        if response.status_code >= 400:
            raise LLMUnavailable(f"llm-service respondió {response.status_code}")
        try:
            data = response.json()
            results = data["results"]
        except (ValueError, KeyError, TypeError) as exc:
            raise LLMUnavailable("respuesta inválida de llm-service") from exc
        if not isinstance(results, list) or len(results) != len(comments):
            raise LLMUnavailable("respuesta incompleta de llm-service")
        return results

    async def rate_single(self, comment: str) -> dict:
        try:
            response = await self.client.post("/rating", json={"comment": comment})
        except httpx.RequestError as exc:
            raise LLMUnavailable("no se pudo conectar con llm-service") from exc
        if response.status_code >= 400:
            raise LLMUnavailable(f"llm-service respondió {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:
            raise LLMUnavailable("respuesta inválida de llm-service") from exc

    async def close(self) -> None:
        await self.client.aclose()


async def call_batch_with_retry(
    imputer: RatingImputer,
    comments: list[str],
    attempts: int = 5,
) -> list[dict]:
    last_error = None
    for attempt in range(1, attempts + 1):
        try:
            return await imputer.rate_batch(comments)
        except LLMUnavailable as exc:
            last_error = exc
            logger.warning("lote LLM falló (%s/%s): %s", attempt, attempts, exc)
            if attempt < attempts:
                await asyncio.sleep(min(2 * attempt, 10))
    raise PipelineError("LLM no disponible para imputar ratings") from last_error
