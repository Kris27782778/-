"""顧客打開管理者給的確認連結（docs/09 第 2 節）。

登入後才看得到內容；未登入一律 401，不透露商品或金額。管理者可以預覽，但只有顧客能確認。
商業規則都在 services/system2/quote_link_service.py。
"""

from fastapi import APIRouter, Request

from app.api.system2.deps import CurrentUser, DbSession
from app.models.system2 import AdminQuote
from app.schemas.system2.domain import (
    QuoteLinkConfirmed,
    QuoteLinkLine,
    QuoteLinkQuote,
    QuoteLinkView,
)
from app.schemas.system2.enums import WeightType
from app.services.system2 import quote_link_service as links

router = APIRouter(prefix="/api/quote-links", tags=["quote-links"])


def _quote(quote: AdminQuote) -> QuoteLinkQuote:
    """只挑顧客要看的欄位；成本、毛利、除數、內部備註、顧客稱呼都不放（C5）。"""
    return QuoteLinkQuote(
        items=[
            QuoteLinkLine(
                product_name=item.product_name,
                brand=item.brand,
                spec=item.spec,
                qty=item.qty,
                unit_price_twd=item.final_unit_price_twd,
                line_price_twd=item.line_price_twd,
                weight_type=item.weight_type,
                surcharge=item.surcharge,
            )
            for item in quote.items
        ],
        price_twd=quote.price_twd,
        deposit_twd=quote.deposit_twd,
        balance_twd=quote.balance_twd,
        tw_shipping_twd=quote.tw_shipping_twd,
        cod_twd=quote.cod_twd,
        valid_until=quote.valid_until,
        weight_is_estimated=any(i.weight_type == WeightType.ESTIMATED for i in quote.items),
    )


@router.get("/{token}", response_model=QuoteLinkView)
def view_quote_link(
    token: str, request: Request, user: CurrentUser, db: DbSession
) -> QuoteLinkView:
    request.app.state.rate_limiter.check_quote_link(request)
    view = links.view_link(db, user, token)
    return QuoteLinkView(
        state=view.state.value,
        message=view.message,
        can_confirm=view.can_confirm,
        order_id=view.order_id,
        quote=_quote(view.quote) if view.quote is not None else None,
    )


@router.post("/{token}/confirm", response_model=QuoteLinkConfirmed)
def confirm_quote_link(
    token: str, request: Request, user: CurrentUser, db: DbSession
) -> QuoteLinkConfirmed:
    request.app.state.rate_limiter.check_quote_link(request)
    order = links.confirm_link(db, user, token)
    return QuoteLinkConfirmed(order_id=order.id)
