"""System 2 的 REST API（工作包 B）。

路由只負責：檢查登入與角色 → 呼叫 services/system2 的商業規則 → 把結果轉成回應格式。
商業規則（計價、狀態流程、權限）一律在 services，這裡不重寫（憲法第四條第 2 款）。
"""

from fastapi import FastAPI

from app.agents.system2.pipeline import ChatPipeline, NotReadyPipeline
from app.api.system2 import (
    admin_quotes,
    audit_logs,
    auth,
    batches,
    charges,
    chat,
    dashboard,
    exceptions,
    fx,
    middleware,
    notifications,
    orders,
    payment_proofs,
    product_requests,
    products,
    quote_links,
    rules,
    storefront,
)
from app.core.config import Settings


def register(app: FastAPI, settings: Settings) -> None:
    middleware.install(app, settings)
    app.state.chat_pipeline = build_chat_pipeline(settings)
    app.state.page_text_extractor = build_page_text_extractor(settings)
    for module in (
        auth,
        chat,
        exceptions,
        orders,
        charges,
        payment_proofs,
        products,
        storefront,
        product_requests,
        fx,
        notifications,
        admin_quotes,
        quote_links,
        dashboard,
        batches,
        audit_logs,
        rules,
    ):
        app.include_router(module.router)


def build_chat_pipeline(settings: Settings) -> ChatPipeline:
    """有填 LLM key 才接上 Agent；沒有 key 時照實回覆「建置中」，不產生任何卡片或金額。

    測試可以把 app.state.chat_pipeline 換成假的 pipeline。
    """
    if not (settings.atp_api_key or settings.groq_api_key or settings.gemini_api_key):
        return NotReadyPipeline()
    from app.agents.system2.graph import AgentPipeline
    from app.db_system2 import SessionLocal

    return AgentPipeline.from_settings(settings, SessionLocal)


def build_page_text_extractor(settings: Settings):  # type: ignore[no-untyped-def]
    """新增商品表單的「貼上頁面文字整理」。沒有 LLM key 時照實回覆尚未設定。

    測試可以把 app.state.page_text_extractor 換成假的。
    """
    from app.agents.system2.page_text import NotReadyExtractor, PageTextExtractor

    if not (settings.atp_api_key or settings.groq_api_key or settings.gemini_api_key):
        return NotReadyExtractor()
    from app.agents.system2.llm_gateway import LLMGateway

    return PageTextExtractor(LLMGateway(settings))
