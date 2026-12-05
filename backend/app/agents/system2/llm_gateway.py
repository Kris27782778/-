"""LLM Gateway：System 2 所有 LLM 呼叫的統一入口。

    gateway = LLMGateway()
    reply = await gateway.complete(LLMRole.AGENT, messages, tools=tool_definitions(specs))
    intent, reply = await gateway.complete_structured(LLMRole.COORDINATOR, messages, Intent)

做四件事：
1. 依角色選模型：模型寫在設定（LLM_*_MODEL、LLM_*_FALLBACK），換模型不用改程式
   （憲法第五條第 5 款）。Groq、Gemini、ATP Token（atp）都走 OpenAI 相容介面，工具呼叫
   只要一套程式；ATP 上的 Gemini（atp-gemini）只有原生介面，由 gemini_native 轉接，只給
   Audit Agent 這種不需要工具的角色用。
2. 自動切換：依序嘗試「主要模型的每一把 key → 備用模型的每一把 key」。遇到額度用完（429）、
   逾時、連線失敗、服務錯誤、key 無效都換下一個；全部失敗才丟出 LLMUnavailable。
3. 結構化輸出驗證：要 JSON 的呼叫一律用 Pydantic 檢查，格式不對就把錯誤告訴模型重來，
   超過次數丟出 StructuredOutputError（憲法第一條第 4 款：不信任 LLM 的輸出）。
4. 紀錄：每次呼叫記下角色、模型、成功與否、token 用量與花費時間（LLMCall）。
   不記錄對話內容與 API key。

API key 只從後端設定讀取（憲法第三條第 4 款）。回覆要先經過 Audit Agent 才給使用者，
所以這裡不做 token 串流：Agent 拿到完整回覆、驗證通過後，聊天 API 才分段送出。
"""

import json
import logging
import re
import time
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol, TypeVar

import openai
from pydantic import BaseModel, ValidationError

from app.agents.system2.gemini_native import GeminiNativeClient
from app.core.config import LLMProvider, ModelRef, Settings, get_settings

logger = logging.getLogger("app.llm")

Message = Mapping[str, Any]  # OpenAI 格式的訊息：{"role": "user", "content": "..."}
T = TypeVar("T", bound=BaseModel)


class LLMRole(StrEnum):
    COORDINATOR = "coordinator"  # 判斷意圖、分派
    AGENT = "agent"  # 報價、下單、查詢、規則、管理 Agent
    AUDIT = "audit"  # Audit Agent（與專責 Agent 不同家，才是獨立驗證）


class LLMUnavailable(Exception):
    """所有模型與 key 都失敗。message 可以給使用者看，不含內部細節。"""

    def __init__(self, role: LLMRole, attempts: Sequence["LLMCall"]) -> None:
        super().__init__("AI 服務暫時無法使用，請稍後再試。")
        self.role = role
        self.attempts = list(attempts)


class StructuredOutputError(Exception):
    """模型多次輸出都不符合指定的格式。"""

    def __init__(self, schema: type[BaseModel], raw_outputs: Sequence[str], errors: Sequence[str]):
        super().__init__(f"AI 輸出不符合 {schema.__name__} 格式")
        self.schema = schema
        self.raw_outputs = list(raw_outputs)
        self.errors = list(errors)


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


@dataclass(frozen=True)
class LLMCall:
    """一次實際送出的 LLM 請求（成功或失敗都記）。"""

    role: LLMRole
    model: ModelRef
    key_slot: str  # primary／backup，不記錄 key 本身
    ok: bool
    latency_ms: int
    usage: Usage = field(default_factory=Usage)
    error: str = ""  # 例如「RateLimitError (429)」


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]  # 解析失敗時是空的 dict，看 arguments_valid
    raw_arguments: str
    arguments_valid: bool
    # 供應商附帶的額外資料。Gemini 3 的 thought_signature 放在這裡，下一輪要原樣送回
    extra_content: dict[str, Any] | None = None


