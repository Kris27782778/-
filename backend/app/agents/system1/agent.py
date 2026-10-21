"""System 1：單一 LLM + 基本工具的天真代理。

整個流程：使用者輸入 → LLM（規則寫在 system prompt）→ 工具 / 資料庫 → 回覆。
沒有 MCP、沒有多代理、沒有 Audit Agent。發現的錯誤請記錄到
docs/verification-log-v1.md，不要在這裡修正（見專案憲法第二條）。
"""

import json
import time
from functools import lru_cache
from pathlib import Path

from groq import Groq, RateLimitError
from sqlalchemy.orm import Session

from app.agents.system1.tools import TOOL_DEFINITIONS, parse_arguments, run_tool
from app.core.config import BACKEND_DIR, get_settings
from app.models import User
from app.schemas import ChatMessage, ChatResponse, ToolCallTrace

PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "system1.md"
DATA_DIR = BACKEND_DIR / "data"


class LLMNotConfiguredError(RuntimeError):
    pass


@lru_cache
def _clients() -> tuple[Groq, ...]:
    """主要 key 在前，備用 key（有設定才加）在後。"""
    settings = get_settings()
    if not settings.groq_api_key:
        raise LLMNotConfiguredError("尚未設定 GROQ_API_KEY，請在 backend/.env 填入。")
    keys = [settings.groq_api_key, settings.groq_api_key_backup]
    return tuple(Groq(api_key=k) for k in keys if k)


def _complete(**kwargs):
    """呼叫 Groq；遇到用量上限（429）就換下一把 key，全部用完才拋出錯誤。"""
    clients = _clients()
    for i, client in enumerate(clients):
        try:
            return client.chat.completions.create(**kwargs)
        except RateLimitError:
            if i == len(clients) - 1:
                raise


def build_system_prompt(customer: User) -> str:
    template = PROMPT_PATH.read_text(encoding="utf-8")
    return template.format(
        customer_name=customer.name,
        customer_phone=customer.phone,
        pricing=(DATA_DIR / "pricing.md").read_text(encoding="utf-8"),
        rules=(DATA_DIR / "rules.md").read_text(encoding="utf-8"),
    )


def chat(db: Session, customer: User, history: list[ChatMessage]) -> ChatResponse:
    settings = get_settings()
    started = time.perf_counter()

    # 天真的上下文管理：只取最近 N 則訊息，較早的內容直接丟掉
    recent = history[-settings.context_window_messages :]
    messages: list[dict] = [{"role": "system", "content": build_system_prompt(customer)}]
    messages += [{"role": m.role, "content": m.content} for m in recent]

    traces: list[ToolCallTrace] = []
    reply = ""
    for _ in range(settings.llm_max_tool_rounds):
        response = _complete(
            model=settings.groq_model,
            messages=messages,
            tools=TOOL_DEFINITIONS,
            tool_choice="auto",
            temperature=settings.llm_temperature,
        )
        message = response.choices[0].message
        if not message.tool_calls:
            reply = message.content or ""
            break

        messages.append(
            {
                "role": "assistant",
                "content": message.content or "",
                "tool_calls": [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {
                            "name": call.function.name,
                            "arguments": call.function.arguments,
                        },
                    }
                    for call in message.tool_calls
                ],
            }
        )
        for call in message.tool_calls:
            args = parse_arguments(call.function.arguments)
            result = run_tool(db, call.function.name, args)
            traces.append(ToolCallTrace(name=call.function.name, arguments=args, result=result))
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(result, ensure_ascii=False, default=str),
                }
            )
    else:
        reply = "（已達工具呼叫次數上限，請換個方式再問一次。）"

    return ChatResponse(
        reply=reply,
        tool_calls=traces,
        model=settings.groq_model,
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
