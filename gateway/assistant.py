import json
import logging
import re
import unicodedata
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from catalog import parse_movie_id


logger = logging.getLogger("gateway")
router = APIRouter(prefix="/api")

CATALOG_STOPWORDS = {
    "que", "qué", "como", "cómo", "cual", "cuál", "cuales", "cuáles",
    "para", "por", "con", "los", "las", "una", "uno", "del", "esta",
    "este", "esto", "sobre", "entre", "pelicula", "película",
    "peliculas", "películas", "recomenda", "recomiendes", "recomendame",
    "recomiéndame", "similar", "similares", "tienen", "comun", "común",
    "quiero", "busco", "dame", "algo", "alguna", "algun", "algún",
}
RECOMMENDATION_STOPWORDS = {
    "a", "al", "algo", "alguna", "algun", "and", "buena", "bueno", "de",
    "del", "en", "for", "good", "la", "las", "los", "me", "movie", "movies",
    "pelicula", "peliculas", "please", "por", "favor", "recommend", "recommendation",
    "recomendacion", "recomendaciones", "recomendame", "recomiendame", "recomienda",
    "recomiendes", "sugerime", "sugiere", "una", "un", "with",
}
GENRE_ALIASES = {
    "Action": ("accion", "action"),
    "Adventure": ("aventura", "adventure"),
    "Animation": ("animacion", "animation"),
    "Biography": ("biografia", "biography"),
    "Comedy": ("comedia", "comedy"),
    "Crime": ("crimen", "policial", "crime"),
    "Documentary": ("documental", "documentary"),
    "Drama": ("drama",),
    "Family": ("familiar", "family"),
    "Fantasy": ("fantasia", "fantasy"),
    "Film-Noir": ("film noir", "film-noir"),
    "History": ("historica", "historico", "history"),
    "Horror": ("terror", "horror"),
    "Music": ("musica", "music"),
    "Musical": ("musical",),
    "Mystery": ("misterio", "mystery"),
    "Romance": ("romance", "romantica", "romantic"),
    "Sci-Fi": ("ciencia ficcion", "ciencia-ficcion", "sci fi", "sci-fi", "science fiction", "scifi"),
    "Short": ("corto", "short"),
    "Sport": ("deporte", "deportes", "sport"),
    "Thriller": ("suspenso", "thriller"),
    "War": ("guerra", "war"),
    "Western": ("western",),
}
RECOMMENDATION_REQUEST = re.compile(
    r"\b(?:recomend\w*|recomiend\w*|suger\w*|recommend\w*|suggest\w*|"
    r"similar|parecid\w*)\b"
)


class TranslateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=800)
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
    movie_id: str | None = None

    @field_validator("message", mode="before")
    @classmethod
    def normalize_message(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("movie_id", mode="before")
    @classmethod
    def normalize_movie_id(cls, value):
        if value is None:
            return None
        value = value.strip() if isinstance(value, str) else value
        return value or None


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


def _normalize_search_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.casefold())
    return "".join(char for char in normalized if not unicodedata.combining(char))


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

    context = {
        "title": title if isinstance(title, str) else "",
        "year": year,
        "plot": plot,
        "genres": _text_list(movie.get("genres", []), 10, 50),
        "cast": _text_list(movie.get("cast", []), 5, 100),
        "director": director,
    }
    if movie.get("_id") is not None:
        context["movie_id"] = str(movie["_id"])

    imdb = movie.get("imdb")
    if isinstance(imdb, dict):
        rating = imdb.get("rating")
        if isinstance(rating, (int, float)) and not isinstance(rating, bool):
            context["rating"] = rating
    return context


