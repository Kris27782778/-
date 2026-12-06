from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]

# atp：ATP Token 閘道的 OpenAI 相容介面（GPT 系列）
# atp-gemini：同一個閘道的 Gemini 原生介面（Gemini 在 ATP 上不走 OpenAI 相容介面）
LLMProvider = Literal["groq", "gemini", "atp", "atp-gemini"]


class ModelRef(BaseModel):
    """某個 LLM 角色要用的供應商與模型。

    設定寫法為 `供應商:模型`，例如 `groq:openai/gpt-oss-120b`。
    """

    provider: LLMProvider
    model: str

    @classmethod
    def parse(cls, value: "str | ModelRef | dict") -> "ModelRef":
        if isinstance(value, ModelRef):
            return value
        if isinstance(value, dict):
            return cls.model_validate(value)
        provider, sep, model = value.partition(":")
        if not sep or not model:
            raise ValueError(f"模型設定格式應為「供應商:模型」，收到：{value!r}")
        return cls(provider=provider.strip(), model=model.strip())  # type: ignore[arg-type]

    def __str__(self) -> str:
        return f"{self.provider}:{self.model}"


# NoDecode：環境變數是「供應商:模型」字串，不是 JSON
ModelSetting = Annotated[ModelRef, NoDecode]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    # 切換 System 1／System 2（憲法第二條第 3 款：System 2 完成後 System 1 仍要能執行）
    agent_mode: Literal["system1", "system2"] = "system1"

    # ── LLM 金鑰（只放在 backend/.env，憲法第三條第 4 款）──
    groq_api_key: str = ""
    # 選填：主要 key 遇到用量上限（429）時改用這把
    groq_api_key_backup: str = ""
    gemini_api_key: str = ""
    # ATP Token（老師提供）：一把 key 呼叫多家模型，System 2 預設用它
    atp_api_key: str = ""
    # 選填：ATP 主要 key 失敗時改用這把
    atp_api_key_backup: str = ""

    # ── System 1 ──
    groq_model: str = "openai/gpt-oss-120b"
    llm_temperature: float = 0.7
    llm_max_tool_rounds: int = 5
    # System 1 的天真設計：只把最近幾則訊息送給 LLM
    context_window_messages: int = 8
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'app.db').as_posix()}"

    # ── System 2：各角色的模型（供應商:模型）。主要供應商失敗時改用 fallback ──
    # 選「能用就好」的便宜模型（2026-12-05 實測與比價，見 CLAUDE.md）；不用中國廠商的模型
    llm_coordinator_model: ModelSetting = ModelRef(provider="atp", model="gpt-5.6-luna")
    llm_coordinator_fallback: ModelSetting = ModelRef(provider="atp", model="gpt-6.1-terra")
    llm_agent_model: ModelSetting = ModelRef(provider="atp", model="gpt-5.6-luna")
    llm_agent_fallback: ModelSetting = ModelRef(provider="atp", model="gpt-6.1-terra")
    # Audit Agent 用與專責 Agent 不同家的模型（GPT ↔ Gemini），才是獨立驗證
    llm_audit_model: ModelSetting = ModelRef(provider="atp-gemini", model="gemini-3-5-flash-lite")
    llm_audit_fallback: ModelSetting = ModelRef(provider="atp-gemini", model="gemini-3-5-flash")

    # ── System 2：LLM Gateway（app/agents/system2/llm_gateway.py）──
    # 兩家都走 OpenAI 相容介面，同一套程式處理工具呼叫
    groq_base_url: str = "https://api.groq.com/openai/v1"
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    atp_base_url: str = "https://api.atptoken.ai/v1"
    atp_gemini_base_url: str = "https://api.atptoken.ai/v1beta"
    # 選填：Gemini 主要 key 失敗時改用這把
    gemini_api_key_backup: str = ""
    llm_timeout_seconds: float = 30.0
    # 報價、規則這類回答要穩定，溫度比 System 1 低
    llm_system2_temperature: float = 0.2
    # 結構化輸出（JSON）格式不對時，最多呼叫幾次（含第一次）
    llm_structured_max_attempts: int = 2
    # 專責 Agent 最多帶幾則對話紀錄給 LLM；購物車另外存在 session_state，不靠對話紀錄
    agent_history_messages: int = 8
    # 專責 Agent 一輪對話最多呼叫幾輪工具，避免無限迴圈
    agent_max_tool_rounds: int = 6
    # Audit Agent 什麼時候叫 AI 檢查（程式檢查每次都做）：
    # auto＝規則問答、查不到商品、有可疑指令時；always＝每次；never＝都不叫
    audit_llm_mode: Literal["auto", "always", "never"] = "auto"

    # ── System 2：資料庫。透過 DATABASE_URL 切換，Demo 用 SQLite，正式環境換 PostgreSQL ──
    # 與 System 1 的資料庫分開，System 1 的資料表與資料完全不受影響
    system2_database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'system2.db').as_posix()}"
    # 後端啟動時自動更新資料表，空的資料庫填入模擬資料（app/seed_system2.py）
    system2_auto_seed: bool = True

    # ── System 2：登入 ──
    # 簽發 JWT 用的密鑰，放在 .env。沒設定時每次啟動隨機產生（重啟後要重新登入），只適合開發
    jwt_secret: str = ""
    jwt_expire_minutes: int = 480
    # 正式環境走 HTTPS 時改成 true，cookie 才只會經由 HTTPS 傳送
    cookie_secure: bool = False
    # Demo 用快速登入：登入頁列出帳號，點一下就登入、不用密碼。正式環境必須是 false
    demo_quick_login: bool = False

    # ── System 2：上傳檔案（匯款截圖）。資料夾不進 git，只有本人與管理者看得到 ──
    system2_upload_dir: Path = BACKEND_DIR / "data" / "uploads"
    payment_proof_max_mb: int = 5
    # 管理者上傳的商品圖片（商品牆顯示，登入者都看得到）
    product_image_max_mb: int = 5

    # ── System 2：速率限制（每分鐘請求次數）。有登入依使用者計算，沒登入依 IP ──
    rate_limit_per_minute: int = 120
    # 登入另外依 IP 限制，防止猜密碼
    login_rate_limit_per_minute: int = 10
    # 註冊依 IP 限制，避免被大量建立帳號
    register_rate_limit_per_minute: int = 3
    # 確認連結的查詢與確認依使用者限制，避免猜連結
    quote_link_rate_limit_per_minute: int = 20
    # 聊天會呼叫 LLM，另外依使用者限制，避免一個人把額度用完
    chat_rate_limit_per_minute: int = 20

    cors_origins: list[str] = ["http://localhost:3000"]

    # ── System 2：MCP Server（工作包 C）──
    # 後端呼叫 MCP 工具時，把「目前是誰」簽成短時效的通行證放在 _meta 傳過去，LLM 看不到也填不了。
    # 沒設定時沿用 JWT_SECRET；兩個都沒設定時 MCP Server 拒絕啟動（各行程的隨機密鑰對不起來）
    mcp_internal_secret: str = ""
    mcp_token_ttl_seconds: int = 300
    mcp_host: str = "127.0.0.1"
    mcp_product_port: int = 8101
    mcp_pricing_port: int = 8102
    mcp_fx_port: int = 8103
    mcp_order_port: int = 8104
    mcp_rules_port: int = 8105
    mcp_verify_port: int = 8106

    # ── System 2：規則檢索（rules-rag-mcp）──
    # 小型多語言 embedding 模型用 ONNX Runtime 執行、不裝 PyTorch（2026-12-03 組內決定）
    rag_documents: list[str] = ["rules.md", "pricing.md"]  # 在 backend/data/ 裡
    rag_embedding_model: str = "intfloat/multilingual-e5-small"  # Hugging Face 上的名稱
    rag_onnx_file: str = "onnx/model.onnx"
    rag_tokenizer_file: str = "onnx/tokenizer.json"
    rag_pooling: Literal["mean", "cls"] = "mean"  # e5 用 mean；bge 系列用 cls
    # multilingual-e5 系列一定要加前綴，不加檢索效果會明顯變差
    rag_query_prefix: str = "query: "
    rag_passage_prefix: str = "passage: "
    # 模型檔第一次執行時下載到這裡。預設放在專案外，避免進 git 或被 OneDrive 等同步上傳
    rag_model_dir: Path = Path.home() / ".cache" / "cherrypick" / "models"
    # auto：Chroma 能載入就用，不能（例如 Windows 應用程式控制擋住 grpc）就改用記憶體內比對
    rag_vector_store: Literal["auto", "chroma", "memory"] = "auto"

    @field_validator(
        "llm_coordinator_model",
        "llm_coordinator_fallback",
        "llm_agent_model",
        "llm_agent_fallback",
        "llm_audit_model",
        "llm_audit_fallback",
        mode="before",
    )
    @classmethod
    def _parse_model_ref(cls, value: "str | ModelRef | dict") -> ModelRef:
        return ModelRef.parse(value)


@lru_cache
def get_settings() -> Settings:
    return Settings()
