import logging
import os
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import httpx
from fastapi import Request, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pymongo.errors import ConnectionFailure
from starlette.exceptions import HTTPException as StarletteHTTPException

from audit import router as audit_router
from assistant import router as assistant_router
from catalog import router as catalog_router
from messaging import RabbitPublisher
from pipeline import router as pipeline_router, votes_allowed
from recommendations import router as recommendations_router
from storage import MongoStorage

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s gateway %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger("gateway")

publisher = RabbitPublisher()
mongo = MongoStorage()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await publisher.connect()
    await mongo.connect()
    app.state.mongo = mongo
    app.state.llm_service = httpx.AsyncClient(
        base_url=os.getenv("LLM_SERVICE_URL", "http://llm-service:8000").rstrip("/"),
        timeout=httpx.Timeout(55.0, connect=5.0),
    )
    app.state.recsys_client = httpx.AsyncClient(
        base_url=os.getenv("RECSYS_URL", "http://recsys:8000"),
        timeout=httpx.Timeout(3.0),
    )
    yield
    await app.state.llm_service.aclose()
    await app.state.recsys_client.aclose()
    await mongo.close()
    await publisher.close()


app = FastAPI(lifespan=lifespan)
app.include_router(catalog_router)
app.include_router(pipeline_router)
app.include_router(audit_router)
app.include_router(assistant_router)
app.include_router(recommendations_router)


class Interaction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: str
    movie_id: str
    rating: int = Field(strict=True, ge=1, le=5)
    comment: str = Field(min_length=1, max_length=1000)

    @field_validator("user_id")
    @classmethod
    def validate_user_id(cls, value):
        if not re.fullmatch(r"usr_[0-9]{4}", value):
            raise ValueError("user_id debe tener formato usr_NNNN")
        number = int(value[4:])
        if number < 1 or number > 2000:
            raise ValueError("user_id debe estar entre usr_0001 y usr_2000")
        return value

    @field_validator("movie_id")
    @classmethod
    def validate_movie_id(cls, value):
        if not re.fullmatch(r"[0-9A-Fa-f]{24}", value):
            raise ValueError("movie_id debe tener 24 caracteres hexadecimales")
        return value

    @field_validator("comment", mode="before")
    @classmethod
    def normalize_comment(cls, value):
        if isinstance(value, str):
            return value.strip()
        return value


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    message = exc.errors()[0].get("msg", "datos inválidos")
    if message.startswith("Value error,"):
        message = message.split("Value error,", 1)[1].strip()
    else:
        message = "datos inválidos"
    return JSONResponse(status_code=400, content={"error": message})


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse(status_code=exc.status_code, content={"error": str(exc.detail)})


@app.exception_handler(ConnectionFailure)
async def mongo_exception_handler(request: Request, exc: ConnectionFailure):
    return JSONResponse(status_code=503, content={"error": "Mongo no disponible"})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/interactions")
async def create_interaction(interaction: Interaction):
    if not await votes_allowed(mongo.db):
        return JSONResponse(
            status_code=503,
            content={"error": "El sistema está procesando los datos; probá de nuevo en unos minutos"},
            headers={"Retry-After": "5"},
        )

    interaction_id = str(uuid.uuid4())
    message = {
        "interaction_id": interaction_id,
        "user_id": interaction.user_id,
        "movie_id": interaction.movie_id,
        "rating": interaction.rating,
        "comment": interaction.comment,
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }

    try:
        await publisher.publish(message, interaction_id)
    except Exception:
        logger.exception("publicación fallida interaction_id=%s", interaction_id)
        return JSONResponse(status_code=503, content={"error": "RabbitMQ no disponible"})

    logger.info(
        "publicación exitosa interaction_id=%s user_id=%s movie_id=%s",
        interaction_id,
        interaction.user_id,
        interaction.movie_id,
    )
    return JSONResponse(status_code=202, content={"interaction_id": interaction_id})
