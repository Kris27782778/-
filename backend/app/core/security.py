"""登入用的 JWT（System 2）。

JWT 只帶 user_id，角色每次都從資料庫讀，管理者改了某人的角色會立刻生效。
token 放在 httpOnly cookie，瀏覽器的 JavaScript 讀不到，被 XSS 攻擊時不會被偷走。
"""

from datetime import UTC, datetime, timedelta

import jwt

ALGORITHM = "HS256"
COOKIE_NAME = "cp_session"


def create_token(user_id: int, secret: str, expire_minutes: int) -> str:
    now = datetime.now(UTC)
    payload = {"sub": str(user_id), "iat": now, "exp": now + timedelta(minutes=expire_minutes)}
    return jwt.encode(payload, secret, algorithm=ALGORITHM)


def read_user_id(token: str, secret: str) -> int | None:
    """驗證簽章與到期時間，回傳 user_id；被竄改、過期或格式不對一律回傳 None。"""
    try:
        # 指定 algorithms，避免攻擊者把 header 改成 none 之類的演算法
        payload = jwt.decode(token, secret, algorithms=[ALGORITHM], options={"require": ["exp"]})
        return int(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, ValueError):
        return None
