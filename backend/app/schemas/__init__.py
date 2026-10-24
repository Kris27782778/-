from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    # System 1 沒有登入：前端用下拉選單模擬「目前是哪位顧客」
    customer_id: int
    messages: list[ChatMessage] = Field(min_length=1)


class ToolCallTrace(BaseModel):
    name: str
    arguments: dict[str, Any]
    result: Any


class ChatResponse(BaseModel):
    reply: str
    tool_calls: list[ToolCallTrace]
    model: str
    latency_ms: int


class VariantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    version: str
    price_krw: int
    price_verified: bool
    weight_g: int | None
    weight_source: str


class ProductOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    brand: str
    platform: str
    category: str
    source_url: str
    checked_at: str
    note: str
    variants: list[VariantOut]


class CustomerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    phone: str


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    product_name: str
    version: str
    qty: int
    variant_id: int | None


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    customer: CustomerOut = Field(validation_alias="user")
    status: str
    payment_status: str
    total_twd: int | None
    created_at: datetime
    items: list[OrderItemOut]
