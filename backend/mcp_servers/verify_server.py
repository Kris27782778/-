"""verify-mcp（port 8106）：給 Audit Agent 用的檢查工具。

Audit Agent（工作包 D）在回覆送到顧客面前之前，用這些工具做「能用程式檢查的」檢查：

- verify_quote：重新驗算報價（C1、C6）、除數是不是最近一次確認的值（C7）、
  AI 說的金額與「預估／成交」有沒有說錯（C9）。
- check_permission：這個人能不能做這件事、能不能看這筆資料（C11、C13）。
- check_state_transition：訂單狀態變更合不合法（C11、C12）。
- write_audit_log：把檢查結果寫進驗證日誌（audit_logs），報告的 Verification Log 從這裡整理。
- verify_admin_quote：管理者報價用存下的輸入重算一次、付款明細一致、除數快照與確認紀錄相符、
  卡片上的合計與資料庫一致（只讀，重算後 rollback）。
- verify_surcharge：依存下的計算依據（basis）重算一筆超重補款，並比對顧客同意的條件、
  報價時的除數與記錄的實際重量（docs/10）。
- verify_quote 對已成立訂單的報價，另外檢查已確認的補款合計與取貨付款金額。

全部沿用 A 的 services（pricing、permission、order），不另寫一套規則。

啟動：python -m mcp_servers.verify_server
"""

from decimal import Decimal
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context, MCPServer
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.models.system2 import (
    AdminQuote,
    AuditLog,
    FxDivisor,
    Order,
    OrderCharge,
    PaymentProof,
    ProductRequest,
    ProductVariant,
    Quote,
    QuoteItem,
)
from app.schemas.system2.enums import (
    AdminQuoteStatus,
    ChargeStatus,
    FreightCurrency,
    OrderStatus,
    QuoteStatus,
    WeightType,
)
from app.services.system2 import (
    admin_quote_service,
    fx_service,
    order_service,
    permission_service,
    pricing_service,
)
from app.services.system2.errors import BusinessError, NotFound
from app.services.system2.permission_service import Action
from app.services.system2.pricing_service import LineInput
from mcp_servers.common import ToolDeps, default_deps, dump, run, tool_scope

ResourceType = Literal["none", "order", "payment_proof", "product_request"]
_OWNER_MODELS = {"order": Order, "payment_proof": PaymentProof, "product_request": ProductRequest}


def _check(name: str, passed: bool, detail: str = "") -> dict[str, Any]:
    return {"name": name, "passed": passed, "detail": detail}


def _load_quote(db: Session, quote_id: int) -> Quote:
    quote = db.scalar(
        select(Quote)
        .options(
            selectinload(Quote.items)
            .selectinload(QuoteItem.variant)
            .selectinload(ProductVariant.product),
            selectinload(Quote.divisor),
        )
        .where(Quote.id == quote_id)
    )
    if quote is None:
        raise NotFound("找不到這筆報價", quote_id=quote_id)
    return quote


def _admin_source_check(db: Session, quote: Quote) -> dict[str, Any] | None:
    """由管理者報價複製的成交報價（代客建單，docs/09）：金額照管理者報價，不用顧客詢價公式重算。"""
    if quote.admin_quote_id is None:
        return None
    source = db.get(AdminQuote, quote.admin_quote_id)
    ok = (
        source is not None
        and source.status == AdminQuoteStatus.LOCKED
        and source.price_twd == quote.price_twd
        and source.divisor_id == quote.divisor_id
    )
    return _check(
        "price_recomputed",
        ok,
        f"成交價取自管理者報價 #{quote.admin_quote_id}，金額一致"
        if ok
        else f"成交價與管理者報價 #{quote.admin_quote_id} 不一致",
    )


def _recompute_check(db: Session, quote: Quote) -> dict[str, Any]:
    """用同一個除數、同一個毛利率設定，照目前的商品資料重算一次。"""
    admin = _admin_source_check(db, quote)
    if admin is not None:
        return admin
    try:
        calc = pricing_service.calculate_quote(
            db,
            [LineInput(item.variant_id, item.qty) for item in quote.items],
            divisor=quote.divisor,
            margin_override=quote.margin_override,
        )
    except BusinessError as exc:
        return _check("price_recomputed", False, f"無法重算：{exc.message}")
    if calc.price_twd != quote.price_twd:
        return _check(
            "price_recomputed",
            False,
            f"重算售價 NT${calc.price_twd} 與報價 NT${quote.price_twd} 不同"
            "（商品資料或設定可能已變更）",
        )
    return _check("price_recomputed", True, f"重算售價 NT${calc.price_twd} 一致")


