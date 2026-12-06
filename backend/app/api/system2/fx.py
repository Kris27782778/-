"""採購除數：管理者每天確認一次，沒確認不能接單（商業規則：報價一律使用當日確認的除數）。"""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.system2.deps import DbSession, SellerUser
from app.models.system2 import FxDivisor
from app.schemas.system2.domain import FxDivisorConfirm, FxDivisorOut, FxDivisorStatus
from app.services.system2 import fx_service

router = APIRouter(prefix="/api/fx", tags=["fx"])


@router.get("/divisor", response_model=FxDivisorStatus)
def divisor_status(_user: SellerUser, db: DbSession) -> FxDivisorStatus:
    """後台置頂提醒用：今天確認過了沒。除數屬於內部成本，只給管理者（C5）。"""
    latest = fx_service.get_latest_divisor(db)
    return FxDivisorStatus(
        latest=FxDivisorOut.model_validate(latest) if latest else None,
        confirmed_today=latest is not None and fx_service.is_confirmed_today(latest),
    )


@router.post("/divisor", response_model=FxDivisorOut, status_code=201)
def confirm_divisor(body: FxDivisorConfirm, user: SellerUser, db: DbSession) -> FxDivisor:
    return fx_service.confirm_divisor(db, user, body.value, body.source, body.source_rate)


@router.get("/divisor/history", response_model=list[FxDivisorOut])
def divisor_history(
    user: SellerUser,
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 30,
) -> list[FxDivisor]:
    """除數的確認紀錄：誰、什麼時候、用什麼來源確認了多少。"""
    return fx_service.list_divisors(db, user, limit)
