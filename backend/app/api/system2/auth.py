"""登入、顧客註冊、取得目前使用者、登出，以及 Demo 用的快速登入（DEMO_QUICK_LOGIN 開啟才有）。"""

from fastapi import APIRouter, Request, Response, status
from sqlalchemy import select

from app.api.system2.deps import AppSettings, CurrentUser, DbSession, NotAuthenticated
from app.core.config import Settings
from app.core.passwords import hash_password, verify_password
from app.core.security import COOKIE_NAME, create_token
from app.models.system2 import User
from app.schemas.system2.domain import (
    DemoAccountOut,
    DemoLoginRequest,
    LoginRequest,
    MeOut,
    RegisterRequest,
)
from app.services.system2 import user_service
from app.services.system2.errors import NotFound

router = APIRouter(prefix="/api/auth", tags=["auth"])

# 帳號不存在時也比對一次密碼，讓「帳號不存在」和「密碼錯誤」花的時間差不多，
# 攻擊者就不能從回應速度猜出哪些帳號存在
_DUMMY_HASH = hash_password("not-a-real-password")


@router.post("/login", response_model=MeOut)
def login(
    body: LoginRequest, request: Request, response: Response, db: DbSession, settings: AppSettings
) -> User:
    request.app.state.rate_limiter.check_login(request)

    user = db.scalar(select(User).where(User.username == body.username))
    password_ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if user is None or not password_ok:
        # 不告訴對方是帳號錯還是密碼錯
        raise NotAuthenticated("帳號或密碼錯誤")

    _start_session(user, request, response, settings)
    return user


@router.post("/register", response_model=MeOut, status_code=status.HTTP_201_CREATED)
def register(
    body: RegisterRequest,
    request: Request,
    response: Response,
    db: DbSession,
    settings: AppSettings,
) -> User:
    """顧客註冊，成功直接登入。一律是顧客角色（docs/09 第 2.4 節）。"""
    request.app.state.rate_limiter.check_register(request)
    user = user_service.register_customer(db, body.username, body.name, body.password)
    _start_session(user, request, response, settings)
    return user


def _start_session(user: User, request: Request, response: Response, settings: Settings) -> None:
    """簽發 JWT 放進 httpOnly cookie。一般登入與快速登入共用。"""
    token = create_token(user.id, settings.jwt_secret, settings.jwt_expire_minutes)
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=settings.jwt_expire_minutes * 60,
        httponly=True,  # JavaScript 讀不到
        secure=settings.cookie_secure,
        samesite="lax",  # 其他網站送來的 POST 不會帶這個 cookie，擋住 CSRF
        path="/",
    )
    request.state.user_id = user.id


# ─────────────── Demo 快速登入 ───────────────
# 發表會換帳號用。沒有開 DEMO_QUICK_LOGIN 時兩個路由都回 404，看起來就像不存在；
# 前端也是靠 demo-accounts 有沒有回應來決定要不要顯示快速登入按鈕。


def _require_demo(settings: Settings) -> None:
    if not settings.demo_quick_login:
        raise NotFound("找不到這個路徑")


@router.get("/demo-accounts", response_model=list[DemoAccountOut])
def demo_accounts(db: DbSession, settings: AppSettings) -> list[User]:
    _require_demo(settings)
    # 管理者排前面，其餘依建立順序
    return list(db.scalars(select(User).order_by(User.role.desc(), User.id).limit(20)))


@router.post("/demo-login", response_model=MeOut)
def demo_login(
    body: DemoLoginRequest,
    request: Request,
    response: Response,
    db: DbSession,
    settings: AppSettings,
) -> User:
    _require_demo(settings)
    request.app.state.rate_limiter.check_login(request)
    user = db.scalar(select(User).where(User.username == body.username))
    if user is None:
        raise NotFound("沒有這個帳號")
    _start_session(user, request, response, settings)
    return user


@router.get("/me", response_model=MeOut)
def me(user: CurrentUser) -> User:
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(settings: AppSettings) -> Response:
    # 沒登入也可以呼叫，結果一樣是清掉 cookie
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(
        COOKIE_NAME,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    return response
