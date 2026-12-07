"""商業規則的例外。API 層建議對應的 HTTP 狀態碼寫在各類別的 http_status。

message 是給使用者看的中文說明，不含內部資料（成本、毛利、除數）。
"""

from typing import Any


class BusinessError(Exception):
    """所有商業規則例外的基底。"""

    http_status = 400
    code = "business_rule"

    def __init__(self, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


class NotFound(BusinessError):
    http_status = 404
    code = "not_found"


class PermissionDenied(BusinessError):
    """沒有權限：角色不對，或不是資料擁有者。"""

    http_status = 403
    code = "permission_denied"


class InvalidTransition(BusinessError):
    """訂單或詢價的狀態變更不合法（跳關、倒退、狀態不對）。"""

    http_status = 409
    code = "invalid_transition"


class ValidationFailed(BusinessError):
    """輸入不符合規則，例如退回沒寫原因、毛利率超出範圍。"""

    http_status = 422
    code = "validation_failed"


class CannotQuote(BusinessError):
    """無法報價：價格未經管理者確認、沒有重量、沒有除數。"""

    http_status = 409
    code = "cannot_quote"


class PriceChanged(BusinessError):
    """接單重算的金額和顧客確認的不同，只能退回讓顧客重新確認。"""

    http_status = 409
    code = "price_changed"


class TermsChanged(BusinessError):
    """接單時超重補款條件和顧客確認時不同（商品管理改過），只能退回讓顧客重新確認。"""

    http_status = 409
    code = "terms_changed"


class BelowCost(BusinessError):
    """自訂售價低於成本（毛利為負）。管理者要再確認一次（allow_below_cost）才能存。"""

    http_status = 409
    code = "below_cost"


class AlreadyExists(BusinessError):
    """要建立的資料已經存在，例如註冊的帳號有人用了。"""

    http_status = 409
    code = "already_exists"
