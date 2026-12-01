import asyncio
import logging
from datetime import datetime, timezone

from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError

logger = logging.getLogger("recsys")

MOVIE_FIELDS = {
    "_id": 1,
    "title": 1,
    "year": 1,
    "genres": 1,
    "cast": 1,
    "directors": 1,
    "plot": 1,
    "fullplot": 1,
    "poster": 1,
    "imdb": 1,
}

REVIEW_FIELDS = {"_id": 0, "movie_id": 1, "user_id": 1, "rating": 1}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class MongoStorage:
    def __init__(self, settings):
        self.settings = settings
        self.client = None
        self.db = None

    async def connect(self) -> None:
        for attempt in range(1, 31):
            try:
                self.client = AsyncMongoClient(
                    self.settings.mongo_host,
                    self.settings.mongo_port,
                    username=self.settings.mongo_user,
                    password=self.settings.mongo_password,
                    authSource="admin",
                    serverSelectionTimeoutMS=3000,
                )
                await self.client.admin.command("ping")
                self.db = self.client[self.settings.mongo_db]
                logger.info("conexión a MongoDB establecida")
                return
            except PyMongoError:
                if self.client is not None:
                    await self.client.close()
                    self.client = None
                if attempt == 30:
                    raise
                await asyncio.sleep(min(2 * attempt, 10))

    async def close(self) -> None:
        if self.client is not None:
            await self.client.close()

    async def state(self) -> dict:
        return await self.db.system_state.find_one({"_id": "pipeline"}) or {}

    async def set_recsys(self, **fields) -> None:
        fields["updated_at"] = utcnow()
        await self.db.system_state.update_one(
            {"_id": "pipeline"},
            {"$set": {f"recsys.{key}": value for key, value in fields.items()}},
            upsert=True,
        )

    async def load_catalog(self) -> list:
        return await self.db.movies.find({}, MOVIE_FIELDS).to_list(length=None)

    async def load_reviews(self) -> list:
        filtro = {"rating": {"$in": [1, 2, 3, 4, 5]}}
        return await self.db.reviews.find(filtro, REVIEW_FIELDS).to_list(length=None)
