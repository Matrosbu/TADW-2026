from fastapi import APIRouter, HTTPException, Request

from catalog import check_pagination, paginate
from storage import serialize

router = APIRouter(prefix="/api/audit")


@router.get("/summary")
async def audit_summary(request: Request, run_id: str | None = None):
    db = request.app.state.mongo.db
    if run_id is not None and (len(run_id) < 1 or len(run_id) > 100):
        raise HTTPException(status_code=400, detail="run_id inválido")

    query = {"run_id": run_id} if run_id is not None else {}
    run = await db.audit_runs.find_one(
        query,
        sort=[("started_at", -1)] if run_id is None else None,
    )
    if run is None:
        raise HTTPException(status_code=404, detail="sin ejecuciones de auditoría")

    run_id = run.get("run_id") or run.get("_id")
    by_type = {}
    total = 0
    cursor = await db.audit_events.aggregate(
        [
            {"$match": {"run_id": run_id}},
            {"$group": {"_id": "$type", "count": {"$sum": 1}}},
            {"$sort": {"count": -1, "_id": 1}},
        ]
    )
    async for row in cursor:
        by_type[row["_id"]] = row["count"]
        total += row["count"]

    return {
        "run": serialize(run),
        "events": {"total": total, "by_type": by_type},
    }


@router.get("/runs")
async def audit_runs(request: Request, page: int = 1, size: int = 20):
    check_pagination(page, size)
    db = request.app.state.mongo.db
    return await paginate(
        db.audit_runs,
        {},
        None,
        [("started_at", -1), ("_id", -1)],
        page,
        size,
    )


@router.get("/events")
async def audit_events(
    request: Request,
    run_id: str | None = None,
    type: str | None = None,
    page: int = 1,
    size: int = 20,
):
    check_pagination(page, size)
    if run_id is not None and (len(run_id) < 1 or len(run_id) > 100):
        raise HTTPException(status_code=400, detail="run_id inválido")
    if type is not None and (len(type) < 1 or len(type) > 100):
        raise HTTPException(status_code=400, detail="type inválido")

    db = request.app.state.mongo.db
    if run_id is None:
        latest = await db.audit_runs.find_one({}, {"run_id": 1}, sort=[("started_at", -1)])
        if latest is None:
            raise HTTPException(status_code=404, detail="sin ejecuciones de auditoría")
        run_id = latest.get("run_id") or latest.get("_id")

    query = {"run_id": run_id}
    if type is not None:
        query["type"] = type

    result = await paginate(
        db.audit_events,
        query,
        None,
        [("created_at", -1), ("_id", -1)],
        page,
        size,
    )
    result["run_id"] = run_id
    return result
