import logging
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from catalog import parse_movie_id


logger = logging.getLogger("gateway")
router = APIRouter(prefix="/api")


class TranslateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=3000)
    target: Literal["es", "en"] = "es"

    @field_validator("text", mode="before")
    @classmethod
    def normalize_text(cls, value):
        return value.strip() if isinstance(value, str) else value


class HistoryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(max_length=500)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=500)
    history: list[HistoryItem] = Field(default_factory=list, max_length=6)
    movie_id: str

    @field_validator("message", mode="before")
    @classmethod
    def normalize_message(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("movie_id", mode="before")
    @classmethod
    def normalize_movie_id(cls, value):
        return value.strip() if isinstance(value, str) else value


def _unavailable():
    return JSONResponse(
        status_code=503,
        content={"error": "El asistente no está disponible; probá de nuevo en unos minutos"},
        headers={"Retry-After": "5"},
    )


def _bad_gateway():
    return JSONResponse(
        status_code=502,
        content={"error": "El asistente no pudo procesar la solicitud"},
    )


async def _call_llm(request: Request, path: str, payload: dict, key: str):
    try:
        response = await request.app.state.llm_service.post(path, json=payload)
    except httpx.RequestError as exc:
        logger.warning("llm-service falló: excepción %s", type(exc).__name__)
        return _unavailable()

    if response.status_code == 503:
        logger.warning("llm-service falló: status HTTP %s", response.status_code)
        return _unavailable()
    if response.status_code != 200:
        logger.warning("llm-service falló: status HTTP %s", response.status_code)
        return _bad_gateway()

    try:
        data = response.json()
        value = data[key]
    except (ValueError, KeyError, TypeError):
        logger.warning("llm-service falló: respuesta inválida")
        return _bad_gateway()

    if not isinstance(value, str):
        logger.warning("llm-service falló: respuesta inválida")
        return _bad_gateway()
    return value


@router.post("/translate")
async def translate(request: Request, body: TranslateRequest):
    result = await _call_llm(
        request,
        "/translate",
        {"text": body.text, "target": body.target},
        "translation",
    )
    if isinstance(result, JSONResponse):
        return result
    return {"translation": result}


def _text_list(value, limit, length):
    if not isinstance(value, list):
        return []
    return [item[:length] for item in value[:limit] if isinstance(item, str)]


def _movie_context(movie: dict) -> dict:
    year = movie.get("year")
    if not isinstance(year, int) or isinstance(year, bool):
        year = None

    directors = movie.get("directors", movie.get("director", []))
    if isinstance(directors, list):
        director = ", ".join(director for director in directors if isinstance(director, str))
    elif isinstance(directors, str):
        director = directors
    else:
        director = ""

    plot = movie.get("plot")
    if not isinstance(plot, str):
        plot = ""
    title = movie.get("title")

    return {
        "title": title if isinstance(title, str) else "",
        "year": year,
        "plot": plot,
        "genres": _text_list(movie.get("genres", []), 10, 50),
        "cast": _text_list(movie.get("cast", []), 10, 100),
        "director": director,
    }


@router.post("/chat")
async def chat(request: Request, body: ChatRequest):
    history = [{"role": item.role, "content": item.content} for item in body.history]
    payload = {"message": body.message, "history": history}

    object_id = parse_movie_id(body.movie_id)
    db = request.app.state.mongo.db
    movie = await db.movies.find_one({"_id": object_id})
    if movie is None:
        raise HTTPException(status_code=404, detail="película no encontrada")

    payload["movie"] = _movie_context(movie)

    reply = await _call_llm(request, "/chat", payload, "reply")
    if isinstance(reply, JSONResponse):
        return reply
    return {"reply": reply}