@dataclass(frozen=True)
class LLMResponse:
    content: str
    tool_calls: list[ToolCall]
    model: ModelRef
    usage: Usage
    latency_ms: int
    attempts: list[LLMCall]  # 這次 complete 的所有嘗試，最後一筆是成功的那次

    @property
    def fallback_used(self) -> bool:
        return len(self.attempts) > 1

    def assistant_message(self) -> dict[str, Any]:
        """把這次回覆轉回 OpenAI 格式，接在對話後面（工具呼叫的下一輪要用）。"""
        message: dict[str, Any] = {"role": "assistant", "content": self.content or None}
        if self.tool_calls:
            message["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.raw_arguments},
                    **({"extra_content": call.extra_content} if call.extra_content else {}),
                }
                for call in self.tool_calls
            ]
        return message


class ChatClient(Protocol):
    """openai.AsyncOpenAI 符合這個介面；測試時換成假的。"""

    @property
    def chat(self) -> Any: ...


ClientFactory = Callable[[LLMProvider, str, Settings], ChatClient]


def openai_client_factory(provider: LLMProvider, api_key: str, settings: Settings) -> ChatClient:
    if provider == "atp-gemini":
        return GeminiNativeClient(
            api_key=api_key,
            base_url=settings.atp_gemini_base_url,
            timeout=settings.llm_timeout_seconds,
        )
    base_url = {
        "groq": settings.groq_base_url,
        "gemini": settings.gemini_base_url,
        "atp": settings.atp_base_url,
    }[provider]
    # 重試與換供應商由 Gateway 自己處理，SDK 不要再重試，切換才會快
    return openai.AsyncOpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=settings.llm_timeout_seconds,
        max_retries=0,
    )


def tool_definitions(specs: Iterable[Any]) -> list[dict[str, Any]]:
    """把 mcp_client.ToolSpec 轉成 OpenAI 的 tools 格式。"""
    return [
        {
            "type": "function",
            "function": {
                "name": spec.name,
                "description": spec.description,
                "parameters": spec.input_schema,
            },
        }
        for spec in specs
    ]


def _error_code(exc: Exception) -> str:
    body = getattr(exc, "body", None)
    if isinstance(body, dict) and isinstance(body.get("code"), str):
        return body["code"]
    return ""


