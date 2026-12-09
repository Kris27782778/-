"""pricing-mcp（port 8102）：報價、付款明細與付款資訊。

對應錯誤案例：
- C1：AI 把毛利率當加價率（成本 × 1.15）→ 金額一律由 pricing_service 計算，AI 只負責轉述。
- C9：預估價說成成交價 → 回傳的卡片都帶 status（estimate／locked）與中文標示。
- C6：算錯訂金或漏掉運費 → calculate_payment 由程式算訂金、尾款、賣貨便運費、貨到付款。
- C10：AI 編造付款方式與銀行帳號 → get_payment_info 只回傳後台設定的付款資訊。
- C5：給顧客的報價卡（QuoteCard）格式裡沒有除數、成本、毛利；只有管理者拿得到 SellerQuoteCard。
- 下架的商品不開放代購：顧客報價時用 product_service.require_listed 擋下（管理者試算不擋）。

超重補款（docs/10）：calculate_overweight_surcharge 只做試算（「如果超重 0.5 kg 要補多少」），
不寫入；記錄實際重量、確認或不收補款都只能由管理者在後台按按鈕。

管理者報價（AI 報價助手，docs/07-admin-quotation-plan.md）：admin_quote_create／update／get。
只有管理者能用；AI 只能建立與修改草稿，確認報價、存進商品資料庫只能由管理者按按鈕。
管理者說的價格、重量、除數、運費由 Agent 填進參數前，會先檢查數字出自管理者的訊息
（app/agents/system2/grounding.py），金額一律由 admin_quote_service 計算。

啟動：python -m mcp_servers.pricing_server
"""

from dataclasses import asdict
from decimal import Decimal
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context, MCPServer
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.models.system2 import AdminQuote
from app.schemas.system2.enums import (
    BatchStatus,
    FreightCurrency,
    QuoteStatus,
    ShippingClass,
    WeightType,
)
from app.services.system2 import (
    admin_quote_service,
    batch_service,
    fx_service,
    payment_service,
    permission_service,
    pricing_service,
    product_service,
)
from app.services.system2.admin_quote_service import UNSET, ItemInput, WeightInput
from app.services.system2.errors import BusinessError, ValidationFailed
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


class AdminItemArg(BaseModel):
    """管理者報價的一個品項：已建檔的規格填 variant_id；查不到的商品填商品資料與來源網址。"""

    variant_id: int | None = Field(
        default=None, ge=1, description="已建檔的規格（product-mcp 查到的 variant_id）"
    )
    qty: int = Field(default=1, ge=1, le=pricing_service.MAX_QTY)
    product_name: str = Field(default="", max_length=200, description="暫存商品：商品名稱")
    brand: str = Field(default="", max_length=80, description="暫存商品：品牌")
    platform: str = Field(
        default="",
        max_length=30,
        description="暫存商品：購買平台，管理者有說才填；沒填會用網址的網域",
    )
    category: str = Field(
        default="", max_length=50, description="暫存商品：分類，管理者有說才填；沒填用運費分類"
    )
    spec: str = Field(default="", max_length=120, description="規格（顏色／尺寸／容量）")
    shipping_class: ShippingClass | None = Field(
        default=None, description="暫存商品：apparel 服飾鞋包、beauty 美妝雜貨、food 食品保健"
    )
    source_url: str = Field(
        default="", max_length=500, description="暫存商品：管理者給的商品網址（必填）"
    )
    price_krw: int | None = Field(
        default=None, gt=0, description="管理者說的韓幣單價；沒說就不要填"
    )
    weight_g: int | None = Field(
        default=None, gt=0, le=30_000, description="管理者說的重量（公克）；沒說就不要填"
    )
    weight_type: WeightType = Field(
        default=WeightType.PROVIDED,
        description=(
            "沒特別說就不要填（預設 provided 管理者提供）；管理者說是官網寫的才填 official、"
            "說是秤過的才填 measured；estimated 估算要附 weight_source"
        ),
    )
    weight_source: str = Field(default="", max_length=200, description="重量的來源")
    surcharge_threshold_g: int | None = Field(
        default=None,
        gt=0,
        le=30_000,
        description="特殊商品：管理者說的每件超重門檻（公克）；沒說就不要填，已建檔規格會帶入規格上的條件",
    )
    surcharge_currency: Literal["KRW", "TWD"] | None = Field(
        default=None, description="超重補款費率的幣別，要和 surcharge_rate 一起填"
    )
    surcharge_rate: float | None = Field(
        default=None, gt=0, description="管理者說的超重補款每公斤費率；沒說就不填（用國際運費費率）"
    )
    surcharge_note: str = Field(default="", max_length=200, description="給顧客看的補款說明")

    def to_input(self) -> ItemInput:
        return ItemInput(
            qty=self.qty,
            variant_id=self.variant_id,
            product_name=self.product_name,
            brand=self.brand,
            platform=self.platform,
            category=self.category,
            spec=self.spec,
            shipping_class=self.shipping_class,
            source_url=self.source_url,
            price_krw=self.price_krw,
            weight=WeightInput(
                weight_g=self.weight_g,
                weight_type=self.weight_type,
                weight_source=self.weight_source,
            ),
            surcharge=_surcharge_arg(self) if self.surcharge_threshold_g else UNSET,
        )


