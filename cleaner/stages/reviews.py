import logging

from pymongo import DeleteOne, UpdateOne

from rules.reviews import (
    choose_duplicate_vote,
    coerce_rating,
    is_anonymous_user,
    is_junk_comment,
    normalize_comment,
    parse_review_date,
)

logger = logging.getLogger("cleaner")


def _date_event_type(reason: str | None) -> str:
    if reason == "date_future":
        return "review_date_future_clamped"
    if reason in ("date_yesterday", "date_circa"):
        return "review_date_heuristic"
    if reason == "date_invalid":
        return "review_date_invalid"
    return "review_date_normalized"


async def _flush_batch(ctx, deletes: list, updates: list) -> None:
    await ctx.audit.flush()
    if deletes:
        await ctx.db.reviews.bulk_write(deletes, ordered=False)
        deletes.clear()
    if updates:
        await ctx.db.reviews.bulk_write(updates, ordered=False)
        updates.clear()


async def clean_reviews(ctx) -> None:
    db = ctx.db
    state = ctx.state
    await state.set_step("clean_reviews", "running")
    logger.info("etapa clean_reviews iniciada")

    movie_ids = set(await db.movies.distinct("_id"))
    total = await db.reviews.count_documents({})
    state.stats["reviews_read"] = max(state.stats["reviews_read"], total)
    await state.set_progress(0, total)

    deletes: list[DeleteOne] = []
    updates: list[UpdateOne] = []
    processed = 0

    async for review in db.reviews.find({}):
        anomalies = []
        if is_junk_comment(review.get("comment")):
            anomalies.append(("review_junk_removed", "junk_reviews_deleted"))
        if is_anonymous_user(review.get("user_id")):
            anomalies.append(("review_anonymous_removed", "anonymous_reviews_deleted"))
        if review.get("movie_id") not in movie_ids:
            anomalies.append(("review_orphan_removed", "orphan_reviews_deleted"))

        if anomalies:
            deletes.append(DeleteOne({"_id": review["_id"]}))
            state.stats["reviews_deleted"] += 1
            for event_type, stat_key in anomalies:
                state.stats[stat_key] += 1
                await ctx.audit.event(
                    event_type,
                    "reviews",
                    review["_id"],
                    before=review,
                    after=None,
                    reason=event_type.replace("review_", "").replace("_removed", ""),
                    metadata={"anomalies": [item[0] for item in anomalies]},
                )
        else:
            update_fields = {}

            comment = review.get("comment")
            normalized_comment = normalize_comment(comment)
            if normalized_comment != comment:
                update_fields["comment"] = normalized_comment
                state.stats["comments_normalized"] += 1
                await ctx.audit.event(
                    "review_comment_normalized",
                    "reviews",
                    review["_id"],
                    field="comment",
                    before=comment,
                    after=normalized_comment,
                    reason="comment_whitespace",
                )

            date = review.get("date")
            if date is not None:
                parsed_date, reason, changed = parse_review_date(date, ctx.run_started_at)
                if changed:
                    update_fields["date"] = parsed_date
                    state.stats["dates_normalized"] += 1
                    if reason in ("date_yesterday", "date_circa"):
                        state.stats["dates_heuristic"] += 1
                    elif reason == "date_future":
                        state.stats["dates_clamped"] += 1
                    await ctx.audit.event(
                        _date_event_type(reason),
                        "reviews",
                        review["_id"],
                        field="date",
                        before=date,
                        after=parsed_date,
                        reason=reason or "date_normalized",
                        method="heuristic" if reason in ("date_yesterday", "date_circa") else "rule",
                    )

            rating_result = coerce_rating(review.get("rating"))
            if rating_result.changed:
                update_fields["rating"] = rating_result.value
                state.stats["ratings_cast"] += 1
                await ctx.audit.event(
                    "review_rating_cast",
                    "reviews",
                    review["_id"],
                    field="rating",
                    before=review.get("rating"),
                    after=rating_result.value,
                    reason=rating_result.reason or "rating_cast",
                )

            if update_fields:
                updates.append(UpdateOne({"_id": review["_id"]}, {"$set": update_fields}))

        processed += 1
        if processed % ctx.settings.progress_interval == 0:
            await _flush_batch(ctx, deletes, updates)
            await state.set_progress(processed, total)
            await state.sync()
            logger.info("reseñas procesadas: %s/%s", processed, total)

    await _flush_batch(ctx, deletes, updates)
    await state.set_step("clean_reviews", "done")
    await state.set_progress(total, total)
    await state.sync()
    logger.info(
        "etapa clean_reviews finalizada: eliminadas=%s basura=%s anónimas=%s huérfanas=%s",
        state.stats["reviews_deleted"],
        state.stats["junk_reviews_deleted"],
        state.stats["anonymous_reviews_deleted"],
        state.stats["orphan_reviews_deleted"],
    )


async def dedupe_votes(ctx) -> None:
    db = ctx.db
    state = ctx.state
    await state.set_step("dedupe_votes", "running")
    logger.info("etapa dedupe_votes iniciada")

    pipeline = [
        {
            "$group": {
                "_id": {"user_id": "$user_id", "movie_id": "$movie_id"},
                "count": {"$sum": 1},
                "ids": {"$push": "$_id"},
            }
        },
        {"$match": {"count": {"$gt": 1}}},
    ]
    aggregate_cursor = await db.reviews.aggregate(pipeline, allowDiskUse=True)
    groups = [row async for row in aggregate_cursor]
    await state.set_progress(0, len(groups))

    for index, group in enumerate(groups, start=1):
        reviews = await db.reviews.find({"_id": {"$in": group["ids"]}}).to_list(length=None)
        if len(reviews) < 2:
            continue
        winner = choose_duplicate_vote(reviews)
        losers = [review for review in reviews if review["_id"] != winner["_id"]]
        if not losers:
            continue

        for loser in losers:
            await ctx.audit.event(
                "review_duplicate_vote_removed",
                "reviews",
                loser["_id"],
                before=loser,
                after=None,
                reason="duplicate_user_movie",
                metadata={
                    "winner_id": str(winner["_id"]),
                    "user_id": str(group["_id"].get("user_id")),
                    "movie_id": str(group["_id"].get("movie_id")),
                },
            )

        await ctx.audit.flush()
        await db.reviews.delete_many({"_id": {"$in": [review["_id"] for review in losers]}})
        state.stats["reviews_deleted"] += len(losers)
        state.stats["duplicate_votes_removed"] += len(losers)

        if index % 50 == 0 or index == len(groups):
            await state.set_progress(index, len(groups))
            await state.sync()
            logger.info("grupos de votos duplicados procesados: %s/%s", index, len(groups))

    await state.set_step("dedupe_votes", "done")
    await state.set_progress(len(groups), len(groups))
    await state.sync()
    logger.info("etapa dedupe_votes finalizada: eliminados=%s", state.stats["duplicate_votes_removed"])
