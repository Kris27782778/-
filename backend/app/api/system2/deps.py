"""System 2 路由共用的依賴：資料庫、目前登入的使用者、角色檢查。

用法：
    def list_orders(user: SellerUser, db: DbSession): ...

FastAPI 會先執行這些依賴，沒登入回 401、角色不對回 403，路由函式本身不用再判斷。
user_id 與角色一律從 JWT 與資料庫取得，請求內容裡不會有（憲法第三條第 1 款）。
"""

from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import COOKIE_NAME, read_user_id
from app.db_system2 import get_db
from app.models.system2 import User
from app.schemas.system2.enums import Role
from app.services.system2.errors import BusinessError, PermissionDenied


class NotAuthenticated(BusinessError):
    """沒登入、登入過期或 token 無效。"""

    http_status = 401
    code = "not_authenticated"


def get_settings_from_app(request: Request) -> Settings:
    return request.app.state.settings


DbSession = Annotated[Session, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings_from_app)]


def get_current_user(request: Request, db: DbSession, settings: AppSettings) -> User:
    token = request.cookies.get(COOKIE_NAME)
    user_id = read_user_id(token, settings.jwt_secret) if token else None
    user = db.get(User, user_id) if user_id is not None else None
    if user is None:
        raise NotAuthenticated("請先登入")
    # 給請求紀錄用，記錄是誰發出的請求
    request.state.user_id = user.id
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_seller(user: CurrentUser) -> User:
    """管理者專用的 API 先在這裡擋一次；services 裡的權限檢查是第二道。"""
    if user.role != Role.SELLER:
        raise PermissionDenied("這個操作只有管理者可以執行")
    return user


SellerUser = Annotated[User, Depends(require_seller)]
