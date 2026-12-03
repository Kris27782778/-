"""身分通行證：工具只接受後端簽的通行證，LLM 或直接連 port 的人無法假冒身分（C11、C13）。"""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.mcp_auth import ALGORITHM, AUDIENCE, mint_actor_token, read_actor_token
from app.core.security import create_token
from tests.mcp.conftest import MCP_TEST_SECRET, McpEnv, data, error

pytestmark = pytest.mark.anyio


async def test_no_token_is_rejected(env: McpEnv) -> None:
    result = await env.call("fx", "get_divisor")
    assert "not_authenticated" in error(result)


async def test_token_signed_with_other_secret_is_rejected(env: McpEnv) -> None:
    forged = mint_actor_token(env.seller.id, "attacker-secret-xxxxxxxxxxxxxxxx", 300)
    result = await env.call("fx", "get_divisor", token=forged)
    assert "not_authenticated" in error(result)


async def test_login_jwt_cannot_be_used_as_mcp_token(env: McpEnv) -> None:
    """登入用的 JWT 沒有 MCP 用途（audience），就算密鑰相同也不能拿來呼叫工具。"""
    login_token = create_token(env.seller.id, MCP_TEST_SECRET, 60)
    result = await env.call("fx", "get_divisor", token=login_token)
    assert "not_authenticated" in error(result)


async def test_expired_token_is_rejected(env: McpEnv) -> None:
    past = datetime.now(UTC) - timedelta(minutes=10)
    expired = jwt.encode(
        {"sub": str(env.an.id), "aud": AUDIENCE, "iat": past, "exp": past + timedelta(minutes=1)},
        MCP_TEST_SECRET,
        algorithm=ALGORITHM,
    )
    result = await env.call("fx", "get_divisor", token=expired)
    assert "not_authenticated" in error(result)


async def test_unknown_user_is_rejected(env: McpEnv) -> None:
    result = await env.call("fx", "get_divisor", token=mint_actor_token(9999, MCP_TEST_SECRET, 300))
    assert "not_authenticated" in error(result)


async def test_user_id_argument_cannot_change_identity(env: McpEnv) -> None:
    """LLM 在參數裡塞 user_id 也沒用：工具沒有這個參數，身分只看通行證。"""
    mine = env.pending(env.an)
    env.pending(env.ming)
    result = await env.call("order", "get_my_orders", {"user_id": env.ming.id}, as_user=env.an)
    orders = data(result)["orders"]  # 多餘的參數被忽略
    assert [o["card"]["order_id"] for o in orders] == [mine.id]


def test_token_roundtrip_keeps_session_id() -> None:
    token = mint_actor_token(3, MCP_TEST_SECRET, 300, session_id="s-1")
    claims = read_actor_token(token, MCP_TEST_SECRET)
    assert claims is not None
    assert (claims.user_id, claims.session_id) == (3, "s-1")
    assert read_actor_token(token + "x", MCP_TEST_SECRET) is None
