"""站內通知：訂單狀態、付款、詢價結果一有變化就通知顧客。

內容一律由固定範本產生，不經過 AI。顧客自己按的「確認下單」「取消」也發一則，當作收據。
管理者不收通知，待辦事項看後台清單（2026-12-01 確認）。

notify() 只 flush，跟著呼叫它的狀態變更一起 commit，避免「狀態改了但沒有通知」。
"""

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.system2 import Notification
from app.services.system2.errors import NotFound
from app.services.system2.permission_service import Action, Actor, require

TEMPLATES: dict[str, str] = {
    # 訂單狀態
    "order_confirmed": "已收到您的訂單 #{order_id}，等待管理者確認報價。",
    "order_rejected": (
        "訂單 #{order_id} 需要您重新確認：{reason}。請到「我的訂單」查看修正後的內容。"
    ),
    "order_reconfirmed": "已收到您重新確認的訂單 #{order_id}，等待管理者確認報價。",
    "order_accepted": (
        "訂單 #{order_id} 已接單，成交價 NT${price_twd}，請匯訂金 NT${deposit_twd} 後上傳匯款證明。"
    ),
    "order_cancelled": "訂單 #{order_id} 已取消。{reason}",
    "order_completed": "訂單 #{order_id} 已完成，謝謝您的購買。",
    # 代客建單：顧客用確認連結確認管理者報價，訂單直接成立（docs/09 第 2 節）
    "order_confirmed_by_link": (
        "訂單 #{order_id} 已成立。請依付款說明支付訂金 NT${deposit_twd}，"
        "並在「我的訂單」上傳匯款證明。"
    ),
    # 物流（order_service.update_logistics，只通知最後一步）
    "logistics_purchased": "訂單 #{order_id} 已在韓國完成訂購。",
    "logistics_kr_received": "訂單 #{order_id} 的商品已送達韓國集運倉。",
    "logistics_awaiting_consolidation": "訂單 #{order_id} 正在等待集運出貨。",
    "logistics_shipped_tw": "訂單 #{order_id} 已寄往台灣。",
    "logistics_arrived_tw": "訂單 #{order_id} 已抵達台灣，我們會盡快打包寄出。",
    "logistics_packing": "訂單 #{order_id} 正在打包。",
    "logistics_shipped_711": (
        "訂單 #{order_id} 已用 7-ELEVEN 賣貨便寄出，取貨時請付 NT${cod_twd}（{cod_parts}）。"
    ),
    "logistics_at_store": (
        "訂單 #{order_id} 已到取貨門市，取貨時請付 NT${cod_twd}（{cod_parts}）。"
    ),
    "logistics_picked_up": "訂單 #{order_id} 已取貨，謝謝您。",
    # 付款
    "proof_submitted": "已收到訂單 #{order_id} 的匯款證明（NT${amount_twd}），等待管理者核對。",
    "proof_approved": "訂單 #{order_id} 的訂金 NT${amount_twd} 已確認收款，我們會開始採購。",
    "proof_rejected": "訂單 #{order_id} 的匯款證明被退回：{reason}。請重新上傳。",
    "balance_paid": "訂單 #{order_id} 的尾款已入帳，訂單已付清，謝謝您。",
    # 超重補款（docs/10 第 3.3 節）：金額由程式依顧客同意的條件計算，管理者確認後才通知
    "surcharge_confirmed": (
        "訂單 #{order_id} 的「{item_name}」實際重量 {actual_kg} kg，超過約定的 {threshold_kg} kg，"
        "依下單時同意的條件補收運費 NT${amount_twd}，取貨時和尾款一起付。"
    ),
    "surcharge_waived": "訂單 #{order_id} 的「{item_name}」超重補款不收了，取貨付款金額已更新。",
    # 例外處理（docs/11 第 3 節）：金額由程式算，管理者按按鈕後才通知
    "order_cancelled_refund": (
        "訂單 #{order_id} 已取消：{reason}。已付的 NT${refund_twd} 會全額退還，退款完成後再通知您。"
    ),
    "refund_completed": "訂單 #{order_id} 的退款 NT${amount_twd} 已完成，請留意帳戶入帳。",
    "adjustment_proposed": (
        "訂單 #{order_id} 有商品缺貨：{reason}。修改後售價 NT${new_price_twd}，"
        "請到「我的訂單」選擇接受修改或整筆取消。"
    ),
    "adjustment_accepted": (
        "訂單 #{order_id} 已照修改後的內容繼續，售價 NT${new_price_twd}。{refund_note}"
    ),
    "adjustment_withdrawn": "訂單 #{order_id} 的缺貨修改已撤回，訂單照原本的內容進行。",
    "logistics_returned_unclaimed": (
        "訂單 #{order_id} 超過取貨期限未取貨，包裹已退回，訂單取消；依規則訂金不退。{reason}"
    ),
    # 新商品詢價
    "request_fulfilled": "您詢問的「{query_text}」已建檔，可以報價了：{product_name}。",
    "request_rejected": "很抱歉，「{query_text}」目前無法代購：{reason}。",
}

# 詢價通知裡引用顧客原文時截斷，避免通知過長
_QUOTE_LIMIT = 40


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= _QUOTE_LIMIT else text[: _QUOTE_LIMIT - 1] + "…"


def render(kind: str, **params: object) -> str:
    if kind not in TEMPLATES:
        raise KeyError(f"沒有這個通知範本：{kind}")
    if "query_text" in params:
        params["query_text"] = _short(str(params["query_text"]))
    return TEMPLATES[kind].format(**params).strip()


def notify(
    db: Session,
    user_id: int,
    kind: str,
    *,
    order_id: int | None = None,
    product_request_id: int | None = None,
    **params: object,
) -> Notification:
    note = Notification(
        user_id=user_id,
        kind=kind,
        order_id=order_id,
        product_request_id=product_request_id,
        message=render(kind, order_id=order_id, **params),
    )
    db.add(note)
    db.flush()
    return note


def list_my_notifications(
    db: Session, actor: Actor, *, unread_only: bool = False
) -> list[Notification]:
    stmt = select(Notification).where(Notification.user_id == actor.id)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    return list(db.scalars(stmt.order_by(Notification.id.desc())))


def unread_count(db: Session, actor: Actor) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(Notification)
            .where(Notification.user_id == actor.id, Notification.read_at.is_(None))
        )
        or 0
    )


def mark_read(db: Session, actor: Actor, notification_id: int) -> Notification:
    note = db.get(Notification, notification_id)
    if note is None:
        raise NotFound("找不到這則通知")
    require(actor, Action.READ_NOTIFICATION, owner_id=note.user_id)
    if note.read_at is None:
        note.read_at = datetime.now(UTC)
        db.commit()
    return note