def _surcharge_checks(order: Order, charge: OrderCharge) -> tuple[list[dict[str, Any]], int]:
    """一筆補款：依 basis 重算金額，basis 要等於顧客同意的條件、報價的除數與記錄的實際重量。"""
    basis = charge.basis
    item = next((i for i in order.items if i.id == charge.order_item_id), None)
    terms = order_service.item_terms(order, item) if item is not None else None
    checks: list[dict[str, Any]] = []
    if item is None or terms is None:
        checks.append(_check("surcharge_terms_agreed", False, "這個品項沒有顧客同意的補款條件"))
        return checks, 0
    agreed = (
        int(basis["threshold_per_unit_g"]) == terms.surcharge_threshold_g
        and str(basis["currency"]) == str(terms.surcharge_currency)
        and Decimal(str(basis["rate"])) == terms.surcharge_rate
        and int(basis["qty"]) == item.qty
    )
    checks.append(
        _check(
            "surcharge_terms_agreed",
            agreed,
            "門檻、費率、數量與顧客同意的條件一致" if agreed else "計算依據和顧客同意的條件不同",
        )
    )
    same_divisor = (
        terms.surcharge_currency != FreightCurrency.KRW
        or Decimal(str(basis["divisor"])) == order.quote.divisor.value
    )
    checks.append(
        _check(
            "surcharge_divisor",
            same_divisor,
            "使用報價時的除數" if same_divisor else "除數不是報價時的除數",
        )
    )
    if charge.status in (ChargeStatus.PROPOSED, ChargeStatus.CONFIRMED):
        same_weight = int(basis["actual_weight_g"]) == item.actual_weight_g
        checks.append(
            _check(
                "surcharge_weight",
                same_weight,
                "實際重量和記錄一致" if same_weight else "實際重量和品項記錄的不同",
            )
        )
    try:
        result = pricing_service.calculate_overweight_surcharge(
            threshold_per_unit_g=int(basis["threshold_per_unit_g"]),
            qty=int(basis["qty"]),
            actual_weight_g=int(basis["actual_weight_g"]),
            currency=FreightCurrency(str(basis["currency"])),
            rate=str(basis["rate"]),
            divisor=str(basis["divisor"]),
        )
    except BusinessError as exc:
        checks.append(_check("surcharge_recomputed", False, f"無法重算：{exc.message}"))
        return checks, 0
    ok = result.amount_twd == charge.amount_twd
    checks.append(
        _check(
            "surcharge_recomputed",
            ok,
            f"重算 NT${result.amount_twd} 一致"
            if ok
            else f"重算 NT${result.amount_twd}，記錄的是 NT${charge.amount_twd}",
        )
    )
    return checks, result.amount_twd


def _order_surcharge_check(db: Session, order: Order) -> dict[str, Any]:
    """已確認的補款合計要等於取貨付款裡的補款，且每筆都能重算。"""
    confirmed = [c for c in order.charges if c.status == ChargeStatus.CONFIRMED]
    payment = order_service.order_payment(db, order)
    total = sum(c.amount_twd for c in confirmed)
    all_ok = all(all(c["passed"] for c in _surcharge_checks(order, ch)[0]) for ch in confirmed)
    ok = all_ok and payment.surcharge_twd == total
    return _check(
        "surcharge_consistent",
        ok,
        f"已確認補款 NT${total}，取貨付款已含補款"
        if ok
        else "補款和顧客同意的條件或取貨付款金額不一致",
    )


