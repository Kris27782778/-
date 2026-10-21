from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    # LLM（Groq）
    groq_api_key: str = ""
    # 選填：主要 key 遇到用量上限（429）時改用這把
    groq_api_key_backup: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    llm_temperature: float = 0.7
    llm_max_tool_rounds: int = 5

    # System 1 的天真設計：只把最近幾則訊息送給 LLM
    context_window_messages: int = 8

    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'app.db').as_posix()}"
    cors_origins: list[str] = ["http://localhost:3000"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
