"""样品留样工作台接口：登记留样之外的节点修正、待核台账与复核结果查询。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.services.recheck import rechecks
from app.services.sample import SERVICE as sample_service

router = APIRouter(prefix="/api/sample", tags=["样品留样工作台"])


class CorrectionPayload(BaseModel):
    process_module: str
    process_entry_id: int
    operator: str = ""
    request_id: str = ""


@router.get("/pending")
def list_pending() -> dict[str, Any]:
    """待核记录：旧标签没有匹配到工序的留样。"""
    return {
        "ok": True,
        "items": sample_service.get_pending_samples(),
        "reviews": sample_service.get_pending_reviews(),
    }


@router.get("/{sample_id}/node")
def get_node(sample_id: int) -> dict[str, Any]:
    """留样当前有效节点、待核状态、更正记录与复检任务。"""
    detail = sample_service.node_detail(sample_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"留样记录 {sample_id} 不存在")
    return {"ok": True, "detail": detail}


@router.post("/{sample_id}/correct-node")
def correct_node(sample_id: int, payload: CorrectionPayload) -> dict[str, Any]:
    """品控员修正取样节点；生效后登记留样固定使用新节点。"""
    correction, message = sample_service.correct_node(
        sample_id, payload.process_module, payload.process_entry_id,
        operator=payload.operator, request_id=payload.request_id,
    )
    if correction is None:
        raise HTTPException(status_code=400, detail=message)
    return {"ok": True, "message": message, "correction": correction}


@router.get("/{sample_id}/trace")
def sample_trace(sample_id: int) -> dict[str, Any]:
    """留样工作台复核：本次更正是否生效、原复检任务受理结果与有效复检记录。"""
    trace = rechecks.sample_trace(sample_id)
    if trace is None:
        raise HTTPException(status_code=404, detail=f"留样记录 {sample_id} 不存在")
    return {"ok": True, "detail": trace}
