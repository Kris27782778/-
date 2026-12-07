"""權限檢查：這個人能不能做這件事、能不能看這筆資料。

規則（2026-12-01 確認）：只有顧客與管理者兩種角色，管理者不分等級。
- 顧客只能看、只能操作自己的資料。
- 改訂單狀態、鎖價、改除數、改設定、看內部成本只有管理者能做。

這裡是純函式，不查資料庫：呼叫端先查出資料擁有者（owner_id）再傳進來。
verify-mcp 的 check_permission 與 B 的 API 都呼叫 check()／require()。
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from app.schemas.system2.enums import Role
from app.services.system2.errors import PermissionDenied


class Actor(Protocol):
    """目前登入的使用者。models.User 就符合；身分一律來自 JWT，不讓 LLM 填。"""

    @property
    def id(self) -> int: ...

    @property
    def role(self) -> Role: ...


class Action(StrEnum):
    # 本人或管理者
    VIEW_ORDER = "view_order"
    CANCEL_ORDER = "cancel_order"
    VIEW_PAYMENT_PROOF = "view_payment_proof"
    VIEW_PRODUCT_REQUEST = "view_product_request"
    # 只有本人（顧客自己的動作，管理者也不能代按）
    CREATE_DRAFT_ORDER = "create_draft_order"
    CONFIRM_ORDER = "confirm_order"
    RECONFIRM_ORDER = "reconfirm_order"
    SUBMIT_PAYMENT_PROOF = "submit_payment_proof"
    SUBMIT_PRODUCT_REQUEST = "submit_product_request"
    READ_NOTIFICATION = "read_notification"
    RESPOND_ADJUSTMENT = "respond_adjustment"  # 部分缺貨的修改：接受或整筆取消（docs/11 第 3.2 節）
    # 只有管理者
    LIST_ALL_ORDERS = "list_all_orders"
    REVIEW_ORDER = "review_order"  # 接單（鎖價）或退回
    UPDATE_ORDER_STATUS = "update_order_status"
    REVIEW_PAYMENT_PROOF = "review_payment_proof"
    RECORD_BALANCE = "record_balance"
    CONFIRM_DIVISOR = "confirm_divisor"
    MANAGE_PRODUCTS = "manage_products"
    HANDLE_PRODUCT_REQUEST = "handle_product_request"
    UPDATE_SETTINGS = "update_settings"
    VIEW_INTERNAL_COST = "view_internal_cost"  # 除數、成本、毛利（C5）
    VIEW_AUDIT_LOGS = "view_audit_logs"
    MANAGE_ADMIN_QUOTES = "manage_admin_quotes"  # 管理者報價（AI 報價助手）
    RECORD_WEIGHT = "record_weight"  # 記錄實際重量（docs/10 第 2 節）
    DECIDE_CHARGE = "decide_charge"  # 確認或不收超重補款（docs/10 第 3.3 節）
    HANDLE_EXCEPTION = "handle_exception"  # 缺貨取消、部分缺貨、退款、未取貨（docs/11 第 3 節）
    MANAGE_BATCH = "manage_batch"  # 集運批次：建立、寄出、結算（docs/11 第 4 節）


OWNER_OR_SELLER = frozenset(
    {
        Action.VIEW_ORDER,
        Action.CANCEL_ORDER,
        Action.VIEW_PAYMENT_PROOF,
        Action.VIEW_PRODUCT_REQUEST,
    }
)
OWNER_ONLY = frozenset(
    {
        Action.CREATE_DRAFT_ORDER,
        Action.CONFIRM_ORDER,
        Action.RECONFIRM_ORDER,
        Action.SUBMIT_PAYMENT_PROOF,
        Action.SUBMIT_PRODUCT_REQUEST,
        Action.READ_NOTIFICATION,
        Action.RESPOND_ADJUSTMENT,
    }
)
SELLER_ONLY = frozenset(set(Action) - OWNER_OR_SELLER - OWNER_ONLY)


@dataclass(frozen=True)
class PermissionResult:
    allowed: bool
    reason: str = ""


def check(actor: Actor, action: Action, owner_id: int | None = None) -> PermissionResult:
    """判斷 actor 能不能對 owner_id 擁有的資料做 action。

    需要資料擁有者的動作，owner_id 沒給一律拒絕（寧可擋錯，不可放錯）。
    """
    is_seller = actor.role == Role.SELLER

    if action in SELLER_ONLY:
        if is_seller:
            return PermissionResult(True)
        return PermissionResult(False, "這個操作只有管理者可以執行")

    if owner_id is None:
        return PermissionResult(False, "缺少資料擁有者，無法確認權限")
    is_owner = actor.id == owner_id

    if action in OWNER_ONLY:
        if is_owner and not is_seller:
            return PermissionResult(True)
        return PermissionResult(False, "只能操作自己的資料")

    # OWNER_OR_SELLER
    if is_owner or is_seller:
        return PermissionResult(True)
    return PermissionResult(False, "只能查看自己的資料")


def require(actor: Actor, action: Action, owner_id: int | None = None) -> None:
    """沒有權限就丟出 PermissionDenied。"""
    result = check(actor, action, owner_id)
    if not result.allowed:
        raise PermissionDenied(result.reason, action=str(action))
