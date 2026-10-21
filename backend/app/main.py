from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import catalog, chat
from app.core.config import get_settings

app = FastAPI(
    title="韓國代購代理系統 API",
    version="0.1.0",
    description="System 1 原型：單一 LLM + 基本工具 + SQLite。",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat.router)
app.include_router(catalog.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "system": "system1",
        "model": settings.groq_model,
        "llm_configured": "yes" if settings.groq_api_key else "no",
    }