def _describe_error(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    code = _error_code(exc)
    detail = " ".join(str(x) for x in (status, code) if x)
    return f"{type(exc).__name__} ({detail})" if detail else type(exc).__name__


# Groq 在伺服器端檢查模型產生的工具參數與 JSON，不符合時回 400
# （tool_use_failed／json_validate_failed）。
# 這是模型這一次產生錯了，不是請求有問題，同一個模型重試一次通常就會好。
RETRY_SAME_ROUTE_CODES = frozenset({"tool_use_failed", "json_validate_failed"})

# Gemini 3 要求每個工具呼叫都帶 thought_signature。別家模型產生的工具呼叫（例如對話中途從
# Groq 切到 Gemini）沒有簽章，依 Gemini 文件用這個值略過檢查。
GEMINI_DUMMY_SIGNATURE = "skip_thought_signature_validator"


def adapt_messages(messages: Sequence[Message], provider: LLMProvider) -> list[dict[str, Any]]:
    """依供應商調整對話裡的工具呼叫：Gemini 補上簽章，Groq 拿掉它不認得的欄位。"""
    out: list[dict[str, Any]] = []
    for message in messages:
        calls = message.get("tool_calls")
        if message.get("role") != "assistant" or not calls:
            out.append(dict(message))
            continue
        adapted = []
        for call in calls:
            call = dict(call)
            if provider == "gemini":
                google = dict((call.get("extra_content") or {}).get("google") or {})
                google.setdefault("thought_signature", GEMINI_DUMMY_SIGNATURE)
                call["extra_content"] = {**(call.get("extra_content") or {}), "google": google}
            else:
                call.pop("extra_content", None)
            adapted.append(call)
        out.append({**message, "tool_calls": adapted})
    return out


def _usage_of(response: Any) -> Usage:
    usage = getattr(response, "usage", None)
    if usage is None:
        return Usage()
    return Usage(
        prompt_tokens=usage.prompt_tokens or 0,
        completion_tokens=usage.completion_tokens or 0,
        total_tokens=usage.total_tokens or 0,
    )


def _parse_tool_call(raw: Any) -> ToolCall:
    raw_arguments = raw.function.arguments or ""
    try:
        arguments = json.loads(raw_arguments) if raw_arguments.strip() else {}
        valid = isinstance(arguments, dict)
    except json.JSONDecodeError:
        arguments, valid = {}, False
    extra = getattr(raw, "extra_content", None)
    if extra is None:
        extra = (getattr(raw, "model_extra", None) or {}).get("extra_content")
    return ToolCall(
        # Gemini 的相容介面有時不給 id，自己補一個，下一輪才對得上工具結果
        id=raw.id or f"call_{uuid.uuid4().hex[:12]}",
        name=raw.function.name,
        arguments=arguments if valid else {},
        raw_arguments=raw_arguments,
        arguments_valid=valid,
        extra_content=extra if isinstance(extra, dict) else None,
    )


_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


def _extract_json(text: str) -> Any:
    text = text.strip()
    fenced = _FENCE.match(text)
    return json.loads(fenced.group(1) if fenced else text)


class LLMGateway:
    def __init__(
        self,
        settings: Settings | None = None,
        client_factory: ClientFactory = openai_client_factory,
        on_call: Callable[[LLMCall], None] | None = None,
    ) -> None:
        """on_call：每次實際送出請求後呼叫，可用來統計用量（例如 KPI 的回應時間）。"""
        self._settings = settings or get_settings()
        self._client_factory = client_factory
        self._on_call = on_call
        self._clients: dict[tuple[str, str], ChatClient] = {}

    # ── 路由 ──

    def _models_for(self, role: LLMRole) -> list[ModelRef]:
        s = self._settings
        primary, fallback = {
            LLMRole.COORDINATOR: (s.llm_coordinator_model, s.llm_coordinator_fallback),
            LLMRole.AGENT: (s.llm_agent_model, s.llm_agent_fallback),
            LLMRole.AUDIT: (s.llm_audit_model, s.llm_audit_fallback),
        }[role]
        return [primary] if fallback == primary else [primary, fallback]

    def _keys_for(self, provider: LLMProvider) -> list[tuple[str, str]]:
        s = self._settings
        keys = {
            "groq": [("primary", s.groq_api_key), ("backup", s.groq_api_key_backup)],
            "gemini": [("primary", s.gemini_api_key), ("backup", s.gemini_api_key_backup)],
            # ATP 的 OpenAI 相容與 Gemini 原生介面用同一把 key
            "atp": [("primary", s.atp_api_key), ("backup", s.atp_api_key_backup)],
            "atp-gemini": [("primary", s.atp_api_key), ("backup", s.atp_api_key_backup)],
        }[provider]
        return [(slot, key) for slot, key in keys if key]

    def routes(self, role: LLMRole) -> list[tuple[ModelRef, str]]:
        """依序要嘗試的（模型, key 位置）。沒有填 key 的供應商直接略過。"""
        return [
            (model, slot)
            for model in self._models_for(role)
            for slot, _ in self._keys_for(model.provider)
        ]

    def _client(self, provider: LLMProvider, slot: str) -> ChatClient:
        key = dict(self._keys_for(provider))[slot]
        cache_key = (provider, slot)
        if cache_key not in self._clients:
            self._clients[cache_key] = self._client_factory(provider, key, self._settings)
        return self._clients[cache_key]

    def _record(self, call: LLMCall) -> None:
        logger.info(
            "role=%s model=%s key=%s ok=%s %dms tokens=%d%s",
            call.role,
            call.model,
            call.key_slot,
            call.ok,
            call.latency_ms,
            call.usage.total_tokens,
            f" error={call.error}" if call.error else "",
        )
        if self._on_call is not None:
            self._on_call(call)

    # ── 呼叫 ──

    async def complete(
        self,
        role: LLMRole,
        messages: Sequence[Message],
        *,
        tools: Sequence[Mapping[str, Any]] | None = None,
        tool_choice: str | Mapping[str, Any] | None = None,
        response_format: Mapping[str, Any] | None = None,
        temperature: float | None = None,
    ) -> LLMResponse:
        """呼叫一次 LLM；失敗時依序換 key、換備用模型。全部失敗丟出 LLMUnavailable。"""
        attempts: list[LLMCall] = []
        routes = [r for route in self.routes(role) for r in (route, route)]
        retry_next = False
        for index, (model, slot) in enumerate(routes):
            # 每條路線排了兩次：第二次只在 tool_use_failed 時才真的送出
            if index % 2 == 1 and not retry_next:
                continue
            retry_next = False
            kwargs: dict[str, Any] = {
                "model": model.model,
                "messages": adapt_messages(messages, model.provider),
                # 一律寫明不串流：ATP Token 的 chat/completions 預設是串流（和 OpenAI 相反），
                # 沒寫會拿到串流格式而解析失敗
                "stream": False,
                "temperature": (
                    self._settings.llm_system2_temperature if temperature is None else temperature
                ),
            }
            if tools:
                kwargs["tools"] = list(tools)
                if tool_choice is not None:
                    kwargs["tool_choice"] = tool_choice
            if response_format is not None:
                kwargs["response_format"] = response_format

            start = time.perf_counter()
            try:
                raw = await self._client(model.provider, slot).chat.completions.create(**kwargs)
                if not raw.choices:
                    raise _EmptyResponse()
            except (openai.APIError, _EmptyResponse) as exc:
                call = LLMCall(
                    role, model, slot, False, _elapsed_ms(start), error=_describe_error(exc)
                )
                attempts.append(call)
                self._record(call)
                retry_next = _error_code(exc) in RETRY_SAME_ROUTE_CODES
                continue

            usage = _usage_of(raw)
            call = LLMCall(role, model, slot, True, _elapsed_ms(start), usage)
            attempts.append(call)
            self._record(call)
            message = raw.choices[0].message
            return LLMResponse(
                content=message.content or "",
                tool_calls=[_parse_tool_call(t) for t in message.tool_calls or []],
                model=model,
                usage=usage,
                latency_ms=call.latency_ms,
                attempts=attempts,
            )
        raise LLMUnavailable(role, attempts)

    async def complete_structured(
        self,
        role: LLMRole,
        messages: Sequence[Message],
        schema: type[T],
        *,
        temperature: float | None = 0.0,
    ) -> tuple[T, LLMResponse]:
        """要求模型只輸出符合 schema 的 JSON，用 Pydantic 檢查；不符合就附上錯誤重來。"""
        instruction = (
            "只輸出一個 JSON 物件，不要有其他文字，格式必須符合這個 JSON Schema：\n"
            + json.dumps(schema.model_json_schema(), ensure_ascii=False)
        )
        conversation: list[Message] = [*messages, {"role": "system", "content": instruction}]
        raw_outputs: list[str] = []
        errors: list[str] = []
        for _ in range(max(1, self._settings.llm_structured_max_attempts)):
            response = await self.complete(
                role,
                conversation,
                response_format={"type": "json_object"},
                temperature=temperature,
            )
            raw_outputs.append(response.content)
            try:
                return schema.model_validate(_extract_json(response.content)), response
            except (json.JSONDecodeError, ValidationError) as exc:
                error = str(exc)[:500]
                errors.append(error)
                logger.warning("role=%s 輸出不符合 %s：%s", role, schema.__name__, error)
                conversation = [
                    *conversation,
                    {"role": "assistant", "content": response.content},
                    {
                        "role": "user",
                        "content": f"上一次的輸出不符合格式：{error}\n請只輸出修正後的 JSON。",
                    },
                ]
        raise StructuredOutputError(schema, raw_outputs, errors)


class _EmptyResponse(Exception):
    """供應商回傳成功，但沒有任何內容。"""


def _elapsed_ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)
