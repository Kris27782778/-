"""集運批次 API（docs/11-stock-batch-exception-plan.md 第 4 節）：建立、加減訂單、寄出、結算。

都是管理者在物流頁按按鈕觸發，不經過 LLM，也不做成 MCP 工具（憲法第一條第 2 款）；
pricing-mcp 的 allocate_batch_shipping 只算不寫。分攤金額由 batch_service 計算。
"""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.api.system2 import presenters
from app.api.system2.deps import DbSession, SellerUser
from app.schemas.system2.domain import (
    BatchAddIn,
    BatchAllocationOut,
    BatchCorrectIn,
    BatchCreateIn,
    BatchOut,
    BatchSettleIn,
    BatchSettlementPreviewOut,
    BatchShipIn,
)
from app.services.system2 import batch_service

router = APIRouter(prefix="/api/batches", tags=["batches"])


@router.get("", response_model=list[BatchOut])
def list_batches(user: SellerUser, db: DbSession) -> list[BatchOut]:
    return [presenters.batch(db, user, b) for b in batch_service.list_batches(db, user)]


@router.post("", response_model=BatchOut, status_code=201)
def create_batch(body: BatchCreateIn, user: SellerUser, db: DbSession) -> BatchOut:
    """勾選韓國倉已收貨／等待集運的訂單建立批次；任何一筆不能加入就整批不建（409）。"""
    batch = batch_service.create_batch(db, user, body.order_ids, body.note)
    return presenters.batch(db, user, batch)


@router.post("/{batch_id}/orders", response_model=BatchOut)
def add_orders(batch_id: int, body: BatchAddIn, user: SellerUser, db: DbSession) -> BatchOut:
    batch = batch_service.add_orders(db, user, batch_id, body.order_ids)
    return presenters.batch(db, user, batch)


@router.delete("/{batch_id}/orders/{order_id}", response_model=BatchOut)
def remove_order(batch_id: int, order_id: int, user: SellerUser, db: DbSession) -> BatchOut:
    batch = batch_service.remove_order(db, user, batch_id, order_id)
    return presenters.batch(db, user, batch)


@router.delete("/{batch_id}", status_code=204)
def delete_batch(batch_id: int, user: SellerUser, db: DbSession) -> Response:
    batch_service.delete_batch(db, user, batch_id)
    return Response(status_code=204)


@router.post("/{batch_id}/ship", response_model=BatchOut)
def ship_batch(
    batch_id: int, user: SellerUser, db: DbSession, body: BatchShipIn | None = None
) -> BatchOut:
    """批次寄出：每個品項都要有實際重量；整批改成「已寄往台灣」，任何一筆不行就整批不改。"""
    batch = batch_service.ship_batch(db, user, batch_id, body.note if body else "")
    return presenters.batch(db, user, batch)


@router.get("/{batch_id}/settlement-preview", response_model=BatchSettlementPreviewOut)
def settlement_preview(
    batch_id: int,
    user: SellerUser,
    db: DbSession,
    billed_kg: Annotated[int | None, Query(ge=1, le=10_000)] = None,
    actual_cost_krw: Annotated[int | None, Query(ge=0, le=100_000_000)] = None,
) -> BatchSettlementPreviewOut:
    """結算試算：預期帳單、和帳單的差額、每個品項分到的運費。不寫入。"""
    s = batch_service.preview_settlement(db, user, batch_id, billed_kg, actual_cost_krw)
    return BatchSettlementPreviewOut(
        total_weight_g=s.total_weight_g,
        chargeable_kg=s.chargeable_kg,
        expected_cost_krw=s.expected_cost_krw,
        billed_kg=s.billed_kg,
        actual_cost_krw=s.actual_cost_krw,
        difference_krw=s.difference_krw,
        allocations=[
            BatchAllocationOut(
                order_id=line.order_id,
                order_item_id=line.order_item_id,
                name=line.name,
                weight_g=line.weight_g,
                cost_krw=line.cost_krw,
                divisor=line.divisor,
                cost_twd=line.cost_twd,
            )
            for line in s.lines
        ],
    )


@router.post("/{batch_id}/settle", response_model=BatchOut)
def settle_batch(batch_id: int, body: BatchSettleIn, user: SellerUser, db: DbSession) -> BatchOut:
    """結算：帳單和預期不同時要勾選以帳單為準並寫原因（422）。結算後數字鎖住。"""
    batch = batch_service.settle_batch(
        db,
        user,
        batch_id,
        billed_kg=body.billed_kg,
        actual_cost_krw=body.actual_cost_krw,
        accept_difference=body.accept_difference,
        reason=body.reason,
    )
    return presenters.batch(db, user, batch)


@router.post("/{batch_id}/correct", response_model=BatchOut)
def correct_settlement(
    batch_id: int, body: BatchCorrectIn, user: SellerUser, db: DbSession
) -> BatchOut:
    """修正結算：必填原因，分攤整批重寫，舊的數字留在結算紀錄。"""
    batch = batch_service.correct_settlement(
        db,
        user,
        batch_id,
        billed_kg=body.billed_kg,
        actual_cost_krw=body.actual_cost_krw,
        reason=body.reason,
    )
    return presenters.batch(db, user, batch)
