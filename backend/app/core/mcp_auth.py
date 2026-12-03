"""後端與 MCP Server 之間的身分通行證（System 2，工作包 C）。

為什麼需要：MCP Server 是獨立行程，只要連得到 port 就能呼叫工具。如果把 user_id 當成
工具參數，LLM 可以亂填，連到 port 的人也能假冒任何人（C11、C13）。

作法：
1. 後端從登入的 JWT 知道「目前是誰」，用 MCP_INTERNAL_SECRET 簽一張短時效的通行證。
2. 通行證放在 MCP 請求的 `_meta`（ACTOR_META_KEY），不在工具參數裡，LLM 看不到也填不了。
3. MCP Server 驗證簽章、到期時間與用途（audience），再從資料庫讀出使用者與角色。
   角色每次都從資料庫讀，和登入 API 的作法一樣（app/core/security.py）。
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from app.core.config import Settings

ACTOR_META_KEY = "cherrypick/actor"
ALGORITHM = "HS256"
AUDIENCE = "cherrypick-mcp"


class MissingSecret(RuntimeError):
    """沒有設定密鑰。各行程隨機產生的密鑰彼此對不起來，所以直接拒絕啟動。"""


@dataclass(frozen=True)
class ActorClaims:
    user_id: int
    session_id: str | None


def secret_from(settings: Settings) -> str:
    secret = settings.mcp_internal_secret or settings.jwt_secret
    if not secret:
        raise MissingSecret("請在 backend/.env 設定 MCP_INTERNAL_SECRET（或 JWT_SECRET）")
    return secret


def mint_actor_token(
    user_id: int, secret: str, ttl_seconds: int, session_id: str | None = None
) -> str:
    """後端呼叫 MCP 工具前簽發。session_id 也放這裡，驗證日誌才不用讓 LLM 填。"""
    now = datetime.now(UTC)
    payload: dict[str, object] = {
        "sub": str(user_id),
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + timedelta(seconds=ttl_seconds),
    }
    if session_id:
        payload["sid"] = session_id
    return jwt.encode(payload, secret, algorithm=ALGORITHM)


def read_actor_token(token: str, secret: str) -> ActorClaims | None:
    """驗證簽章、到期時間與用途；被竄改、過期、用途不對或格式錯誤一律回傳 None。

    指定 audience：登入用的 JWT（沒有 aud）不能直接拿來當 MCP 通行證。
    """
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            audience=AUDIENCE,
            options={"require": ["exp", "sub", "aud"]},
        )
        sid = payload.get("sid")
        return ActorClaims(user_id=int(payload["sub"]), session_id=str(sid) if sid else None)
    except (jwt.InvalidTokenError, KeyError, ValueError, TypeError):
        return None
