"""工序工作台接口：按当前有效的留样关联领取复检任务并受理结果。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.services.recheck import rechecks

router = APIRouter(prefix="/api/process", tags=["工序工作台"])


class ClaimPayload(BaseModel):
    process_module: str
    process_entry_id: int
    sample_id: int
    operator: str = ""


class RecheckResultPayload(BaseModel):
    result: str
    operator: str = ""
    request_id: str = ""


@router.get("/{process_module}/{entry_id}/samples")
def list_samples(process_module: str, entry_id: int) -> dict[str, Any]:
    """工序记录上的有效留样：同编号的其他工序记录、超范围编号都不会出现。"""
    items = rechecks.available_samples(process_module, entry_id)
    return {"ok": True, "items": items}


@router.post("/rechecks/claim")
def claim(payload: ClaimPayload) -> dict[str, Any]:
    """从工序工作台领取复检任务；同一瓶样品同一时间只能被一个工序领取。"""
    task, message = rechecks.claim(
        payload.process_module, payload.process_entry_id, payload.sample_id,
        operator=payload.operator,
    )
    if task is None:
        raise HTTPException(status_code=400, detail=message)
    return {"ok": True, "message": message, "task": task}


@router.post("/rechecks/{task_id}/result")
def submit_result(task_id: int, payload: RecheckResultPayload) -> dict[str, Any]:
    """提交复检结果；已完成任务的重复提交不增加有效记录。"""
    record, message = rechecks.submit_result(
        task_id, payload.result, operator=payload.operator, request_id=payload.request_id)
    accepted = bool(record and record.get("有效"))
    return {
        "ok": record is not None,
        "accepted": accepted,
        "message": message,
        "record": record,
    }


@router.get("/rechecks")
def list_rechecks(
    sample_id: int | None = Query(default=None),
    process_module: str | None = Query(default=None),
    process_entry_id: int | None = Query(default=None),
) -> dict[str, Any]:
    """复检任务与结果查询（工序工作台与留样工作台共用）。"""
    tasks = rechecks.list_tasks(sample_id=sample_id, process_module=process_module,
                                process_entry_id=process_entry_id)
    results = rechecks.list_results(sample_id=sample_id)
    return {
        "ok": True,
        "tasks": tasks,
        "results": results,
        "valid_result_count": sum(1 for r in results if r.get("有效")),
    }
