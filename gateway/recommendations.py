import re

import httpx
from fastapi import APIRouter, HTTPException, Request

from catalog import parse_movie_id
from pipeline import votes_allowed

router = APIRouter(prefix="/api")
USER_ID_RE = re.compile(r"^usr_(?:000[1-9]|00[1-9][0-9]|0[1-9][0-9]{2}|1[0-9]{3}|2000)$")


async def _require_ready(request: Request) -> None:
    if not await votes_allowed(request.app.state.mongo.db):
        raise HTTPException(
            status_code=503,
            detail="El sistema está procesando los datos; probá de nuevo en unos minutos",
        )


def _check_limit(limit: int) -> None:
    if limit < 1 or limit > 20:
        raise HTTPException(status_code=400, detail="limit inválido")


async def _call_recsys(request: Request, path: str, params: dict) -> dict:
    try:
        response = await request.app.state.recsys_client.get(path, params=params)
    except (httpx.RequestError, httpx.TimeoutException):
        raise HTTPException(status_code=503, detail="Motor de recomendaciones no disponible")
    if response.status_code == 404:
        raise HTTPException(status_code=404, detail="película no encontrada")
    if response.status_code != 200:
        raise HTTPException(
            status_code=503,
            detail=f"Motor de recomendaciones no disponible ({response.status_code})",
        )
    return response.json()


@router.get("/recommendations")
async def recommendations(
    request: Request,
    user_id: str | None = None,
    limit: int = 12,
):
    await _require_ready(request)
    _check_limit(limit)
    if user_id is not None and not USER_ID_RE.fullmatch(user_id):
        raise HTTPException(status_code=400, detail="user_id inválido")

    params = {"limit": limit}
    if user_id is not None:
        params["user_id"] = user_id
    return await _call_recsys(request, "/recommendations", params)


@router.get("/movies/{movie_id}/similar")
async def similar_movies(request: Request, movie_id: str, limit: int = 12):
    await _require_ready(request)
    _check_limit(limit)
    object_id = parse_movie_id(movie_id)
    return await _call_recsys(request, f"/movies/{object_id}/similar", {"limit": limit})