def _surcharge_arg(arg: Any) -> dict[str, Any]:
    """工具參數轉成 admin_quote_service 的補款條件（費率沒填用這個品項的國際運費費率）。"""
    return {
        "threshold_per_unit_g": arg.surcharge_threshold_g,
        "currency": arg.surcharge_currency,
        "rate": Decimal(str(arg.surcharge_rate)) if arg.surcharge_rate is not None else None,
        "note": arg.surcharge_note,
    }


class AdminItemChange(BaseModel):
    """修改報價裡的一個品項（item_id 來自卡片）。只填要改的欄位。"""

    item_id: int = Field(ge=1)
    qty: int | None = Field(default=None, ge=1, le=pricing_service.MAX_QTY)
    price_krw: int | None = Field(default=None, gt=0, description="管理者說的新韓幣單價")
    weight_g: int | None = Field(default=None, gt=0, le=30_000, description="管理者說的新重量")
    weight_type: WeightType = Field(
        default=WeightType.PROVIDED,
        description="沒特別說就不要填；管理者說是官網寫的才填 official、秤過的才填 measured",
    )
    weight_source: str = Field(default="", max_length=200)
    surcharge_threshold_g: int | None = Field(
        default=None, gt=0, le=30_000, description="設定或修改超重補款門檻（每件公克），管理者說的"
    )
    surcharge_currency: Literal["KRW", "TWD"] | None = None
    surcharge_rate: float | None = Field(
        default=None, gt=0, description="超重補款每公斤費率；沒說就不填（用國際運費費率）"
    )
    surcharge_note: str = Field(default="", max_length=200)
    remove_surcharge: bool = Field(default=False, description="拿掉這個品項的超重補款條件")
    remove: bool = Field(default=False, description="從報價移除這個品項")


class AdminFinalPrice(BaseModel):
    """管理者自訂每件售價。unit_price_twd 不填代表改回系統建議售價。"""

    item_id: int = Field(ge=1)
    unit_price_twd: int | None = Field(default=None, gt=0, le=10_000_000)
    reason: str = Field(min_length=1, max_length=200, description="管理者說的改價原因")


