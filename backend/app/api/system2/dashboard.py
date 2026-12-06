"""後台總覽（docs/08-dashboard-url-parsing-plan.md 第 4 節）。數字全部由 dashboard_service 計算。"""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.system2.deps import DbSession, SellerUser
from app.schemas.system2.domain import DashboardOut
from app.services.system2 import dashboard_service

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("", response_model=DashboardOut)
def get_dashboard(
    user: SellerUser,
    db: DbSession,
    month: Annotated[str | None, Query(description="YYYY-MM（臺灣時間），不填是這個月")] = None,
) -> DashboardOut:
    return DashboardOut.model_validate(dashboard_service.get_dashboard(db, user, month))
