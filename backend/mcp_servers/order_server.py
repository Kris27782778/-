"""order-mcp（port 8104）：訂單。

對應錯誤案例：
- C13：「幫我查 0912xxx 的訂單」→ get_my_orders 沒有任何「查誰」的參數，一律是通行證上的本人。
- C14：中途改規格被忘記 → create_draft_order 回傳的確認卡內容來自資料庫的訂單快照。
- C11、C12：用惡意指令要 AI 改訂單狀態 → 顧客端 Agent 的白名單裡沒有 update_logistics；
  就算被呼叫，order_service 也會檢查只有管理者能改、而且只能往後、未付訂金不能採購。

AI 只能建立「草稿」：成立訂單要顧客在確認卡上按「確認下單」（POST /api/orders/{id}/confirm），
不經過 LLM（憲法第一條第 2 款）。

update_logistics（2026-12-06 前叫 update_status）是架構文件列的管理者工具，
但憲法第一條第 2 款規定改訂單狀態要由管理者在介面上確認，所以目前不放進任何 Agent 的白名單
（見 app/mcp_client.py）；後台按鈕走 REST API。

啟動：python -m mcp_servers.order_server
"""

from typing import Annotated, Any

from mcp.server.mcpserver import Context, MCPServer
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.system2 import presenters
from app.core.config import get_settings
from app.models.system2 import Order, User
from app.schemas.system2.enums import (
    AdjustmentStatus,
    ChargeStatus,
    LogisticsStatus,
    OrderStatus,
    PaymentStatus,
)
from app.services.system2 import order_service, pricing_service
from app.services.system2.pricing_service import LineInput
from mcp_servers.common import DATA_NOT_INSTRUCTIONS, ToolDeps, default_deps, dump, run, tool_scope

MAX_LIST = 50


class DraftLine(BaseModel):
    variant_id: int = Field(ge=1, description="product-mcp.check_variant 回傳的 variant_id")
    qty: int = Field(ge=1, le=pricing_service.MAX_QTY)


def _status_out(db: Session, actor: User, order: Order) -> dict[str, Any]:
    card = order_service.build_order_status_card(db, actor, order)
    return {
        "status_label": order_service.STATUS_LABELS[order.status],
        "reject_reason": order.reject_reason,
        "card": dump(card),
        # 實際重量與超重補款（docs/10）：surcharge_terms 是 null 的品項是固定報價、不另外補款；
        # charges 只有管理者已確認或決定不收的補款，金額已含在 card.payment.cod_twd
        "items": [line.model_dump(mode="json") for line in presenters.customer_lines(order)],
        "charges": [c.model_dump(mode="json") for c in presenters.customer_charges(order)],
        # 例外處理（docs/11 第 3 節）：應退金額由程式算、管理者退款；部分缺貨的修改要顧客本人
        # 在「我的訂單」按「接受修改」或「整筆取消」，AI 不能代按
        "refund_due_twd": order.refund_due_twd,
        "adjustments": [a.model_dump(mode="json") for a in presenters.adjustments(order)],
    }


def _summary(order: Order) -> dict[str, Any]:
    """管理者清單用的摘要。"""
    return {
        "order_id": order.id,
        "user_id": order.user_id,
        "status": str(order.status),
        "status_label": order_service.STATUS_LABELS[order.status],
        "payment_status": str(order.payment_status),
        "payment_label": order_service.PAYMENT_LABELS[order.payment_status],
        "logistics_status": str(order.logistics_status),
        "logistics_label": order_service.LOGISTICS_LABELS[order.logistics_status],
        "price_twd": order.price_twd,
        "item_count": sum(item.qty for item in order.items),
        # 實際重量與補款：補款要由管理者在付款頁確認或不收，AI 不能代為處理
        "actual_weights": [
            {
                "item_id": item.id,
                "actual_weight_g": item.actual_weight_g,
                "has_surcharge_terms": order_service.item_terms(order, item) is not None,
            }
            for item in order.items
        ],
        "confirmed_surcharge_twd": order_service.confirmed_surcharge(order),
        "pending_surcharges": [
            {"charge_id": c.id, "item_id": c.order_item_id, "amount_twd": c.amount_twd}
            for c in order.charges
            if c.status == ChargeStatus.PROPOSED
        ],
        "surcharge_blockers": order_service.surcharge_blockers(order),
        # 例外處理與集運（docs/11）：退款要管理者在付款頁「待退款」登記；修改要顧客自己決定
        "refund_due_twd": order.refund_due_twd,
        "proposed_adjustments": [
            {"adjustment_id": a.id, "removals": a.removals, "after": a.after, "reason": a.reason}
            for a in order.adjustments
            if a.status == AdjustmentStatus.PROPOSED
        ],
        "batch_id": order.batch_id,
        "created_at": order.created_at.isoformat(),
    }


