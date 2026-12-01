import asyncio
import json
import logging
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone

from audit import AuditWriter
from config import Settings
from context import CleanerContext
from errors import PipelineError
from llm import RatingImputer
from messaging import PipelinePublisher
from rules.movies import movie_key
from rules.reviews import (
    duplicate_vote_key,
    is_anonymous_user,
    is_junk_comment,
    rating_is_valid,
)
from stages.movies import dedupe_movies, normalize_movies
from stages.ratings import impute_ratings
from stages.reviews import clean_reviews, dedupe_votes
from state import PipelineState
from storage import MongoStorage

logging.basicConfig(
    level=os.getenv("CLEANER_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s cleaner %(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger("cleaner")


async def dry_run(db, settings: Settings) -> None:
    groups: dict[str, int] = defaultdict(int)
    movie_ids = set()
    movies = 0
    async for movie in db.movies.find({}, {"_id": 1, "title": 1, "year": 1, "plot": 1, "imdb": 1}):
        groups[movie_key(movie)] += 1
        movie_ids.add(movie["_id"])
        movies += 1

    duplicate_groups = sum(1 for count in groups.values() if count > 1)
    duplicate_movies = sum(count - 1 for count in groups.values() if count > 1)

    reviews = 0
    junk = 0
    anonymous = 0
    orphan = 0
    invalid_ratings = 0
    vote_pairs: dict[tuple[str, str], int] = defaultdict(int)

    async for review in db.reviews.find({}, {"_id": 1, "movie_id": 1, "user_id": 1, "rating": 1, "comment": 1, "date": 1}):
        reviews += 1
        if is_junk_comment(review.get("comment")):
            junk += 1
        if is_anonymous_user(review.get("user_id")):
            anonymous += 1
        if review.get("movie_id") not in movie_ids:
            orphan += 1
        if not rating_is_valid(review.get("rating")):
            invalid_ratings += 1
        vote_pairs[duplicate_vote_key(review)] += 1

    print(
        json.dumps(
            {
                "dry_run": True,
                "version": settings.version,
                "estimated": {
                    "movies_read": movies,
                    "duplicate_movie_groups": duplicate_groups,
                    "duplicate_movies": duplicate_movies,
                    "reviews_read": reviews,
                    "junk_reviews": junk,
                    "anonymous_reviews": anonymous,
                    "orphan_reviews": orphan,
                    "invalid_ratings": invalid_ratings,
                    "duplicate_votes": sum(count - 1 for count in vote_pairs.values() if count > 1),
                },
            },
            ensure_ascii=False,
            indent=2,
        )
    )


async def finalize(ctx: CleanerContext) -> None:
    state = ctx.state
    await state.set_step("finalize", "running")

    if state.stats["ratings_llm_failed"] > 0:
        state.add_warning(
            f"{state.stats['ratings_llm_failed']} ratings quedaron sin imputar por fallos del LLM"
        )

    await state.set_progress(state.progress.get("total", 0), state.progress.get("total", 0))
    await state.set_step("finalize", "done")
    await state.finish("done")

    now = datetime.now(timezone.utc)
    movies = await ctx.db.movies.count_documents({})
    reviews = await ctx.db.reviews.count_documents({})
    try:
        await ctx.publisher.publish_with_retry(
            "data.cleaned",
            {
                "event": "data.cleaned",
                "run_id": state.run_id,
                "version": ctx.settings.version,
                "cleaned_at": now.isoformat().replace("+00:00", "Z"),
                "stats": {**state.stats, "movies": movies, "reviews": reviews},
            },
            state.run_id,
        )
    except Exception:
        logger.exception("no se pudo publicar data.cleaned")
        state.add_warning("no se pudo publicar el evento data.cleaned")
        await state.sync()

    await ctx.audit.sync(
        stats=state.stats,
        llm=state.llm,
        warnings=state.warnings,
        status="done",
        finished_at=now,
    )
    logger.info("limpieza completada run_id=%s", state.run_id)


async def run_stage(ctx: CleanerContext, name: str, stage) -> None:
    if ctx.state.is_step_done(name):
        logger.info("etapa %s ya completada; se omite", name)
        return
    await stage(ctx)


async def run(settings: Settings) -> int:
    storage = MongoStorage(settings)
    state = None
    audit = None
    publisher = None
    imputer = None

    try:
        await storage.connect()
        db = storage.db

        if settings.dry_run:
            await dry_run(db, settings)
            return 0

        await storage.ensure_indexes()
        state = PipelineState(db, settings.version)
        await state.load()

        if state.is_warm():
            logger.info("arranque en caliente: cleaning.status=done version=%s", settings.version)
            return 0

        await state.begin()
        audit = AuditWriter(db, state.run_id, settings.version)
        await audit.start(state.started_at)
        publisher = PipelinePublisher(settings)
        imputer = RatingImputer(settings)
        ctx = CleanerContext(
            settings=settings,
            db=db,
            state=state,
            audit=audit,
            publisher=publisher,
            llm=imputer,
            run_started_at=state.started_at,
        )

        try:
            await publisher.connect()
            await run_stage(ctx, "dedupe_movies", dedupe_movies)
            await run_stage(ctx, "normalize_movies", normalize_movies)
            await run_stage(ctx, "clean_reviews", clean_reviews)
            await run_stage(ctx, "dedupe_votes", dedupe_votes)
            await run_stage(ctx, "impute_ratings", impute_ratings)
            await finalize(ctx)
            return 0
        except Exception as exc:
            logger.exception("limpieza fallida run_id=%s", state.run_id)
            message = str(exc) if isinstance(exc, PipelineError) else f"{type(exc).__name__}: {exc}"
            await state.finish("failed", message)
            if audit is not None:
                await audit.sync(
                    stats=state.stats,
                    llm=state.llm,
                    warnings=state.warnings,
                    status="failed",
                    error=message,
                    finished_at=datetime.now(timezone.utc),
                )
            return 1
        finally:
            if imputer is not None:
                await imputer.close()
            if publisher is not None:
                await publisher.close()
    finally:
        await storage.close()


def main() -> int:
    settings = Settings.from_env()
    try:
        return asyncio.run(run(settings))
    except Exception:
        logger.exception("fallo fatal del agente de limpieza")
        return 1


if __name__ == "__main__":
    sys.exit(main())
