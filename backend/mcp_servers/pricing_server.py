"""pricing-mcp（port 8102）：報價、付款明細與付款資訊。

對應錯誤案例：
- C1：AI 把毛利率當加價率（成本 × 1.15）→ 金額一律由 pricing_service 計算，AI 只負責轉述。
- C9：預估價說成成交價 → 回傳的卡片都帶 status（estimate／locked）與中文標示。
- C6：算錯訂金或漏掉運費 → calculate_payment 由程式算訂金、尾款、賣貨便運費、貨到付款。
- C10：AI 編造付款方式與銀行帳號 → get_payment_info 只回傳後台設定的付款資訊。
- C5：給顧客的報價卡（QuoteCard）格式裡沒有除數、成本、毛利；只有管理者拿得到 SellerQuoteCard。
- 下架的商品不開放代購：顧客報價時用 product_service.require_listed 擋下（管理者試算不擋）。

啟動：python -m mcp_servers.pricing_server
"""

from dataclasses import asdict
from typing import Annotated, Any

from mcp.server.mcpserver import Context, MCPServer
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.schemas.system2.enums import QuoteStatus
from app.services.system2 import (
    fx_service,
    payment_service,
    permission_service,
    pricing_service,
    product_service,
)
from app.services.system2.errors import ValidationFailed
from app.services.system2.permission_service import Action
from app.services.system2.pricing_service import LineInput
from mcp_servers.common import ToolDeps, default_deps, dump, run, tool_scope

STATUS_LABELS = {
    QuoteStatus.ESTIMATE: "預估，待管理者確認（不是成交價）",
    QuoteStatus.LOCKED: "管理者已確認並鎖定的成交價",
}


class QuoteLine(BaseModel):
    variant_id: int = Field(ge=1, description="product-mcp.check_variant 回傳的 variant_id")
    qty: int = Field(ge=1, le=pricing_service.MAX_QTY)


def _lines(items: list[QuoteLine]) -> list[LineInput]:
    return [LineInput(item.variant_id, item.qty) for item in items]


def build_server(deps: ToolDeps | None = None) -> MCPServer:
    deps = deps or default_deps()
    server = MCPServer(
        "pricing-mcp",
        instructions=(
            "報價與付款金額一律來自這些工具，不可自行計算或修改數字。"
            "status 為 estimate 時一定要說明是「預估，待管理者確認」，不可說成成交價。"
            "給顧客的回覆不可提到採購除數、成本或毛利。"
        ),
    )

    @server.tool()
    def calculate_quote(
        ctx: Context,
        items: Annotated[list[QuoteLine], Field(min_length=1, max_length=20)],
        margin: Annotated[
            float | None,
            Field(ge=0.10, le=0.30, description="只有管理者可以指定毛利率試算；顧客端不要填"),
        ] = None,
    ) -> dict[str, Any]:
        """計算報價：售價、訂金 50%、尾款、賣貨便運費、貨到付款金額。

        沒有指定 margin 時，用最近一次確認的除數算預估價並存成一筆報價，回傳給顧客看的報價卡
        （card，不含除數、成本、毛利）。管理者呼叫時另外附上管理者報價卡（seller_card）。
        指定 margin 時只做管理者試算，不存檔。
        """
        with tool_scope(deps, ctx) as scope:
            lines = _lines(items)
            if margin is not None:
                permission_service.require(scope.actor, Action.VIEW_INTERNAL_COST)
                calc = pricing_service.calculate_quote(
                    scope.db,
                    lines,
                    divisor=fx_service.require_latest_divisor(scope.db),
                    margin_override=margin,
                )
                return {
                    "preview_only": True,
                    "status": str(QuoteStatus.ESTIMATE),
                    "status_label": "管理者試算，未存檔",
                    "payment": dump(calc.payment.to_card()),
                    "divisor": str(calc.divisor.value),
                    "cost_twd": calc.cost_twd,
                    "target_margin": str(calc.target_margin),
                    "actual_margin": str(calc.actual_margin),
                    "weight_is_estimated": calc.weight_is_estimated,
                }

            if not permission_service.check(scope.actor, Action.MANAGE_PRODUCTS).allowed:
                product_service.require_listed(scope.db, [line.variant_id for line in lines])
            quote, _calc = pricing_service.create_quote(scope.db, scope.actor, lines)
            result: dict[str, Any] = {
                "status": str(quote.status),
                "status_label": STATUS_LABELS[quote.status],
                "card": dump(pricing_service.build_quote_card(scope.db, quote)),
            }
            if permission_service.check(scope.actor, Action.VIEW_INTERNAL_COST).allowed:
                result["seller_card"] = dump(
                    pricing_service.build_seller_quote_card(scope.db, scope.actor, quote)
                )
            return result

    @server.tool()
    def calculate_payment(
        ctx: Context,
        price_twd: Annotated[int, Field(ge=1, le=1_000_000, description="商品售價（台幣）")],
    ) -> dict[str, Any]:
        """依售價算付款明細：訂金（50%，無條件進位）、尾款、賣貨便運費、取貨時貨到付款金額。

        售價要用 calculate_quote 回傳的 price_twd，不可自己估。
        """
        with tool_scope(deps, ctx) as scope:
            settings = pricing_service.get_pricing_settings(scope.db)
            payment = pricing_service.calculate_payment(
                price_twd,
                deposit_rate=settings.deposit_rate,
                tw_shipping_twd=settings.tw_shipping_twd,
            )
            if payment.deposit_twd + payment.balance_twd != payment.price_twd:
                raise ValidationFailed("付款明細不一致，請洽管理者")  # 理論上不會發生，多一道保險
            return {"payment": dump(payment.to_card())}

    @server.tool()
    def get_payment_info(ctx: Context) -> dict[str, Any]:
        """顧客問「訂金怎麼付、匯到哪個帳號、尾款怎麼付」時唯一的答案來源（後台設定的付款資訊）。

        回答時照抄這裡的內容，不可自己編付款方式或帳號。
        """
        with tool_scope(deps, ctx) as scope:
            return {"payment_info": asdict(payment_service.get_payment_info(scope.db))}

    return server


def main() -> None:
    run(build_server(), get_settings().mcp_pricing_port)


if __name__ == "__main__":
    main()
