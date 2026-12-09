"""驗證日誌：`GET /api/audit-logs`，只給管理者。

資料來源是 Audit Agent 寫入的 audit_logs（每則 AI 回覆的每一項檢查一筆），這裡只讀不寫。
是 Demo 展示 System 2 攔下什麼、以及報告 Verification Log 的來源（憲法第六條）。
"""

from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.system2.deps import DbSession, SellerUser
from app.models.system2 import AuditLog
from app.schemas.system2.domain import AuditLogOut

router = APIRouter(prefix="/api/audit-logs", tags=["audit-logs"])


def _out(log: AuditLog) -> AuditLogOut:
    detail = log.detail or {}
    reason = detail.get("detail") if not log.passed else None
    return AuditLogOut(
        id=log.id,
        session_id=log.session_id,
        agent=log.agent,
        check_type=log.check_type,
        passed=log.passed,
        original_output=log.original_output,
        corrected_output=log.corrected_output,
        action_taken=log.action_taken,
        reason=reason if isinstance(reason, str) and reason else None,
        model=log.model,
        created_at=log.created_at,
    )


@router.get("", response_model=list[AuditLogOut])
def list_audit_logs(
    _: SellerUser,
    db: DbSession,
    blocked: Annotated[bool, Query(description="true：只列出沒通過的檢查")] = False,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[AuditLogOut]:
    """新的在前。顧客呼叫回 403（SellerUser 檢查）。"""
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if blocked:
        stmt = stmt.where(AuditLog.passed.is_(False))
    return [_out(log) for log in db.scalars(stmt)]
