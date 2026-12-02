"""案例复核回执接口：批量复核、原回执重试、逐条结果、建议送审与次数对比。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query
from pydantic import BaseModel, Field

from app.services.judgment_registry import demo_batch
from app.services.knowledge_review import knowledge_review_service

router = APIRouter(prefix="/api/knowledge/review", tags=["案例复核"])


class ReviewBatchPayload(BaseModel):
    batch_id: str | None = None
    receipt_id: str | None = None
    submitted_by: str | None = None
    cases: list[dict[str, Any]] = Field(default_factory=list)


class SubmitSuggestionPayload(BaseModel):
    point_ids: list[str] = Field(default_factory=list)


@router.get("")
def list_receipts(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> dict[str, Any]:
    items, total = knowledge_review_service.list_receipts(page=page, size=size)
    return {"items": items, "total": total, "page": page, "size": size}


@router.get("/demo")
def demo() -> dict[str, Any]:
    """示例批次：三条案例、两条同裁判转录、一条相反结论、A02 附件不可读。"""
    return demo_batch()


@router.post("/batches")
def submit_batch(payload: ReviewBatchPayload) -> dict[str, Any]:
    return knowledge_review_service.submit_batch(payload.model_dump())


@router.get("/{receipt_id}")
def get_receipt(receipt_id: str) -> dict[str, Any]:
    receipt = knowledge_review_service.get_receipt(receipt_id)
    if receipt is None:
        raise HTTPException(status_code=404, detail=f"复核回执 {receipt_id} 不存在")
    return receipt


@router.post("/{receipt_id}/retry")
def retry_receipt(receipt_id: str, payload: ReviewBatchPayload) -> dict[str, Any]:
    data = payload.model_dump()
    data["receipt_id"] = receipt_id
    return knowledge_review_service.retry_batch(receipt_id, data)


@router.get("/{receipt_id}/attempts")
def compare_attempts(receipt_id: str) -> dict[str, Any]:
    result = knowledge_review_service.compare_attempts(receipt_id)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result.get("message"))
    return result


@router.post("/{receipt_id}/suggestions/{suggestion_id}/submit")
def submit_suggestion(
    receipt_id: str,
    suggestion_id: int,
    payload: SubmitSuggestionPayload = Body(default_factory=SubmitSuggestionPayload),
) -> dict[str, Any]:
    suggestion = knowledge_review_service.get_receipt(receipt_id)
    if suggestion is None:
        raise HTTPException(status_code=404, detail=f"复核回执 {receipt_id} 不存在")
    return knowledge_review_service.submit_suggestion(suggestion_id, payload.point_ids)
