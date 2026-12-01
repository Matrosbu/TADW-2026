import logging
from collections import defaultdict

from rules.movies import (
    choose_canonical,
    merge_movie_documents,
    movie_key,
    normalize_movie,
)

logger = logging.getLogger("cleaner")


async def dedupe_movies(ctx) -> None:
    db = ctx.db
    state = ctx.state
    await state.set_step("dedupe_movies", "running")
    logger.info("etapa dedupe_movies iniciada")

    groups: dict[str, list] = defaultdict(list)
    total_movies = 0
    projection = {
        "_id": 1,
        "title": 1,
        "year": 1,
        "runtime": 1,
        "genres": 1,
        "imdb": 1,
        "released": 1,
        "type": 1,
        "plot": 1,
    }

    async for movie in db.movies.find({}, projection):
        groups[movie_key(movie)].append(movie["_id"])
        total_movies += 1
        if total_movies % ctx.settings.progress_interval == 0:
            logger.info("películas leídas para agrupar: %s", total_movies)

    state.stats["movies_read"] = max(state.stats["movies_read"], total_movies)

    review_counts: dict = {}
    counts_cursor = await db.reviews.aggregate([{"$group": {"_id": "$movie_id", "count": {"$sum": 1}}}])
    async for row in counts_cursor:
        review_counts[row["_id"]] = row["count"]

    duplicate_groups = [ids for ids in groups.values() if len(ids) > 1]
    await state.set_progress(0, len(duplicate_groups))

    for index, ids in enumerate(duplicate_groups, start=1):
        documents = await db.movies.find({"_id": {"$in": ids}}).to_list(length=None)
        if len(documents) < 2:
            continue

        canonical = choose_canonical(documents, review_counts)
        merged, fields_merged = merge_movie_documents(documents, canonical)
        other_documents = [document for document in documents if document["_id"] != canonical["_id"]]
        reviews_moved = sum(review_counts.get(document["_id"], 0) for document in other_documents)

        for other in other_documents:
            await ctx.audit.event(
                "movie_duplicate_removed",
                "movies",
                other["_id"],
                before=other,
                after=None,
                reason="duplicate_imdb_id",
                metadata={
                    "canonical_id": str(canonical["_id"]),
                    "reviews_moved": review_counts.get(other["_id"], 0),
                    "fields_merged": fields_merged,
                },
            )

        await ctx.audit.flush()

        if fields_merged:
            await db.movies.replace_one({"_id": canonical["_id"]}, merged)
        if other_documents:
            await db.reviews.update_many(
                {"movie_id": {"$in": [document["_id"] for document in other_documents]}},
                {"$set": {"movie_id": canonical["_id"]}},
            )
            await db.movies.delete_many({"_id": {"$in": [document["_id"] for document in other_documents]}})

        state.stats["movies_deduped"] += len(other_documents)
        state.stats["reviews_moved"] += reviews_moved

        if index % 50 == 0 or index == len(duplicate_groups):
            await state.set_progress(index, len(duplicate_groups))
            await state.sync()
            logger.info("grupos de películas procesados: %s/%s", index, len(duplicate_groups))

    await state.set_step("dedupe_movies", "done")
    await state.set_progress(len(duplicate_groups), len(duplicate_groups))
    await state.sync()
    logger.info(
        "etapa dedupe_movies finalizada: grupos=%s eliminadas=%s reseñas_movidas=%s",
        len(duplicate_groups),
        state.stats["movies_deduped"],
        state.stats["reviews_moved"],
    )


async def normalize_movies(ctx) -> None:
    db = ctx.db
    state = ctx.state
    await state.set_step("normalize_movies", "running")
    logger.info("etapa normalize_movies iniciada")

    total = await db.movies.count_documents({})
    await state.set_progress(0, total)
    processed = 0
    changed_movies = 0

    async for movie in db.movies.find({}):
        updates, changes = normalize_movie(movie)
        if updates:
            await db.movies.update_one({"_id": movie["_id"]}, {"$set": updates})
            changed_movies += 1
        for change in changes:
            stat_key = {
                "title": "titles_normalized",
                "year": "years_normalized",
                "runtime": "runtimes_normalized",
                "genres": "genres_normalized",
                "imdb.rating": "imdb_ratings_normalized",
                "imdb.votes": "imdb_votes_normalized",
            }.get(change.field)
            if stat_key:
                state.stats[stat_key] += 1
            await ctx.audit.event(
                "movie_field_normalized",
                "movies",
                movie["_id"],
                field=change.field,
                before=change.before,
                after=change.after,
                reason=change.reason,
            )

        processed += 1
        if processed % ctx.settings.progress_interval == 0:
            await ctx.audit.flush()
            await state.set_progress(processed, total)
            await state.sync()
            logger.info("películas normalizadas: %s/%s", processed, total)

    await ctx.audit.flush()
    state.stats["movies_normalized"] += changed_movies
    await state.set_step("normalize_movies", "done")
    await state.set_progress(total, total)
    await state.sync()
    logger.info("etapa normalize_movies finalizada: modificadas=%s", changed_movies)
