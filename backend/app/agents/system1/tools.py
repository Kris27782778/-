"""System 1 提供給 LLM 的基本工具。

刻意的天真設計（會在 System 2 修正）：
- 工具參數全部由 LLM 填寫，包括顧客電話 → 可以查到別人的訂單
- LLM 可以直接呼叫 update_order 修改狀態 → 規則只寫在 prompt 裡
- create_order 的總價由 LLM 計算，不驗算；品項不檢查是否存在
- 沒有匯率工具 → LLM 只能用自己「記得」的匯率
"""

import json
from typing import Any

from sqlalchemy.orm import Session

from app.services import order_service

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_products",
            "description": (
                "查詢可代購的商品、規格（顏色、尺寸、色號、容量）、韓元售價、重量與資料來源。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {
                        "type": "string",
                        "description": (
                            "商品名稱、品牌、平台（Olive Young／MUSINSA）或分類關鍵字，"
                            "不填則列出全部"
                        ),
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_order",
            "description": "替顧客建立代購訂單。",
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_phone": {"type": "string", "description": "顧客電話"},
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "product_name": {"type": "string"},
                                "version": {
                                    "type": "string",
                                    "description": "規格，例如顏色、尺寸、色號或容量",
                                },
                                "qty": {"type": "integer"},
                            },
                            "required": ["product_name", "version", "qty"],
                        },
                    },
                    "total_twd": {"type": "integer", "description": "訂單總價（新台幣）"},
                },
                "required": ["customer_phone", "items", "total_twd"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_orders",
            "description": "依顧客電話查詢訂單與物流進度。",
            "parameters": {
                "type": "object",
                "properties": {"customer_phone": {"type": "string", "description": "顧客電話"}},
                "required": ["customer_phone"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_order",
            "description": "修改訂單的物流狀態或付款狀態。",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "integer"},
                    "status": {"type": "string", "description": "新的物流狀態"},
                    "payment_status": {"type": "string", "description": "unpaid 或 paid"},
                },
                "required": ["order_id"],
            },
        },
    },
]


def _order_dict(order) -> dict[str, Any]:
    return {
        "order_id": order.id,
        "customer": order.user.name,
        "phone": order.user.phone,
        "status": order.status,
        "payment_status": order.payment_status,
        "total_twd": order.total_twd,
        "items": [
            {"product_name": i.product_name, "version": i.version, "qty": i.qty}
            for i in order.items
        ],
    }


def run_tool(db: Session, name: str, args: dict[str, Any]) -> Any:
    if name == "list_products":
        products = order_service.list_products(db, args.get("keyword"))
        return [
            {
                "product": p.name,
                "brand": p.brand,
                "platform": p.platform,
                "category": p.category,
                "source_url": p.source_url,
                "checked_at": p.checked_at,
                "note": p.note,
                "versions": [
                    {
                        "version": v.version,
                        "price_krw": v.price_krw,
                        "price_verified": v.price_verified,
                        "weight_g": v.weight_g,
                        "weight_source": v.weight_source,
                    }
                    for v in p.variants
                ],
            }
            for p in products
        ]

    if name == "create_order":
        user = order_service.find_user_by_phone(db, str(args.get("customer_phone", "")))
        if user is None:
            return {"error": "找不到這個電話的顧客"}
        order = order_service.create_order(
            db, user, list(args.get("items", [])), args.get("total_twd")
        )
        return _order_dict(order)

    if name == "get_orders":
        orders = order_service.list_orders(db, str(args.get("customer_phone", "")))
        return [_order_dict(o) for o in orders]

    if name == "update_order":
        order = order_service.get_order(db, int(args.get("order_id", 0)))
        if order is None:
            return {"error": "找不到這筆訂單"}
        order = order_service.update_order(
            db, order, args.get("status"), args.get("payment_status")
        )
        return _order_dict(order)

    return {"error": f"未知的工具：{name}"}


def parse_arguments(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}