def _recommendation_query(message: str, reference_movie: dict | None = None) -> dict:
    normalized = _normalize_search_text(message)
    query = {}

    for genre, aliases in GENRE_ALIASES.items():
        if any(re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", normalized) for alias in aliases):
            query["genres"] = genre
            break

    year_range = None
    year_match = re.search(r"\b((?:19|20)\d)0s\b", normalized)
    if year_match:
        start = int(year_match.group(1) + "0")
        year_range = (start, start + 9)
    else:
        year_match = re.search(r"\b(\d{2})['’]?s\b", normalized)
        if year_match:
            decade = int(year_match.group(1))
            start = (1900 if decade >= 30 else 2000) + decade
            start = (start // 10) * 10
            year_range = (start, start + 9)
        else:
            year_match = re.search(r"\b(?:decada(?: de)?|los)\s+(\d{2})\b", normalized)
            if year_match:
                decade = int(year_match.group(1))
                start = (1900 if decade >= 30 else 2000) + decade
                start = (start // 10) * 10
                year_range = (start, start + 9)
            else:
                year_match = re.search(r"\b(19\d{2}|20\d{2})\s*(?:-|a|hasta)\s*(19\d{2}|20\d{2})\b", normalized)
                if year_match:
                    year_range = (int(year_match.group(1)), int(year_match.group(2)))
                else:
                    year_match = re.search(r"\b(?:en|del|año)\s+(19\d{2}|20\d{2})\b", normalized)
                    if year_match:
                        year = int(year_match.group(1))
                        year_range = (year, year)

    if year_range:
        query["year"] = {"$gte": year_range[0], "$lte": year_range[1]}

    if "genres" not in query and reference_movie:
        reference_genres = _text_list(reference_movie.get("genres", []), 3, 50)
        if reference_genres:
            query["genres"] = {"$in": reference_genres}

    search_text = normalized
    for aliases in GENRE_ALIASES.values():
        for alias in aliases:
            search_text = re.sub(
                r"(?<!\w)" + re.escape(alias) + r"(?!\w)",
                " ",
                search_text,
            )
    search_text = re.sub(r"\b(?:(?:19|20)\d)0s|\d{2}['’]?s\b", " ", search_text)
    terms = [
        term for term in re.findall(r"[a-z0-9]{3,}", search_text)
        if term not in RECOMMENDATION_STOPWORDS
    ][:4]
    if terms:
        query["$or"] = [
            {field: {"$regex": re.escape(term), "$options": "i"}}
            for term in terms
            for field in ("title", "plot")
        ]

    if reference_movie and reference_movie.get("_id") is not None:
        query["_id"] = {"$ne": reference_movie["_id"]}
    return query


async def _recommendation_context(
    db,
    message: str,
    reference_movie: dict | None = None,
    limit: int = 5,
) -> list[dict]:
    projection = {
        "title": 1,
        "year": 1,
        "plot": 1,
        "genres": 1,
        "cast": 1,
        "directors": 1,
        "director": 1,
        "imdb.rating": 1,
    }
    movies = await (
        db.movies.find(_recommendation_query(message, reference_movie), projection)
        .sort([("imdb.rating", -1), ("imdb.votes", -1), ("_id", 1)])
        .limit(limit)
        .to_list(length=limit)
    )
    return [_movie_context(movie) for movie in movies]


def _validated_recommendation_ids(reply: str, catalog: list[dict]) -> list[str] | None:
    try:
        result = json.loads(reply)
    except (TypeError, json.JSONDecodeError):
        return None

    if not isinstance(result, dict) or not isinstance(result.get("movie_ids"), list):
        return None

    allowed_ids = {
        movie["movie_id"]
        for movie in catalog
        if isinstance(movie.get("movie_id"), str)
    }
    selected_ids = []
    for movie_id in result["movie_ids"]:
        if isinstance(movie_id, str) and movie_id in allowed_ids and movie_id not in selected_ids:
            selected_ids.append(movie_id)
        if len(selected_ids) == 3:
            break
    return selected_ids or None


def _resolve_recommendation_ids(reply: str, catalog: list[dict]) -> list[str] | None:
    selection_catalog = [
        {"movie_id": str(index)}
        for index, _ in enumerate(catalog, start=1)
    ]
    selections = _validated_recommendation_ids(reply, selection_catalog)
    if selections is None:
        return None
    return [catalog[int(selection) - 1]["movie_id"] for selection in selections]


def _format_recommendations(movie_ids: list[str], catalog: list[dict]) -> str:
    movies_by_id = {movie["movie_id"]: movie for movie in catalog}
    lines = ["Estas opciones están en el catálogo y coinciden con tu búsqueda:"]
    for movie_id in movie_ids:
        movie = movies_by_id[movie_id]
        title = movie.get("title") or "Película sin título"
        year = movie.get("year")
        suffix = f" ({year})" if isinstance(year, int) else ""
        lines.append(f"- {title}{suffix}")
    return "\n".join(lines)


async def _catalog_context(db, message: str, limit: int = 5) -> list[dict]:
    terms = [
        word for word in re.findall(r"[0-9A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{3,}", message)
        if word.casefold() not in CATALOG_STOPWORDS
    ][:4]
    if not terms:
        return []

    regex = "|".join(re.escape(term) for term in terms)
    projection = {
        "title": 1,
        "year": 1,
        "plot": 1,
        "genres": 1,
        "cast": 1,
        "directors": 1,
        "director": 1,
    }

    movies = await db.movies.find(
        {"title": {"$regex": regex, "$options": "i"}},
        projection,
    ).limit(limit).to_list(length=limit)

    if not movies:
        movies = await db.movies.find(
            {"plot": {"$regex": regex, "$options": "i"}},
            projection,
        ).limit(limit).to_list(length=limit)

    return [_movie_context(movie) for movie in movies]


@router.post("/chat")
async def chat(request: Request, body: ChatRequest):
    history = [{"role": item.role, "content": item.content} for item in body.history]
    payload = {"message": body.message, "history": history}

    db = request.app.state.mongo.db
    reference_movie = None

    if body.movie_id:
        object_id = parse_movie_id(body.movie_id)
        reference_movie = await db.movies.find_one({"_id": object_id})
        if reference_movie is None:
            raise HTTPException(status_code=404, detail="película no encontrada")
        payload["movie"] = _movie_context(reference_movie)

    if RECOMMENDATION_REQUEST.search(_normalize_search_text(body.message)):
        catalog = await _recommendation_context(db, body.message, reference_movie)
        if not catalog:
            return {
                "reply": "No encontré películas del catálogo que coincidan con esos criterios. Probá con otro género o época."
            }

        selection_catalog = [
            {**movie, "movie_id": str(index)}
            for index, movie in enumerate(catalog, start=1)
        ]
        payload["catalog"] = selection_catalog
        payload["recommendation_mode"] = True
        payload["history"] = []
        reply = await _call_llm(request, "/chat", payload, "reply")
        if isinstance(reply, JSONResponse):
            return reply
        movie_ids = _resolve_recommendation_ids(reply, catalog)
        if movie_ids is None:
            logger.warning("llm-service devolvió IDs de recomendación inválidos")
            return _bad_gateway()
        return {"reply": _format_recommendations(movie_ids, catalog)}

    if not reference_movie:
        payload["catalog"] = await _catalog_context(db, body.message)

    reply = await _call_llm(request, "/chat", payload, "reply")
    if isinstance(reply, JSONResponse):
        return reply
    return {"reply": reply}
