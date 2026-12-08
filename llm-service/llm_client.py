import asyncio
import os

import httpx


class LLMUnavailable(Exception):
    pass


class LLMBadRequest(Exception):
    pass


LLM_URL = os.getenv("LLM_URL", "http://llm:8080").rstrip("/")
LLM_CONCURRENCY = int(os.getenv("LLM_CONCURRENCY", "2"))
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "300"))


class LLMClient:
    def __init__(self) -> None:
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(LLM_TIMEOUT))
        self._semaphore = asyncio.Semaphore(max(1, LLM_CONCURRENCY))

    async def close(self) -> None:
        await self._client.aclose()

    async def chat(
        self,
        messages: list[dict],
        max_tokens: int,
        temperature: float,
        response_format: dict[str, str] | None = None,
    ) -> str:
        payload = {
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if response_format is not None:
            payload["response_format"] = response_format

        async with self._semaphore:
            try:
                response = await self._client.post(
                    f"{LLM_URL}/v1/chat/completions", json=payload
                )
            except httpx.TimeoutException as exc:
                raise LLMUnavailable("tiempo de espera agotado al contactar el modelo") from exc
            except httpx.RequestError as exc:
                raise LLMUnavailable("no se pudo conectar con el modelo") from exc

            if response.status_code >= 500:
                raise LLMUnavailable("el modelo no esta disponible")

            if response.status_code >= 400:
                raise LLMBadRequest("el modelo rechazo la solicitud")

            try:
                data = response.json()
                content = data["choices"][0]["message"]["content"]
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise LLMUnavailable("el modelo devolvio una respuesta invalida") from exc

            if not isinstance(content, str):
                raise LLMUnavailable("el modelo devolvio una respuesta invalida")
            return content
