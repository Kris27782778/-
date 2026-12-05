import logging
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

DESCRIPTIONS = {
    "system1": "System 1 原型：單一 LLM + 基本工具 + SQLite。",
    "system2": "System 2：Coordinator + 專責 Agent + Audit Agent + MCP Servers。",
}


def create_app(settings: Settings | None = None) -> FastAPI:
    """依 AGENT_MODE 組裝 System 1 或 System 2 的 API。

    兩個系統的程式與資料庫完全分開；System 1 的程式不因 System 2 而修改（憲法第二條第 2、3 款）。
    """
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if settings.agent_mode == "system2" and settings.system2_auto_seed:
            # 組員 pull 後直接啟動就有一樣的資料表與模擬資料
            from app.seed_system2 import init_db

            init_db()
        yield

    app = FastAPI(
        title="韓國代購代理系統 API",
        version="0.2.0",
        description=DESCRIPTIONS[settings.agent_mode],
        lifespan=lifespan,
    )
    if settings.agent_mode == "system1":
        from app.api import catalog, chat

        app.include_router(chat.router)
        app.include_router(catalog.router)

        @app.get("/api/health")
        def health() -> dict[str, str]:
            return {
                "status": "ok",
                "system": "system1",
                "model": settings.groq_model,
                "llm_configured": "yes" if settings.groq_api_key else "no",
            }

    else:
        from app.api import system2

        if not settings.jwt_secret:
            logger.warning("沒有設定 JWT_SECRET，改用隨機密鑰：後端重啟後所有人都要重新登入")
            settings = settings.model_copy(update={"jwt_secret": secrets.token_urlsafe(32)})
        app.state.settings = settings
        system2.register(app, settings)

        @app.get("/api/health")
        def health() -> dict[str, str]:
            return {
                "status": "ok",
                "system": "system2",
                "coordinator_model": str(settings.llm_coordinator_model),
                "agent_model": str(settings.llm_agent_model),
                "audit_model": str(settings.llm_audit_model),
                "atp_configured": "yes" if settings.atp_api_key else "no",
                "groq_configured": "yes" if settings.groq_api_key else "no",
                "gemini_configured": "yes" if settings.gemini_api_key else "no",
            }

    # CORS 最後加，才會在最外層：速率限制擋下的 429 也帶 CORS 標頭，前端才讀得到錯誤訊息
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        # System 2 用 cookie 登入，前端 fetch 要帶 credentials；System 1 維持原樣
        allow_credentials=settings.agent_mode == "system2",
        allow_methods=["*"],
        allow_headers=["*"],
    )
    return app


app = create_app()
