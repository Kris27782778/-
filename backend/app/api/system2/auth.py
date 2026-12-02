"""登入、取得目前使用者、登出。"""

from fastapi import APIRouter, Request, Response, status
from sqlalchemy import select

from app.api.system2.deps import AppSettings, CurrentUser, DbSession, NotAuthenticated
from app.core.passwords import hash_password, verify_password
from app.core.security import COOKIE_NAME, create_token
from app.models.system2 import User
from app.schemas.system2.domain import LoginRequest, MeOut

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
