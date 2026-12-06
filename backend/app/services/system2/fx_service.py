"""採購除數：管理者參考 Creatrip 匯率確認當天的除數並鎖定。

規則（2026-12-01 確認）：
- 顧客詢價用「最近一次」確認的除數算預估價，卡片標出確認時間（C7：不拿文件範例當今天的匯率）。
- 管理者接單（鎖價）時必須用「當日」確認的除數，當日以台灣時間計算。
"""

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.system2 import FxDivisor
from app.services.system2.errors import CannotQuote, ValidationFailed
from app.services.system2.permission_service import Action, Actor, require

# 台灣沒有日光節約時間，用固定 UTC+8 即可（Windows 不一定有 tz 資料庫）
TAIPEI = timezone(timedelta(hours=8), name="Asia/Taipei")

# 合理範圍：韓元兌台幣的除數多年來約在 35～45 之間，超出很可能是打錯
DIVISOR_MIN = Decimal("20")
DIVISOR_MAX = Decimal("60")


def taipei_date(moment: datetime) -> date:
    if moment.tzinfo is None:  # SQLite 讀回來可能沒有時區，資料一律以 UTC 存
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(TAIPEI).date()


def is_confirmed_today(divisor: FxDivisor, now: datetime | None = None) -> bool:
    return taipei_date(divisor.confirmed_at) == taipei_date(now or datetime.now(UTC))


def get_latest_divisor(db: Session) -> FxDivisor | None:
    return db.scalar(
        select(FxDivisor).order_by(FxDivisor.confirmed_at.desc(), FxDivisor.id.desc()).limit(1)
    )


def list_divisors(db: Session, actor: Actor, limit: int = 30) -> list[FxDivisor]:
    """除數的確認紀錄（新到舊）。除數屬於內部成本，只有管理者能看（C5、C7）。"""
    require(actor, Action.VIEW_INTERNAL_COST)
    return list(
        db.scalars(
            select(FxDivisor)
            .order_by(FxDivisor.confirmed_at.desc(), FxDivisor.id.desc())
            .limit(max(1, min(limit, 200)))
        )
    )


def require_latest_divisor(db: Session) -> FxDivisor:
    """詢價用：最近一次確認的除數。從來沒有確認過就不能報價。"""
    divisor = get_latest_divisor(db)
    if divisor is None:
        raise CannotQuote("管理者尚未設定採購除數，暫時無法報價")
    return divisor


def require_today_divisor(db: Session, now: datetime | None = None) -> FxDivisor:
    """接單鎖價用：一定要是當日確認的除數。"""
    divisor = get_latest_divisor(db)
    if divisor is None or not is_confirmed_today(divisor, now):
        raise CannotQuote("今天還沒確認採購除數，請先確認當日除數再接單")
    return divisor


def confirm_divisor(
    db: Session,
    actor: Actor,
    value: Decimal,
    source: str,
    source_rate: Decimal | None = None,
) -> FxDivisor:
    """管理者確認並鎖定除數。同一天可以重新確認，以最後一次為準（舊的保留紀錄）。"""
    require(actor, Action.CONFIRM_DIVISOR)
    value = Decimal(value)
    if not DIVISOR_MIN <= value <= DIVISOR_MAX:
        raise ValidationFailed(f"除數 {value} 不在合理範圍（{DIVISOR_MIN}～{DIVISOR_MAX}），請確認")
    if not source.strip():
        raise ValidationFailed("請填寫除數的來源，例如「Creatrip 機場換錢」")
    divisor = FxDivisor(
        value=value.quantize(Decimal("0.001")),
        source=source.strip(),
        source_rate=source_rate,
        confirmed_by=actor.id,
    )
    db.add(divisor)
    db.commit()
    db.refresh(divisor)
    return divisor