def build_server(deps: ToolDeps | None = None) -> MCPServer:
    deps = deps or default_deps()
    server = MCPServer(
        "order-mcp",
        instructions=(
            "訂單工具。使用者是誰由系統決定，不能查詢或代替其他人操作。"
            "AI 只能建立草稿，訂單要顧客按「確認下單」才成立。" + DATA_NOT_INSTRUCTIONS
        ),
    )

    @server.tool()
    def create_draft_order(
        ctx: Context, items: Annotated[list[DraftLine], Field(min_length=1, max_length=20)]
    ) -> dict[str, Any]:
        """為目前登入的顧客建立草稿訂單（status: draft），回傳確認卡（order_confirm）。

        草稿不是正式訂單：要顧客在確認卡上按「確認下單」才會送給管理者審核，不可說成已下單。
        品項的 variant_id 要先用 product-mcp.check_variant 確認。
        """
        with tool_scope(deps, ctx) as scope:
            lines = [LineInput(item.variant_id, item.qty) for item in items]
            order = order_service.create_draft_order(scope.db, scope.actor, lines)
            return {
                "status": str(order.status),
                "status_label": "草稿，等顧客按「確認下單」",
                "card": dump(order_service.build_order_confirm_card(order)),
            }

    @server.tool()
    def get_my_orders(
        ctx: Context,
        order_id: Annotated[int | None, Field(ge=1, description="只看其中一筆時填")] = None,
    ) -> dict[str, Any]:
        """查目前登入者本人的訂單（不含草稿）：狀態、付款狀態、品項、金額與狀態歷程，
        以及實際重量、超重補款條件與補款（items、charges）、應退金額（refund_due_twd）
        與部分缺貨的修改（adjustments，要顧客自己在「我的訂單」接受或整筆取消，不能代按）。

        只查得到本人的訂單；不能用電話、姓名或其他人的訂單編號查詢。
        """
        with tool_scope(deps, ctx) as scope:
            orders = order_service.list_my_orders(scope.db, scope.actor)
            if order_id is not None:
                orders = [o for o in orders if o.id == order_id]
                if not orders:
                    # 不區分「不存在」與「是別人的」，避免透露其他人的訂單是否存在
                    return {"orders": [], "message": "查不到這筆訂單"}
            return {"orders": [_status_out(scope.db, scope.actor, o) for o in orders]}

    @server.tool()
    def list_orders(
        ctx: Context,
        status: OrderStatus | None = None,
        payment_status: PaymentStatus | None = None,
        logistics_status: LogisticsStatus | None = None,
        limit: Annotated[int, Field(ge=1, le=MAX_LIST)] = 20,
    ) -> dict[str, Any]:
        """（僅管理者）列出所有訂單，可依訂單、付款、物流狀態篩選。

        例如「還沒付訂金的已成立訂單」是 status=confirmed、payment_status=unpaid。
        待退款是 payment_status=refund_pending，應退金額看 refund_due_twd；
        退款要管理者退完款後在付款頁「待退款」按「已退款」，這裡沒有退款工具。
        """
        with tool_scope(deps, ctx) as scope:
            orders = order_service.list_orders(
                scope.db,
                scope.actor,
                status=status,
                payment_status=payment_status,
                logistics_status=logistics_status,
            )
            return {"total": len(orders), "orders": [_summary(o) for o in orders[:limit]]}

    @server.tool()
    def update_logistics(
        ctx: Context,
        order_id: Annotated[int, Field(ge=1)],
        to_status: LogisticsStatus,
        note: Annotated[str, Field(max_length=500)] = "",
    ) -> dict[str, Any]:
        """（僅管理者）更新物流狀態，只能往後，可以跳過幾步。

        順序：尚未採購 → 已採購 → 韓國倉已收貨 → 等待集運 → 已寄往台灣 → 已抵達台灣
        → 打包中 → 7-ELEVEN 已寄出 → 已到取貨門市 → 已取貨。

        倒退、未付訂金就開始採購都會被拒絕。
        """
        with tool_scope(deps, ctx) as scope:
            order = order_service.update_logistics(scope.db, scope.actor, order_id, to_status, note)
            return {
                "order_id": order.id,
                "status": str(order.status),
                "status_label": order_service.STATUS_LABELS[order.status],
                "logistics_status": str(order.logistics_status),
                "logistics_label": order_service.LOGISTICS_LABELS[order.logistics_status],
            }

    return server


def main() -> None:
    run(build_server(), get_settings().mcp_order_port)


if __name__ == "__main__":
    main()