def _admin_result(quote: AdminQuote) -> dict[str, Any]:
    card = admin_quote_service.build_card(quote)
    return {
        "quote_id": quote.id,
        "status": str(quote.status),
        "status_label": admin_quote_service.STATUS_LABELS[quote.status],
        "card": dump(card),
        "note": "確認報價、存進商品資料庫要由管理者在卡片上按按鈕，AI 不能代為確認。",
    }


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
    def calculate_overweight_surcharge(
        ctx: Context,
        threshold_per_unit_g: Annotated[
            int, Field(ge=1, le=30_000, description="補款條件的每件門檻（公克）")
        ],
        qty: Annotated[int, Field(ge=1, le=pricing_service.MAX_QTY)],
        actual_weight_g: Annotated[
            int, Field(ge=1, le=100_000, description="整個品項的實際（或假設）重量，公克")
        ],
        currency: FreightCurrency,
        rate: Annotated[
            str, Field(pattern=r"^\d+(\.\d{1,2})?$", description="超出部分每公斤的費率")
        ],
        divisor: Annotated[
            str | None,
            Field(
                pattern=r"^\d+(\.\d{1,4})?$",
                description="韓幣費率換算用的採購除數；不填用最近一次確認的除數",
            ),
        ] = None,
    ) -> dict[str, Any]:
        """（僅管理者）超重補款試算：超過門檻的公克照比例乘費率，金額無條件進位到 NT$10。

        只算給管理者參考，不寫入任何資料，也不會產生補款。真正的補款在管理者記錄實際重量後
        由系統依顧客同意的條件計算，管理者在付款頁確認或不收；AI 不能確認或免收補款。
        """
        with tool_scope(deps, ctx) as scope:
            permission_service.require(scope.actor, Action.VIEW_INTERNAL_COST)
            used_divisor: Decimal | None = None
            if currency == FreightCurrency.KRW:
                used_divisor = (
                    Decimal(divisor)
                    if divisor is not None
                    else fx_service.require_latest_divisor(scope.db).value
                )
            result = pricing_service.calculate_overweight_surcharge(
                threshold_per_unit_g=threshold_per_unit_g,
                qty=qty,
                actual_weight_g=actual_weight_g,
                currency=currency,
                rate=rate,
                divisor=used_divisor,
            )
            return {
                "preview_only": True,
                "status_label": "試算，不寫入、不產生補款",
                "threshold_g": result.threshold_g,
                "actual_weight_g": result.actual_weight_g,
                "excess_g": result.excess_g,
                "amount_twd": result.amount_twd,
                "currency": str(currency),
                "rate": rate,
                "divisor": str(used_divisor) if used_divisor is not None else None,
            }

    @server.tool()
    def admin_quote_create(
        ctx: Context,
        items: Annotated[list[AdminItemArg], Field(min_length=1, max_length=20)],
        customer_label: Annotated[
            str, Field(max_length=80, description="管理者提到的顧客稱呼，例如「小美（LINE）」")
        ] = "",
        margin: Annotated[
            float | None,
            Field(ge=0.10, le=0.30, description="管理者指定的目標毛利率，15% 填 0.15"),
        ] = None,
        divisor_value: Annotated[
            float | None,
            Field(
                gt=0, le=1000, description="管理者指定的試算除數；沒說就不要填（用已確認的除數）"
            ),
        ] = None,
        freight_currency: Annotated[
            Literal["KRW", "TWD"] | None,
            Field(description="管理者指定的國際運費幣別，要和 freight_rate 一起填"),
        ] = None,
        freight_rate: Annotated[
            float | None,
            Field(gt=0, description="國際運費每公斤費率；「每公斤 230 元」是 TWD 230"),
        ] = None,
        domestic_shipping_krw: Annotated[
            int | None, Field(ge=0, le=1_000_000, description="韓國境內運費（₩），說沒有就填 0")
        ] = None,
        packaging_twd: Annotated[
            int | None, Field(ge=0, le=1_000_000, description="包裝成本（NT$），說沒有就填 0")
        ] = None,
        other_cost_twd: Annotated[
            int | None, Field(ge=0, le=1_000_000, description="其他成本（NT$），說沒有就填 0")
        ] = None,
        other_cost_note: Annotated[str, Field(max_length=200)] = "",
    ) -> dict[str, Any]:
        """（管理者）建立管理者報價草稿並計算：成本、建議售價、毛利、訂金、尾款、取貨付款金額。

        管理者同一句話給的毛利率、國際運費、境內運費、包裝、其他成本都要一起填。
        數字只能填管理者說過的；沒說的不要填，缺價格或重量時報價會停在草稿。
        回傳的 card 是報價卡，金額以卡片為準，不可自己計算。
        """
        with tool_scope(deps, ctx) as scope:
            quote = admin_quote_service.create_quote(
                scope.db,
                scope.actor,
                [item.to_input() for item in items],
                customer_label=customer_label,
                margin=margin,
                divisor_value=divisor_value,
                freight_currency=freight_currency,
                freight_rate=freight_rate,
                domestic_shipping_krw=domestic_shipping_krw,
                packaging_twd=packaging_twd,
                other_cost_twd=other_cost_twd,
                other_cost_note=other_cost_note,
            )
            return _admin_result(quote)

    @server.tool()
    def admin_quote_update(
        ctx: Context,
        quote_id: Annotated[int, Field(ge=1)],
        items: Annotated[
            list[AdminItemChange] | None, Field(max_length=20, description="要修改或移除的品項")
        ] = None,
        add_items: Annotated[
            list[AdminItemArg] | None, Field(max_length=20, description="要加入的新品項")
        ] = None,
        final_prices: Annotated[
            list[AdminFinalPrice] | None,
            Field(max_length=20, description="管理者自訂每件售價（必須附原因）"),
        ] = None,
        margin: Annotated[
            float | None, Field(ge=0.10, le=0.30, description="新的目標毛利率，15% 填 0.15")
        ] = None,
        divisor_value: Annotated[
            float | None, Field(gt=0, le=1000, description="改用管理者指定的試算除數")
        ] = None,
        use_latest_divisor: Annotated[
            bool, Field(description="改回管理者最近一次確認的除數")
        ] = False,
        freight_currency: Annotated[
            Literal["KRW", "TWD"] | None,
            Field(description="國際運費幣別，要和 freight_rate 一起填"),
        ] = None,
        freight_rate: Annotated[
            float | None, Field(gt=0, description="國際運費每公斤費率（依 freight_currency）")
        ] = None,
        domestic_shipping_krw: Annotated[
            int | None, Field(ge=0, le=1_000_000, description="韓國境內運費（₩），沒有運費填 0")
        ] = None,
        packaging_twd: Annotated[
            int | None, Field(ge=0, le=1_000_000, description="包裝成本（NT$）")
        ] = None,
        other_cost_twd: Annotated[
            int | None, Field(ge=0, le=1_000_000, description="其他成本（NT$）")
        ] = None,
        other_cost_note: Annotated[str | None, Field(max_length=200)] = None,
        customer_label: Annotated[str | None, Field(max_length=80)] = None,
    ) -> dict[str, Any]:
        """（管理者）修改管理者報價草稿並重算。只填管理者這次要改的欄位，數字只能用管理者說過的。

        已確認、過期或取消的報價不能改。自訂售價低於成本時會被擋下，請管理者在卡片上自行確認。
        """
        given = {
            "customer_label": customer_label,
            "divisor_value": Decimal(str(divisor_value)) if divisor_value is not None else None,
            "freight_currency": FreightCurrency(freight_currency) if freight_currency else None,
            "freight_rate": Decimal(str(freight_rate)) if freight_rate is not None else None,
            "domestic_shipping_krw": domestic_shipping_krw,
            "packaging_twd": packaging_twd,
            "other_cost_twd": other_cost_twd,
            "other_cost_note": other_cost_note,
            "margin": Decimal(str(margin)) if margin is not None else None,
        }
        # 工具參數的 None 代表「這次不改」，不是清空；只把有填的欄位交給服務層
        quote_changes: dict[str, Any] = {k: v for k, v in given.items() if v is not None}
        if use_latest_divisor:
            quote_changes["use_latest_divisor"] = True
        item_changes = [
            admin_quote_service.ItemChange(
                change.item_id,
                qty=change.qty,
                price_krw=change.price_krw,
                weight=(
                    WeightInput(
                        weight_g=change.weight_g,
                        weight_type=change.weight_type,
                        weight_source=change.weight_source,
                    )
                    if change.weight_g is not None
                    else None
                ),
                surcharge=(
                    None
                    if change.remove_surcharge
                    else _surcharge_arg(change)
                    if change.surcharge_threshold_g
                    else UNSET
                ),
                remove=change.remove,
            )
            for change in items or []
        ]
        prices = [
            admin_quote_service.FinalPriceChange(p.item_id, p.unit_price_twd, p.reason)
            for p in final_prices or []
        ]
        with tool_scope(deps, ctx) as scope:
            if (freight_currency is None) != (freight_rate is None):
                raise ValidationFailed("國際運費的幣別與費率要一起填")
            try:
                # 整批一次存：任何一項失敗就全部不存，不會留下改一半的報價
                quote = admin_quote_service.apply_changes(
                    scope.db,
                    scope.actor,
                    quote_id,
                    quote_changes=quote_changes,
                    item_changes=item_changes,
                    add_items=[item.to_input() for item in add_items or []],
                    final_prices=prices,
                )
            except BusinessError as exc:
                raise type(exc)(f"這次的修改都沒有儲存：{exc.message}", **exc.detail) from exc
            return _admin_result(quote)

    @server.tool()
    def admin_quote_get(ctx: Context, quote_id: Annotated[int, Field(ge=1)]) -> dict[str, Any]:
        """（管理者）讀取一張管理者報價：品項、成本、建議售價、毛利、付款明細、還不能確認的原因。"""
        with tool_scope(deps, ctx) as scope:
            quote = admin_quote_service.get_quote(scope.db, scope.actor, quote_id)
            return _admin_result(quote)

    @server.tool()
    def allocate_batch_shipping(
        ctx: Context, batch_id: Annotated[int, Field(ge=1, description="集運批次編號")]
    ) -> dict[str, Any]:
        """（僅管理者）集運批次的運費分攤：每個品項照實際重量分到多少運費（韓幣與台幣）。

        只算不寫（docs/11 第 4.4 節）。已結算的批次回傳結算時存下的分攤；還沒結算的用
        程式算的預期帳單試算。建立、寄出、結算批次都不是工具，要管理者在物流頁按按鈕；
        分攤方式固定照實際重量比例，不能依要求調整。
        """
        with tool_scope(deps, ctx) as scope:
            permission_service.require(scope.actor, Action.VIEW_INTERNAL_COST)
            batch = batch_service.load_batch(scope.db, batch_id)
            if batch.status == BatchStatus.SETTLED:
                names = {
                    i.id: (o.id, f"{i.variant.product.name}（{i.variant.spec}）")
                    for o in batch.orders
                    for i in o.items
                }
                lines = [
                    {
                        "order_id": names.get(a.order_item_id, (0, ""))[0],
                        "item": names.get(a.order_item_id, (0, ""))[1],
                        "weight_g": a.weight_g,
                        "cost_krw": a.cost_krw,
                        "divisor": str(a.divisor),
                        "cost_twd": str(a.cost_twd),
                    }
                    for a in batch.allocations
                ]
                return {
                    "preview_only": True,
                    "status_label": "已結算（結算時存下的分攤，只讀）",
                    "batch_id": batch.id,
                    "billed_kg": batch.billed_kg,
                    "actual_cost_krw": batch.actual_cost_krw,
                    "expected_cost_krw": batch.expected_cost_krw,
                    "allocations": lines,
                }
            settlement = batch_service.preview_settlement(
                scope.db, scope.actor, batch_id, None, None
            )
            return {
                "preview_only": True,
                "status_label": "還沒結算：用程式算的預期帳單試算，不寫入",
                "batch_id": batch.id,
                "total_weight_g": settlement.total_weight_g,
                "chargeable_kg": settlement.chargeable_kg,
                "expected_cost_krw": settlement.expected_cost_krw,
                "allocations": [
                    {
                        "order_id": line.order_id,
                        "item": line.name,
                        "weight_g": line.weight_g,
                        "cost_krw": line.cost_krw,
                        "divisor": str(line.divisor),
                        "cost_twd": str(line.cost_twd),
                    }
                    for line in settlement.lines
                ],
            }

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
