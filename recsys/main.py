import asyncio
import json
import logging
import re
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, HTTPException, Query, Request

from cache import cache_key, load_index, save_index
from config import Settings
from index import Index
from messaging import CleanedConsumer
from storage import MongoStorage

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s recsys %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger("recsys")

USER_RE = re.compile(r"^usr_(?:000[1-9]|00[1-9][0-9]|0[1-9][0-9]{2}|1[0-9]{3}|2000)$")
MOVIE_RE = re.compile(r"^[0-9a-fA-F]{24}$")


async def _build_index(app: FastAPI) -> bool:
    state = await app.state.storage.state()
    cleaning = state.get("cleaning") if isinstance(state, dict) else None
    if not isinstance(cleaning, dict) or cleaning.get("status") != "done":
        return False

    run_id = cleaning.get("run_id")
    await app.state.storage.set_recsys(status="building", run_id=run_id, error=None)
    app.state.index = None
    app.state.indexed_run_id = None
    try:
        key = cache_key(
            app.state.settings,
            run_id,
            await app.state.storage.interaction_revision(),
        )
        index = await asyncio.to_thread(load_index, app.state.settings.cache_path, key)
        cache_hit = index is not None
        if cache_hit:
            logger.info("snapshot de recomendaciones cargado para run_id=%s", run_id)
        else:
            logger.info("construyendo índices para run_id=%s", run_id)
            catalog, reviews = await asyncio.gather(
                app.state.storage.load_catalog(),
                app.state.storage.load_reviews(),
            )
            index = await asyncio.to_thread(Index, catalog, reviews, app.state.settings)
            try:
                await asyncio.to_thread(save_index, app.state.settings.cache_path, key, index)
            except (OSError, TypeError, ValueError):
                logger.exception("no se pudo guardar el snapshot de recomendaciones")
    except Exception as exc:
        await app.state.storage.set_recsys(
            status="failed",
            run_id=run_id,
            error=str(exc)[:500],
        )
        logger.exception("falló la construcción de índices run_id=%s", run_id)
        raise

    app.state.index = index
    app.state.indexed_run_id = run_id
    try:
        await app.state.storage.set_recsys(
            status="ready",
            run_id=run_id,
            error=None,
            stats={**index.stats, "cache_hit": cache_hit},
        )
    except Exception:
        app.state.index = None
        app.state.indexed_run_id = None
        raise
    logger.info("índices listos: %s cache_hit=%s", index.stats, cache_hit)
    return True


async def _process_cleaned_events(app: FastAPI) -> None:
    queue = app.state.consumer.queue
    try:
        await _build_index(app)
    except Exception:
        logger.exception("falló la construcción inicial del índice")

    while True:
        try:
            message = await queue.get(timeout=5, fail=False)
            if message is not None:
                try:
                    payload = json.loads(message.body)
                    state = await app.state.storage.state()
                    cleaning = state.get("cleaning") if isinstance(state, dict) else None
                    is_current = (
                        isinstance(cleaning, dict)
                        and cleaning.get("status") == "done"
                        and payload.get("run_id") == cleaning.get("run_id")
                    )
                    if is_current and app.state.indexed_run_id != cleaning.get("run_id"):
                        await _build_index(app)
                    await message.ack()
                except Exception:
                    logger.exception("no se pudo procesar el evento data.cleaned")
                    await message.nack(requeue=True)
                    await asyncio.sleep(5)
                    continue

            if app.state.index is None:
                try:
                    await _build_index(app)
                except Exception:
                    await asyncio.sleep(5)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("error consultando eventos de curación o MongoDB")
            await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = Settings.from_env()
    storage = MongoStorage(settings)
    consumer = CleanedConsumer(settings)
    await storage.connect()
    try:
        await consumer.connect()
        state = await storage.state()
        cleaning = state.get("cleaning") if isinstance(state, dict) else None
        if isinstance(cleaning, dict) and cleaning.get("status") == "done":
            await storage.set_recsys(
                status="building",
                run_id=cleaning.get("run_id"),
                error=None,
            )
    except Exception:
        await consumer.close()
        await storage.close()
        raise

    app.state.settings = settings
    app.state.storage = storage
    app.state.consumer = consumer
    app.state.index = None
    app.state.indexed_run_id = None
    worker = asyncio.create_task(_process_cleaned_events(app), name="cleaned-events")
    try:
        yield
    finally:
        worker.cancel()
        with suppress(asyncio.CancelledError):
            await worker
        await consumer.close()
        await storage.close()


app = FastAPI(title="DCIC-Flix26 Recommendation Engine", lifespan=lifespan)


def _ready_index(request: Request) -> Index:
    index = request.app.state.index
    if index is None:
        raise HTTPException(status_code=503, detail="Índice de recomendaciones todavía no disponible")
    return index


@app.get("/health")
async def health(request: Request):
    return {
        "status": "ok",
        "index_ready": request.app.state.index is not None,
    }


@app.get("/ready")
async def ready(request: Request):
    if request.app.state.index is None:
        raise HTTPException(status_code=503, detail="Índice de recomendaciones todavía no disponible")
    return {"status": "ready", "stats": request.app.state.index.stats}


@app.get("/recommendations")
async def recommendations(
    request: Request,
    user_id: str = Query(default="usr_0001", pattern=USER_RE.pattern),
    limit: int = Query(default=12, ge=1, le=20),
):
    index = _ready_index(request)
    return {
        "items": index.recommend(user_id, limit),
        "user_id": user_id,
    }


@app.get("/movies/{movie_id}/similar")
async def similar_movies(
    request: Request,
    movie_id: str,
    limit: int = Query(default=12, ge=1, le=20),
):
    if not MOVIE_RE.fullmatch(movie_id):
        raise HTTPException(status_code=400, detail="movie_id inválido")
    index = _ready_index(request)
    items = index.similar_movies(movie_id.lower(), limit)
    if items is None:
        raise HTTPException(status_code=404, detail="película no encontrada")
    return {"items": items, "movie_id": movie_id.lower()}
