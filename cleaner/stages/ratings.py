import logging
import time
from collections import defaultdict

from errors import PipelineError
from llm import LLMUnavailable, call_batch_with_retry
from rules.reviews import normalize_comment, rating_is_valid

logger = logging.getLogger("cleaner")

MODEL_NAME = "Qwen2.5-1.5B-Instruct"


def _insufficient_information(result: dict) -> bool:
    if result.get("rating") == 0:
        return True
    text = " ".join(str(result.get(key, "")) for key in ("error", "reason")).casefold()
    return "sin informacion" in text or "sin información" in text


async def _record_imputation(ctx, comment: str, result: dict, entries: list, method: str) -> bool:
    rating = result.get("rating")
    if not rating_is_valid(rating):
        return False

    reason = result.get("reason") or "imputado por LLM"
    ids = [review_id for review_id, _ in entries]
    await ctx.db.reviews.update_many({"_id": {"$in": ids}}, {"$set": {"rating": rating}})
    for review_id, before in entries:
        await ctx.audit.event(
            "review_rating_llm_imputed",
            "reviews",
            review_id,
            field="rating",
            before=before,
            after=rating,
            reason=reason,
            method="llm",
            metadata={
                "comment": comment,
                "model": MODEL_NAME,
                "cached": bool(result.get("cached")),
                "fallback": method == "llm_fallback",
            },
        )
    ctx.state.stats["ratings_llm_imputed"] += len(entries)
    return True


async def _record_failure(ctx, entries: list, reason: str) -> None:
    state = ctx.state
    state.llm["failed"] += 1
    state.stats["ratings_llm_failed"] += len(entries)

    invalid_ids = [review_id for review_id, before in entries if before is not None]
    if invalid_ids:
        await ctx.db.reviews.update_many(
            {"_id": {"$in": invalid_ids}},
            {"$set": {"rating": None}},
        )

    for review_id, before in entries:
        await ctx.audit.event(
            "review_rating_llm_failed",
            "reviews",
            review_id,
            field="rating",
            before=before,
            after=None,
            reason=reason,
            method="llm",
        )


async def impute_ratings(ctx) -> None:
    db = ctx.db
    state = ctx.state
    await state.set_step("impute_ratings", "running")
    logger.info("etapa impute_ratings iniciada")
    started = time.monotonic()

    invalid_filter = {
        "$or": [
            {"rating": {"$exists": False}},
            {"rating": None},
            {"rating": {"$type": "string"}},
            {"rating": {"$type": "double"}},
            {"rating": {"$lt": 1}},
            {"rating": {"$gt": 5}},
        ]
    }
    groups: dict[str, list] = defaultdict(list)
    projection = {"_id": 1, "comment": 1, "rating": 1}
    async for review in db.reviews.find(invalid_filter, projection):
        comment = normalize_comment(review.get("comment"))
        groups[comment].append((review["_id"], review.get("rating")))

    total = len(groups)
    if total:
        await state.set_progress(0, total)
    logger.info("comentarios únicos con rating inválido: %s", total)

    if total:
        await state.set_current_step("waiting_llm")
        logger.info("esperando a que llm-service y el modelo estén listos")
        ready = await ctx.llm.wait_ready(ctx.settings.llm_timeout)
        if not ready:
            raise PipelineError("el modelo de lenguaje no estuvo disponible a tiempo")
        await state.set_current_step("impute_ratings")

        texts = list(groups)
        batch_size = ctx.settings.llm_batch_size
        done = 0

        for start in range(0, total, batch_size):
            batch = texts[start:start + batch_size]
            results = await call_batch_with_retry(ctx.llm, [text[:2000] for text in batch])

            for comment, result in zip(batch, results):
                entries = groups[comment]
                state.llm["calls"] += 1
                if result.get("cached"):
                    state.llm["cache_hits"] += 1

                if await _record_imputation(ctx, comment, result, entries, "llm"):
                    continue

                fallback = None
                if not _insufficient_information(result):
                    try:
                        fallback = await ctx.llm.rate_single(comment[:2000])
                    except LLMUnavailable as exc:
                        logger.warning("fallback LLM falló para un comentario: %s", exc)

                if fallback is not None and await _record_imputation(ctx, comment, fallback, entries, "llm_fallback"):
                    continue

                reason = result.get("error") or result.get("reason") or "respuesta del modelo sin rating"
                await _record_failure(ctx, entries, reason)

            done += len(batch)
            await ctx.audit.flush()
            await state.set_progress(done, total)
            await state.sync()
            logger.info("comentarios imputados: %s/%s", done, total)

    state.llm["duration_ms"] = int((time.monotonic() - started) * 1000)
    await state.set_step("impute_ratings", "done")
    await state.set_progress(total, total)
    await state.sync()
    logger.info(
        "etapa impute_ratings finalizada: imputados=%s fallidos=%s duración_ms=%s",
        state.stats["ratings_llm_imputed"],
        state.stats["ratings_llm_failed"],
        state.llm["duration_ms"],
    )
