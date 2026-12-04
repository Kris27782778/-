"""System 2 的 REST API（工作包 B）。

路由只負責：檢查登入與角色 → 呼叫 services/system2 的商業規則 → 把結果轉成回應格式。
商業規則（計價、狀態流程、權限）一律在 services，這裡不重寫（憲法第四條第 2 款）。
"""

from fastapi import FastAPI

from app.agents.system2.pipeline import NotReadyPipeline
from app.api.system2 import (
    auth,
    chat,
    fx,
    middleware,
    notifications,
    orders,
    payment_proofs,
    product_requests,
    products,
)
from app.core.config import Settings


def register(app: FastAPI, settings: Settings) -> None:
    middleware.install(app, settings)
    # Agent 層接上前先用 NotReadyPipeline；測試可以換成假的 pipeline
    app.state.chat_pipeline = NotReadyPipeline()
    for module in (
        auth,
        chat,
        orders,
        payment_proofs,
        products,
        product_requests,
        fx,
        notifications,
    ):
        app.include_router(module.router)
