"""後台總覽（docs/08-dashboard-url-parsing-plan.md 第 4 節）。數字全部由 dashboard_service 計算。

待辦與營收分成兩支：切換營收月份時只重讀營收，待辦不用重算。
"""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.system2.deps import DbSession, SellerUser
from app.schemas.system2.domain import DashboardRevenueOut, DashboardTodoOut
from app.services.system2 import dashboard_service

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/todo", response_model=DashboardTodoOut)
def get_todo(user: SellerUser, db: DbSession) -> DashboardTodoOut:
    return DashboardTodoOut.model_validate(dashboard_service.get_todo(db, user))


@router.get("/revenue", response_model=DashboardRevenueOut)
def get_revenue(
    user: SellerUser,
    db: DbSession,
    month: Annotated[str | None, Query(description="YYYY-MM（臺灣時間），不填是這個月")] = None,
) -> DashboardRevenueOut:
    return DashboardRevenueOut.model_validate(dashboard_service.get_revenue(db, user, month))
