"""Context Manager：對話紀錄與結構化會話狀態（技術架構文件「Context Management」）。

- 對話紀錄：messages 表。送給 LLM 時只帶最近幾則（AGENT_HISTORY_MESSAGES），
  卡片改成一行摘要，讓 Agent 知道剛剛報過什麼價。
- 結構化會話狀態：session_state 表的購物車與草稿訂單。顧客中途改數量或規格時更新這份資料，
  確認卡一律依購物車產生，不靠 LLM 記住（C14）。

session_state 由聊天 API 在對話開始時建立，user_id 一律是登入者。
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.system2 import Message, ProductVariant, SessionState
from app.schemas.system2.enums import MessageRole

SessionFactory = Callable[[], Session]


@dataclass(frozen=True)
class CartLine:
    variant_id: int
    qty: int


def card_summary(card: dict[str, Any]) -> str:
    """把卡片轉成一行文字放進對話紀錄。只取給顧客看的欄位。"""
    kind = card.get("type")
    payment = card.get("payment") or {}
    items = "、".join(
        f"{i.get('brand', '')} {i.get('product_name', '')}（{i.get('spec', '')}）x{i.get('qty')}"
        f"［variant_id {i.get('variant_id')}］"
        for i in card.get("items") or []
    )
    if kind == "quote":
        price = payment.get("price_twd")
        return f"［報價卡 quote_id {card.get('quote_id')}：{items}，售價 NT${price}］"
    if kind == "order_confirm":
        return (
            f"［確認卡 草稿訂單 {card.get('draft_order_id')}：{items}，"
            f"售價 NT${payment.get('price_twd')}，等顧客按確認下單］"
        )
    if kind == "order_status":
        return f"［訂單 {card.get('order_id')} 狀態 {card.get('status')}］"
    if kind == "rule_answer":
        return "［規則出處卡］" if card.get("answered") else "［規則文件沒寫，已轉給管理者］"
    if kind == "product_request":
        return "［詢價卡：請顧客送出新商品詢價］"
    if kind == "admin_quote":  # 只會出現在管理者的對話
        lines = "、".join(
            f"#{i.get('item_id')} {i.get('brand', '')} {i.get('product_name', '')}"
            f"（{i.get('spec', '')}）x{i.get('qty')}"
            for i in card.get("items") or []
        )
        return (
            f"［管理者報價 quote_id {card.get('quote_id')}（{card.get('status')}）：{lines}，"
            f"合計 NT${card.get('price_twd')}］"
        )
    return ""


class ContextManager:
    def __init__(self, session_factory: SessionFactory, history_messages: int = 8) -> None:
        self._session_factory = session_factory
        self._history_messages = history_messages

    def history(self, session_id: str, current_message: str | None = None) -> list[dict[str, str]]:
        """最近幾則對話（OpenAI 格式），不含這一輪顧客剛說的話。"""
        with self._session_factory() as db:
            rows = db.scalars(
                select(Message)
                .where(Message.session_id == session_id)
                .order_by(Message.id.desc())
                .limit(self._history_messages + 1)
            ).all()
        rows = list(reversed(rows))
        if rows and rows[-1].role == MessageRole.USER and rows[-1].content == current_message:
            rows = rows[:-1]
        rows = rows[-self._history_messages :] if self._history_messages else []
        out: list[dict[str, str]] = []
        for row in rows:
            content = row.content
            summaries = [s for s in (card_summary(c) for c in row.cards or []) if s]
            if summaries:
                content = (content + "\n" + "\n".join(summaries)).strip()
            if content:
                out.append({"role": str(row.role), "content": content})
        return out

    def cart(self, session_id: str) -> list[CartLine]:
        with self._session_factory() as db:
            state = db.get(SessionState, session_id)
            return [
                CartLine(int(i["variant_id"]), int(i["qty"])) for i in (state.cart if state else [])
            ]

    def describe_cart(self, session_id: str) -> str:
        """給下單 Agent 看的購物車內容（商品名稱從資料庫讀，不靠 LLM 記）。"""
        lines = self.cart(session_id)
        if not lines:
            return "（空的）"
        with self._session_factory() as db:
            variants = {
                v.id: v
                for v in db.scalars(
                    select(ProductVariant)
                    .options(selectinload(ProductVariant.product))
                    .where(ProductVariant.id.in_([line.variant_id for line in lines]))
                )
            }
        out = []
        for line in lines:
            v = variants.get(line.variant_id)
            if v is None:
                name = "（已刪除的規格）"
            else:
                name = f"{v.product.brand} {v.product.name}（{v.spec}）"
                if not v.product.listed:
                    name += "【已下架，不能下單，請顧客移除】"
            out.append(f"- variant_id {line.variant_id}：{name} x{line.qty}")
        return "\n".join(out)

    def set_cart(self, session_id: str, lines: list[CartLine]) -> None:
        with self._session_factory() as db:
            state = db.get(SessionState, session_id)
            if state is None:
                raise LookupError("找不到這段對話的狀態")
            state.cart = [{"variant_id": line.variant_id, "qty": line.qty} for line in lines]
            db.commit()

    def set_draft(self, session_id: str, draft_order_id: int) -> None:
        with self._session_factory() as db:
            state = db.get(SessionState, session_id)
            if state is None:
                raise LookupError("找不到這段對話的狀態")
            state.draft_order_id = draft_order_id
            db.commit()
