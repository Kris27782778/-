"""資料表定義。

System 1 只用到技術架構文件中的一部分資料表，欄位也刻意保持寬鬆
（例如訂單狀態是自由字串、品項不強制對應到實際的商品規格）。
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    phone: Mapped[str] = mapped_column(String(20), unique=True)  # 模擬資料
    role: Mapped[str] = mapped_column(String(10), default="customer")


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    brand: Mapped[str] = mapped_column(String(50))
    is_preorder: Mapped[bool] = mapped_column(default=False)
    # 商品來源（憲法第三條第 6 款）：官網公開資訊，必須記錄來源網址與查詢時間
    platform: Mapped[str] = mapped_column(String(30), default="")
    category: Mapped[str] = mapped_column(String(30), default="")
    source_url: Mapped[str] = mapped_column(String(300), default="")
    checked_at: Mapped[str] = mapped_column(String(30), default="")
    note: Mapped[str] = mapped_column(String(300), default="")

    variants: Mapped[list["ProductVariant"]] = relationship(back_populates="product")


class ProductVariant(Base):
    __tablename__ = "product_variants"

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    # 規格：顏色、尺寸、色號或容量（欄位名稱沿用 version，避免更動工具參數）
    version: Mapped[str] = mapped_column(String(80))
    price_krw: Mapped[int] = mapped_column(Integer)
    # 價格尚未經管理者人工確認前一律為 False；System 1 不會檢查這個欄位
    price_verified: Mapped[bool] = mapped_column(default=False)
    weight_g: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weight_source: Mapped[str] = mapped_column(String(50), default="")

    product: Mapped[Product] = relationship(back_populates="variants")


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(30), default="pending_review")
    payment_status: Mapped[str] = mapped_column(String(20), default="unpaid")
    # System 1：總價由 LLM 計算後直接寫入，沒有驗算
    total_twd: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)  # 本地時間

    user: Mapped[User] = relationship()
    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    # System 1：品項名稱照 LLM 給的文字存，對不到商品時 variant_id 為空
    variant_id: Mapped[int | None] = mapped_column(ForeignKey("product_variants.id"), nullable=True)
    product_name: Mapped[str] = mapped_column(String(100))
    version: Mapped[str] = mapped_column(String(50))
    qty: Mapped[int] = mapped_column(Integer)

    order: Mapped[Order] = relationship(back_populates="items")
