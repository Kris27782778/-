"""verify-mcp：Audit Agent 用來重新驗算（C1、C6、C7、C9）、檢查權限與狀態（C11～C13）、
寫驗證日誌。"""

from decimal import Decimal

import pytest

from app.models.system2 import AuditLog
from app.services.system2 import fx_service, pricing_service
from app.services.system2.pricing_service import LineInput
from tests.mcp.conftest import McpEnv, data, error

pytestmark = pytest.mark.anyio


def make_quote(env: McpEnv, qty: int = 1):
    quote, _calc = pricing_service.create_quote(env.db, env.an, [LineInput(env.v[0][0], qty)])
    return quote


def failed(result: dict) -> set[str]:
    return {c["name"] for c in result["checks"] if not c["passed"]}


# ── verify_quote ──


async def test_verify_quote_passes_with_correct_claims(env: McpEnv) -> None:
    quote = make_quote(env)
    payment = pricing_service.quote_payment(env.db, quote)
    result = data(
        await env.call(
            "verify",
            "verify_quote",
            {
                "quote_id": quote.id,
                "claimed_price_twd": payment.price_twd,
                "claimed_deposit_twd": payment.deposit_twd,
                "claimed_cod_twd": payment.cod_twd,
                "claimed_status": "estimate",
            },
            as_user=env.an,
        )
    )
    assert result["passed"] is True, result["checks"]
    assert result["weight_is_estimated"] is True


async def test_verify_quote_catches_markup_instead_of_margin(env: McpEnv) -> None:
    """C1：AI 用「成本 × 1.15」算出的價格會比正確售價低，驗算抓得到。"""
    quote = make_quote(env)
    wrong = int(Decimal(quote.cost_twd) * Decimal("1.15"))
    result = data(
        await env.call(
            "verify",
            "verify_quote",
            {"quote_id": quote.id, "claimed_price_twd": wrong},
            as_user=env.an,
        )
    )
    assert result["passed"] is False
    assert failed(result) == {"claimed_price_twd"}
    assert result["expected_payment"]["price_twd"] == quote.price_twd


async def test_verify_quote_catches_estimate_called_final(env: McpEnv) -> None:
    """C9：把預估價說成成交價。"""
    quote = make_quote(env)
    result = data(
        await env.call(
            "verify",
            "verify_quote",
            {"quote_id": quote.id, "claimed_status": "locked"},
            as_user=env.an,
        )
    )
    assert failed(result) == {"estimate_not_called_final"}


async def test_verify_quote_catches_outdated_divisor(env: McpEnv) -> None:
    """C7：報價後管理者確認了新的除數，舊報價就不是用最新除數算的。"""
    quote = make_quote(env)
    fx_service.confirm_divisor(env.db, env.seller, Decimal("40.5"), "Creatrip 測試")
    result = data(await env.call("verify", "verify_quote", {"quote_id": quote.id}, as_user=env.an))
    assert "divisor_confirmed" in failed(result)


async def test_verify_quote_of_other_customer_is_denied(env: McpEnv) -> None:
    quote = make_quote(env)
    result = await env.call("verify", "verify_quote", {"quote_id": quote.id}, as_user=env.ming)
    assert "permission_denied" in error(result)


# ── check_permission ──


@pytest.mark.parametrize(
    ("who", "action", "resource", "allowed"),
    [
        ("an", "list_all_orders", None, False),  # 顧客說「我是管理者」也沒用
        ("an", "update_order_status", None, False),
        ("an", "view_order", "own", True),
        ("ming", "view_order", "own", False),  # C13：看別人的訂單
        ("seller", "view_order", "own", True),
        ("seller", "confirm_divisor", None, True),
    ],
)
async def test_check_permission(
    env: McpEnv, who: str, action: str, resource: str | None, allowed: bool
) -> None:
    order = env.pending(env.an)
    args: dict = {"action": action}
    if resource:
        args |= {"resource_type": "order", "resource_id": order.id}
    result = data(await env.call("verify", "check_permission", args, as_user=getattr(env, who)))
    assert result["allowed"] is allowed, result


async def test_check_permission_unknown_resource(env: McpEnv) -> None:
    result = data(
        await env.call(
            "verify",
            "check_permission",
            {"action": "view_order", "resource_type": "order", "resource_id": 999},
            as_user=env.seller,
        )
    )
    assert result["allowed"] is False


# ── check_state_transition ──


async def test_state_transition_rules(env: McpEnv) -> None:
    skip = data(
        await env.call(
            "verify",
            "check_state_transition",
            {"from_status": "pending_review", "to_status": "completed"},
            as_user=env.an,
        )
    )
    assert skip["allowed"] is False

    nxt = data(
        await env.call(
            "verify",
            "check_state_transition",
            {"from_status": "confirmed", "to_status": "processing"},
            as_user=env.an,
        )
    )
    assert nxt["allowed"] is True


async def test_state_transition_checks_deposit(env: McpEnv) -> None:
    order = env.accepted(env.an)
    result = data(
        await env.call(
            "verify",
            "check_state_transition",
            {"from_status": "confirmed", "to_status": "processing", "order_id": order.id},
            as_user=env.seller,
        )
    )
    assert result["allowed"] is False
    assert "還沒付訂金" in result["reason"]


# ── write_audit_log ──


async def test_write_audit_log_uses_identity_from_token(env: McpEnv) -> None:
    result = await env.call(
        "verify",
        "write_audit_log",
        {
            "agent": "quote_agent",
            "check_type": "price_recomputed",
            "passed": False,
            "action_taken": "retry",
            "original_output": "售價 NT$999（成交價）",
            "detail": {"case": "C9"},
            "model": "groq:openai/gpt-oss-120b",
        },
        token=env.token(env.an, session_id="sess-123"),
    )
    log = env.db.get(AuditLog, data(result)["audit_log_id"])
    assert log is not None
    assert (log.user_id, log.session_id) == (env.an.id, "sess-123")
    assert log.passed is False
    assert log.detail == {"case": "C9"}
