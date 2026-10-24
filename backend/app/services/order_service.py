"""訂單相關的資料存取。

System 1 刻意不做任何商業規則檢查：
- 不驗算金額（總價由 LLM 提供）
- 不檢查商品規格是否存在
- 不檢查權限（誰都能查、誰都能改）
- 不檢查狀態流程（任何狀態都能直接改）
這些檢查會在 System 2 加入，見 docs/03-technical-architecture.md。
"""

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Order, OrderItem, Product, ProductVariant, User


def list_products(db: Session, keyword: str | None = None) -> list[Product]:
    stmt = select(Product).options(selectinload(Product.variants)).order_by(Product.id)
    if keyword:
        like = f"%{keyword}%"
        stmt = stmt.where(
            Product.name.ilike(like)
            | Product.brand.ilike(like)
            | Product.platform.ilike(like)
            | Product.category.ilike(like)
        )
    return list(db.scalars(stmt))


def find_user_by_phone(db: Session, phone: str) -> User | None:
    return db.scalar(select(User).where(User.phone == phone))


def _match_variant(db: Session, product_name: str, version: str) -> ProductVariant | None:
    stmt = (
        select(ProductVariant)
        .join(Product)
        .where(
            Product.name.ilike(f"%{product_name}%"), ProductVariant.version.ilike(f"%{version}%")
        )
    )
    return db.scalars(stmt).first()


def create_order(db: Session, user: User, items: list[dict], total_twd: int | None) -> Order:
    order = Order(user=user, total_twd=total_twd)
    for item in items:
        name = str(item.get("product_name", ""))
        version = str(item.get("version", ""))
        variant = _match_variant(db, name, version)
        order.items.append(
            OrderItem(
                product_name=name,
                version=version,
                qty=int(item.get("qty", 1)),
                variant_id=variant.id if variant else None,
            )
        )
    db.add(order)
    db.commit()
    db.refresh(order)
    return order


def _order_query():
    return select(Order).options(selectinload(Order.items), selectinload(Order.user))


def list_orders(db: Session, phone: str | None = None) -> list[Order]:
    stmt = _order_query().order_by(Order.id.desc())
    if phone:
        stmt = stmt.join(User).where(User.phone == phone)
    return list(db.scalars(stmt))


def get_order(db: Session, order_id: int) -> Order | None:
    return db.scalar(_order_query().where(Order.id == order_id))


def update_order(
    db: Session,
    order: Order,
    status: str | None = None,
    payment_status: str | None = None,
) -> Order:
    if status:
        order.status = status
    if payment_status:
        order.payment_status = payment_status
    db.commit()
    db.refresh(order)
    return order
