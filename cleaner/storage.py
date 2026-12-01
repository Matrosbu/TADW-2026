import asyncio
import logging

from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError

from config import Settings

logger = logging.getLogger("cleaner")


class MongoStorage:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = None
        self.db = None

    async def connect(self) -> None:
        self.client = AsyncMongoClient(
            self.settings.mongo_host,
            self.settings.mongo_port,
            username=self.settings.mongo_user,
            password=self.settings.mongo_password,
            authSource="admin",
            serverSelectionTimeoutMS=3000,
        )
        self.db = self.client[self.settings.mongo_db]

        last_error = None
        for attempt in range(1, 31):
            try:
                await self.client.admin.command("ping")
                logger.info("conexión a MongoDB establecida")
                return
            except PyMongoError as exc:
                last_error = exc
                logger.warning("MongoDB no disponible, reintento %s/30", attempt)
                await asyncio.sleep(min(2 * attempt, 10))
        raise RuntimeError("no se pudo conectar a MongoDB") from last_error

    async def ensure_indexes(self) -> None:
        db = self.db
        await db.movies.create_index({"imdb.id": 1})
        await db.reviews.create_index({"movie_id": 1})
        await db.reviews.create_index({"user_id": 1})
        await db.reviews.create_index({"movie_id": 1, "user_id": 1})
        await db.audit_runs.create_index({"started_at": -1})
        await db.audit_events.create_index({"run_id": 1, "type": 1, "created_at": -1})
        await db.audit_events.create_index({"collection": 1, "record_id": 1})
        logger.info("índices de limpieza y auditoría verificados")

    async def close(self) -> None:
        if self.client:
            await self.client.close()
