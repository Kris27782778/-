from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import Settings, get_settings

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
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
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
        # System 2 的路由在各層完成後陸續掛上

        @app.get("/api/health")
        def health() -> dict[str, str]:
            return {
                "status": "ok",
                "system": "system2",
                "coordinator_model": str(settings.llm_coordinator_model),
                "agent_model": str(settings.llm_agent_model),
                "audit_model": str(settings.llm_audit_model),
                "groq_configured": "yes" if settings.groq_api_key else "no",
                "gemini_configured": "yes" if settings.gemini_api_key else "no",
            }

    return app


app = create_app()