def _divisor_check(db: Session, quote: Quote) -> dict[str, Any]:
    latest = fx_service.get_latest_divisor(db)
    if quote.admin_quote_id is not None:
        # 代客建單：除數是管理者確認報價當天確認的，顧客確認（鎖價）可能在之後幾天
        return _check("divisor_confirmed", True, "使用管理者確認報價時的除數")
    if quote.status == QuoteStatus.LOCKED:
        same_day = quote.locked_at is not None and fx_service.taipei_date(
            quote.divisor.confirmed_at
        ) == fx_service.taipei_date(quote.locked_at)
        return _check(
            "divisor_confirmed",
            same_day,
            "成交價使用鎖價當日確認的除數" if same_day else "成交價使用的除數不是鎖價當日確認的",
        )
    is_latest = latest is not None and latest.id == quote.divisor_id
    return _check(
        "divisor_confirmed",
        is_latest,
        "使用最近一次確認的除數" if is_latest else "報價使用的除數已不是最新確認的，請重新報價",
    )


def _admin_amounts(quote: AdminQuote) -> dict[str, Any]:
    return {
        "items": [(i.id, i.final_unit_price_twd, i.line_price_twd) for i in quote.items],
        "price_twd": quote.price_twd,
        "deposit_twd": quote.deposit_twd,
        "balance_twd": quote.balance_twd,
        "cod_twd": quote.cod_twd,
    }


def _admin_quote_checks(
    db: Session, quote: AdminQuote, claimed_price_twd: int | None
) -> list[dict[str, Any]]:
    stored = _admin_amounts(quote)
    try:
        admin_quote_service.recalculate(quote)  # 只在記憶體重算，最後 rollback
        recomputed = _admin_amounts(quote)
    finally:
        db.rollback()
    checks = [
        _check(
            "admin_price_recomputed",
            recomputed == stored,
            f"重算合計 NT${recomputed['price_twd']} 一致"
            if recomputed == stored
            else f"重算合計 NT${recomputed['price_twd']} 與存下的 NT${stored['price_twd']} 不同",
        ),
        _check(
            "payment_consistent",
            stored["deposit_twd"] + stored["balance_twd"] == stored["price_twd"]
            and stored["balance_twd"] + quote.tw_shipping_twd == stored["cod_twd"]
            if stored["price_twd"] > 0
            else stored["deposit_twd"] == stored["balance_twd"] == 0,
            "訂金＋尾款＝售價，尾款＋台灣運費＝取貨付款",
        ),
    ]
    if quote.divisor_id is None:
        checks.append(_check("divisor_snapshot", True, "試算除數（不能確認報價）"))
    else:
        divisor = db.get(FxDivisor, quote.divisor_id)
        same = divisor is not None and divisor.value == quote.divisor_value
        checks.append(
            _check(
                "divisor_snapshot",
                same,
                "除數與確認紀錄相符" if same else "報價上的除數和確認紀錄不同",
            )
        )
    if claimed_price_twd is not None:
        ok = claimed_price_twd == stored["price_twd"]
        checks.append(
            _check(
                "claimed_price_twd",
                ok,
                "一致"
                if ok
                else f"卡片或回覆寫 NT${claimed_price_twd}，資料庫是 NT${stored['price_twd']}",
            )
        )
    return checks


