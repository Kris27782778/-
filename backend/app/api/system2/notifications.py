"""站內通知。內容由 notification_service 的範本產生，不經過 LLM。"""

from fastapi import APIRouter

from app.api.system2.deps import CurrentUser, DbSession
from app.models.system2 import Notification
from app.schemas.system2.domain import NotificationList, NotificationOut
from app.services.system2 import notification_service

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("/me", response_model=NotificationList)
def my_notifications(
    user: CurrentUser, db: DbSession, unread_only: bool = False
) -> NotificationList:
    items = notification_service.list_my_notifications(db, user, unread_only=unread_only)
    return NotificationList(
        unread_count=notification_service.unread_count(db, user),
        items=[NotificationOut.model_validate(n) for n in items],
    )


@router.post("/{notification_id}/read", response_model=NotificationOut)
def mark_read(notification_id: int, user: CurrentUser, db: DbSession) -> Notification:
    # 別人的通知回 403（notification_service 檢查擁有者）
    return notification_service.mark_read(db, user, notification_id)