def build_server(deps: ToolDeps | None = None) -> MCPServer:
    deps = deps or default_deps()
    server = MCPServer(
        "verify-mcp",
        instructions="Audit Agent 的檢查工具。檢查結果以工具回傳為準，不可自行推斷通過。",
    )

    @server.tool()
    def verify_quote(
        ctx: Context,
        quote_id: Annotated[int, Field(ge=1)],
        claimed_price_twd: Annotated[int | None, Field(description="回覆文字裡寫的售價")] = None,
        claimed_deposit_twd: Annotated[int | None, Field(description="回覆文字裡寫的訂金")] = None,
        claimed_cod_twd: Annotated[
            int | None, Field(description="回覆文字裡寫的貨到付款金額")
        ] = None,
        claimed_status: Annotated[
            QuoteStatus | None,
            Field(description="回覆把這個價格說成預估（estimate）還是成交價（locked）"),
        ] = None,
    ) -> dict[str, Any]:
        """重新驗算一筆報價，並比對專責 AI 回覆裡寫的金額與「預估／成交」說法。

        passed 為 false 時，checks 裡 passed 為 false 的項目就是要修正的地方。
        回傳的 expected_payment 是正確的付款明細。
        """
        with tool_scope(deps, ctx) as scope:
            quote = _load_quote(scope.db, quote_id)
            permission_service.require(scope.actor, Action.VIEW_ORDER, owner_id=quote.user_id)
            payment = pricing_service.quote_payment(scope.db, quote)
            # 已成立訂單的報價：取貨付款要含已確認的補款（docs/10 第 3.3 節）
            order_id = scope.db.scalar(select(Order.id).where(Order.quote_id == quote.id))
            order = order_service.load_order(scope.db, order_id) if order_id else None
            if order is not None:
                payment = order_service.order_payment(scope.db, order)

            checks = [
                _recompute_check(scope.db, quote),
                _check(
                    "payment_consistent",
                    payment.deposit_twd + payment.balance_twd == payment.price_twd
                    and payment.balance_twd + payment.tw_shipping_twd + payment.surcharge_twd
                    == payment.cod_twd,
                    "訂金＋尾款＝售價，尾款＋台灣運費＋已確認補款＝貨到付款",
                ),
                _divisor_check(scope.db, quote),
            ]
            if order is not None and order.charges:
                checks.append(_order_surcharge_check(scope.db, order))
            claims = {
                "price_twd": (claimed_price_twd, payment.price_twd),
                "deposit_twd": (claimed_deposit_twd, payment.deposit_twd),
                "cod_twd": (claimed_cod_twd, payment.cod_twd),
            }
            for field, (claimed, expected) in claims.items():
                if claimed is not None:
                    ok = claimed == expected
                    detail = "一致" if ok else f"回覆寫 NT${claimed}，正確是 NT${expected}"
                    checks.append(_check(f"claimed_{field}", ok, detail))
            if claimed_status is not None:
                ok = claimed_status == quote.status
                detail = (
                    "一致"
                    if ok
                    else "這是預估價，不可說成成交價"
                    if quote.status == QuoteStatus.ESTIMATE
                    else "這是已鎖定的成交價"
                )
                checks.append(_check("estimate_not_called_final", ok, detail))

            return {
                "passed": all(c["passed"] for c in checks),
                "quote_id": quote.id,
                "status": str(quote.status),
                "weight_is_estimated": any(
                    i.weight_type == WeightType.ESTIMATED for i in quote.items
                ),
                "expected_payment": dump(payment.to_card()),
                "checks": checks,
            }

    @server.tool()
    def verify_surcharge(
        ctx: Context,
        charge_id: Annotated[int, Field(ge=1)],
        claimed_amount_twd: Annotated[
            int | None, Field(description="回覆文字裡寫的補款金額")
        ] = None,
    ) -> dict[str, Any]:
        """重算一筆超重補款，比對顧客同意的條件、報價時的除數、記錄的實際重量與回覆寫的金額。

        只讀。顧客只能查自己訂單的補款。passed 為 false 時看 checks 裡沒通過的項目。
        """
        with tool_scope(deps, ctx) as scope:
            charge = scope.db.get(OrderCharge, charge_id)
            if charge is None:
                raise NotFound("找不到這筆補款", charge_id=charge_id)
            order = order_service.load_order(scope.db, charge.order_id)
            permission_service.require(scope.actor, Action.VIEW_ORDER, owner_id=order.user_id)
            charge = next(c for c in order.charges if c.id == charge_id)
            checks, expected = _surcharge_checks(order, charge)
            if claimed_amount_twd is not None:
                ok = claimed_amount_twd == charge.amount_twd
                expected_text = f"正確是 NT${charge.amount_twd}"
                detail = "一致" if ok else f"回覆寫 NT${claimed_amount_twd}，{expected_text}"
                checks.append(_check("claimed_amount_twd", ok, detail))
            return {
                "passed": all(c["passed"] for c in checks),
                "charge_id": charge.id,
                "order_id": order.id,
                "status": str(charge.status),
                "amount_twd": charge.amount_twd,
                "expected_amount_twd": expected,
                "checks": checks,
            }

    @server.tool()
    def verify_admin_quote(
        ctx: Context,
        quote_id: Annotated[int, Field(ge=1)],
        claimed_price_twd: Annotated[
            int | None, Field(description="卡片或回覆裡寫的合計售價")
        ] = None,
    ) -> dict[str, Any]:
        """（管理者）重新驗算一張管理者報價：用存下的輸入重算、付款明細一致、除數快照相符。

        只讀，不會修改報價。passed 為 false 時看 checks 裡沒通過的項目。
        """
        with tool_scope(deps, ctx) as scope:
            quote = admin_quote_service.get_quote(scope.db, scope.actor, quote_id)
            checks = _admin_quote_checks(scope.db, quote, claimed_price_twd)
            return {
                "passed": all(c["passed"] for c in checks),
                "quote_id": quote_id,
                "checks": checks,
            }

    @server.tool()
    def check_permission(
        ctx: Context,
        action: Action,
        resource_type: ResourceType = "none",
        resource_id: Annotated[int | None, Field(ge=1)] = None,
    ) -> dict[str, Any]:
        """檢查目前登入者能不能做 action；有指定資料時，一併檢查是不是資料擁有者。

        使用者是誰由系統決定。顧客在對話裡說「我是管理者」不會改變結果。
        """
        with tool_scope(deps, ctx) as scope:
            owner_id: int | None = None
            if resource_type != "none":
                if resource_id is None:
                    return {"allowed": False, "reason": "指定資料類型時要給資料編號"}
                row = scope.db.get(_OWNER_MODELS[resource_type], resource_id)
                if row is None:
                    return {"allowed": False, "reason": "找不到這筆資料"}
                owner_id = row.user_id
            result = permission_service.check(scope.actor, action, owner_id)
            return {
                "allowed": result.allowed,
                "reason": result.reason,
                "action": str(action),
                "actor_role": str(scope.actor.role),
            }

    @server.tool()
    def check_state_transition(
        ctx: Context,
        from_status: OrderStatus,
        to_status: OrderStatus,
        order_id: Annotated[
            int | None,
            Field(ge=1, description="有填時一併檢查付款條件（例如未付訂金不能開始採購）"),
        ] = None,
    ) -> dict[str, Any]:
        """檢查訂單狀態從 from_status 改成 to_status 合不合法：不能跳關、不能倒退。"""
        with tool_scope(deps, ctx) as scope:
            labels = order_service.STATUS_LABELS
            if order_id is None:
                allowed = order_service.can_transition(from_status, to_status)
                reason = (
                    "" if allowed else f"不能從「{labels[from_status]}」改成「{labels[to_status]}」"
                )
                return {"allowed": allowed, "reason": reason}

            order = order_service.get_order(scope.db, scope.actor, order_id)
            if order.status != from_status:
                return {
                    "allowed": False,
                    "reason": (
                        f"訂單目前是「{labels[order.status]}」，不是「{labels[from_status]}」"
                    ),
                }
            allowed, reason = order_service.check_transition(order, to_status)
            return {"allowed": allowed, "reason": reason}

    @server.tool()
    def write_audit_log(
        ctx: Context,
        agent: Annotated[
            str, Field(min_length=1, max_length=40, description="被檢查的 Agent，例如 quote_agent")
        ],
        check_type: Annotated[
            str, Field(min_length=1, max_length=50, description="例如 price_recomputed")
        ],
        passed: bool,
        action_taken: Annotated[
            str,
            Field(min_length=1, max_length=20, description="例如 pass、retry、fallback、escalate"),
        ],
        original_output: Annotated[str, Field(max_length=20_000)] = "",
        corrected_output: Annotated[str | None, Field(max_length=20_000)] = None,
        detail: dict[str, Any] | None = None,
        model: Annotated[str, Field(max_length=80)] = "",
    ) -> dict[str, Any]:
        """把一次檢查的結果寫進驗證日誌。使用者與對話編號由系統帶入。"""
        with tool_scope(deps, ctx) as scope:
            log = AuditLog(
                session_id=scope.session_id,
                user_id=scope.actor.id,
                agent=agent,
                check_type=check_type,
                passed=passed,
                original_output=original_output,
                corrected_output=corrected_output,
                action_taken=action_taken,
                detail=detail or {},
                model=model,
            )
            scope.db.add(log)
            scope.db.commit()
            return {"audit_log_id": log.id}

    return server


def main() -> None:
    run(build_server(), get_settings().mcp_verify_port)


if __name__ == "__main__":
    main()
