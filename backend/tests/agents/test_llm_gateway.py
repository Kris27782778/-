"""LLM Gateway：依角色選模型、自動切換、結構化輸出驗證、用量紀錄。

用假的 client，不呼叫真的 LLM，也不需要 API key。
"""

import asyncio
from types import SimpleNamespace
from typing import Any

import httpx2
import openai
import pytest
from pydantic import BaseModel, Field

from app.agents.system2.llm_gateway import (
    GEMINI_DUMMY_SIGNATURE,
    LLMCall,
    LLMGateway,
    LLMRole,
    LLMUnavailable,
    StructuredOutputError,
    adapt_messages,
    tool_definitions,
)
from app.core.config import Settings
from app.mcp_client import ToolSpec

REQUEST = httpx2.Request("POST", "https://llm.test/v1/chat/completions")


def rate_limited() -> openai.RateLimitError:
    return openai.RateLimitError(
        "rate limited", response=httpx2.Response(429, request=REQUEST), body=None
    )


def completion(content: str = "", tool_calls: list | None = None, tokens: int = 30) -> Any:
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message)],
        usage=SimpleNamespace(prompt_tokens=tokens - 10, completion_tokens=10, total_tokens=tokens),
    )


def tool_call(name: str, arguments: str, call_id: str | None = "call_1") -> Any:
    return SimpleNamespace(id=call_id, function=SimpleNamespace(name=name, arguments=arguments))


class FakeClient:
    """依序回傳 outcomes 裡的結果；是例外就丟出。"""

    def __init__(self, *outcomes: Any) -> None:
        self.outcomes = list(outcomes)
        self.requests: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=self)

    async def create(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def make_gateway(clients: dict[tuple[str, str], FakeClient], **settings: Any):
    """clients 的 key 是 (供應商, api_key)。"""
    base = {
        "_env_file": None,
        "groq_api_key": "groq-1",
        "gemini_api_key": "gemini-1",
        "llm_agent_model": "groq:openai/gpt-oss-120b",
        "llm_agent_fallback": "gemini:gemini-3.5-flash",
    }
    calls: list[LLMCall] = []
    gateway = LLMGateway(
        Settings(**(base | settings)),
        client_factory=lambda provider, key, _s: clients[(provider, key)],
        on_call=calls.append,
    )
    return gateway, calls


USER = [{"role": "user", "content": "MUCENT 背心多少錢？"}]


def run(coro):
    return asyncio.run(coro)


def test_uses_primary_model_from_settings():
    groq = FakeClient(completion("您好"))
    gateway, calls = make_gateway({("groq", "groq-1"): groq})

    reply = run(gateway.complete(LLMRole.AGENT, USER))

    assert reply.content == "您好"
    assert str(reply.model) == "groq:openai/gpt-oss-120b"
    assert groq.requests[0]["model"] == "openai/gpt-oss-120b"
    assert groq.requests[0]["temperature"] == 0.2
    assert not reply.fallback_used
    assert reply.usage.total_tokens == 30
    assert [c.ok for c in calls] == [True]


def test_switches_to_other_provider_when_rate_limited():
    groq = FakeClient(rate_limited())
    gemini = FakeClient(completion("備用回覆"))
    gateway, calls = make_gateway({("groq", "groq-1"): groq, ("gemini", "gemini-1"): gemini})

    reply = run(gateway.complete(LLMRole.AGENT, USER))

    assert reply.content == "備用回覆"
    assert reply.model.provider == "gemini"
    assert reply.fallback_used
    assert [(c.model.provider, c.ok, c.error) for c in calls] == [
        ("groq", False, "RateLimitError (429)"),
        ("gemini", True, ""),
    ]


def test_tries_backup_key_before_other_provider():
    primary = FakeClient(rate_limited())
    backup = FakeClient(completion("備用 key"))
    gateway, calls = make_gateway(
        {("groq", "groq-1"): primary, ("groq", "groq-2"): backup, ("gemini", "gemini-1"): None},
        groq_api_key_backup="groq-2",
    )

    reply = run(gateway.complete(LLMRole.AGENT, USER))

    assert reply.model.provider == "groq"
    assert [c.key_slot for c in calls] == ["primary", "backup"]


@pytest.mark.parametrize(
    "error",
    [
        openai.APIConnectionError(request=REQUEST),
        openai.APITimeoutError(request=REQUEST),
        openai.InternalServerError(
            "down", response=httpx2.Response(503, request=REQUEST), body=None
        ),
        openai.AuthenticationError(
            "bad key", response=httpx2.Response(401, request=REQUEST), body=None
        ),
    ],
)
def test_other_failures_also_switch(error):
    gateway, _ = make_gateway(
        {
            ("groq", "groq-1"): FakeClient(error),
            ("gemini", "gemini-1"): FakeClient(completion("ok")),
        }
    )
    assert run(gateway.complete(LLMRole.AGENT, USER)).content == "ok"


def test_empty_response_switches():
    empty = SimpleNamespace(choices=[], usage=None)
    gateway, _ = make_gateway(
        {
            ("groq", "groq-1"): FakeClient(empty),
            ("gemini", "gemini-1"): FakeClient(completion("ok")),
        }
    )
    assert run(gateway.complete(LLMRole.AGENT, USER)).content == "ok"


def test_all_failed_raises_without_details():
    gateway, calls = make_gateway(
        {
            ("groq", "groq-1"): FakeClient(rate_limited()),
            ("gemini", "gemini-1"): FakeClient(rate_limited()),
        }
    )
    with pytest.raises(LLMUnavailable) as info:
        run(gateway.complete(LLMRole.AGENT, USER))
    assert str(info.value) == "AI 服務暫時無法使用，請稍後再試。"
    assert len(info.value.attempts) == 2 == len(calls)


def test_provider_without_key_is_skipped():
    gemini = FakeClient(completion("只有 Gemini"))
    gateway, calls = make_gateway({("gemini", "gemini-1"): gemini}, groq_api_key="")

    assert run(gateway.complete(LLMRole.AGENT, USER)).content == "只有 Gemini"
    assert len(calls) == 1


def test_no_keys_at_all_raises():
    gateway, _ = make_gateway({}, groq_api_key="", gemini_api_key="")
    with pytest.raises(LLMUnavailable):
        run(gateway.complete(LLMRole.AGENT, USER))


def test_audit_uses_different_provider_from_agents():
    """Audit Agent 預設用 Gemini、專責 Agent 用 GPT（都經 ATP）：不同廠商才是獨立驗證。"""
    s = Settings(_env_file=None, atp_api_key="a")
    gateway = LLMGateway(s)
    audit = [model for model, _ in gateway.routes(LLMRole.AUDIT)]
    agent = [model for model, _ in gateway.routes(LLMRole.AGENT)]
    assert audit and agent
    # 主要與備用都要分開，切到備用時也不能變成同一家
    assert all(m.provider == "atp-gemini" and m.model.startswith("gemini") for m in audit)
    assert all(m.provider == "atp" and m.model.startswith("gpt") for m in agent)


def test_same_fallback_as_primary_is_not_tried_twice():
    groq = FakeClient(rate_limited())
    gateway, calls = make_gateway(
        {("groq", "groq-1"): groq},
        llm_agent_fallback="groq:openai/gpt-oss-120b",
    )
    with pytest.raises(LLMUnavailable):
        run(gateway.complete(LLMRole.AGENT, USER))
    assert len(calls) == 1


def test_tool_calls_are_parsed():
    calls = [
        tool_call("search_products", '{"query": "MUCENT 背心"}'),
        tool_call("get_divisor", "", call_id=None),
        tool_call("check_variant", "{not json"),
    ]
    gateway, _ = make_gateway({("groq", "groq-1"): FakeClient(completion("", calls))})
    tools = tool_definitions([ToolSpec("search_products", "搜尋商品", {"type": "object"})])

    reply = run(gateway.complete(LLMRole.AGENT, USER, tools=tools, tool_choice="auto"))

    search, divisor, broken = reply.tool_calls
    assert (search.name, search.arguments, search.arguments_valid) == (
        "search_products",
        {"query": "MUCENT 背心"},
        True,
    )
    assert divisor.arguments == {} and divisor.arguments_valid and divisor.id.startswith("call_")
    assert broken.arguments == {} and not broken.arguments_valid
    message = reply.assistant_message()
    assert message["tool_calls"][0]["function"]["arguments"] == '{"query": "MUCENT 背心"}'


def test_tool_definitions_format():
    spec = ToolSpec("get_divisor", "取得除數", {"type": "object", "properties": {}})
    assert tool_definitions([spec]) == [
        {
            "type": "function",
            "function": {
                "name": "get_divisor",
                "description": "取得除數",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]


class Intent(BaseModel):
    intent: str = Field(pattern="^(quote|order|query|rules)$")
    confidence: float = Field(ge=0, le=1)


def test_structured_output_validated():
    groq = FakeClient(completion('```json\n{"intent": "quote", "confidence": 0.9}\n```'))
    gateway, _ = make_gateway({("groq", "groq-1"): groq})

    intent, _ = run(gateway.complete_structured(LLMRole.AGENT, USER, Intent))

    assert intent == Intent(intent="quote", confidence=0.9)
    request = groq.requests[0]
    assert request["response_format"] == {"type": "json_object"}
    assert request["temperature"] == 0.0
    assert "JSON Schema" in request["messages"][-1]["content"]


def test_structured_output_retries_with_error_then_succeeds():
    groq = FakeClient(
        completion('{"intent": "refund_everything", "confidence": 2}'),
        completion('{"intent": "rules", "confidence": 0.7}'),
    )
    gateway, _ = make_gateway({("groq", "groq-1"): groq})

    intent, _ = run(gateway.complete_structured(LLMRole.AGENT, USER, Intent))

    assert intent.intent == "rules"
    retry_messages = groq.requests[1]["messages"]
    assert retry_messages[-2]["role"] == "assistant"
    assert "不符合格式" in retry_messages[-1]["content"]


def test_structured_output_gives_up():
    groq = FakeClient(completion("我覺得是詢價"), completion('{"intent": "quote"}'))
    gateway, _ = make_gateway({("groq", "groq-1"): groq})

    with pytest.raises(StructuredOutputError) as info:
        run(gateway.complete_structured(LLMRole.AGENT, USER, Intent))
    assert info.value.raw_outputs == ["我覺得是詢價", '{"intent": "quote"}']
    assert len(info.value.errors) == 2


def test_log_has_no_key_or_content(caplog):
    gateway, _ = make_gateway({("groq", "groq-1"): FakeClient(completion("秘密內容"))})
    with caplog.at_level("INFO", logger="app.llm"):
        run(gateway.complete(LLMRole.AGENT, [{"role": "user", "content": "我的電話 0912"}]))
    text = caplog.text
    assert "groq-1" not in text and "0912" not in text and "秘密內容" not in text
    assert "model=groq:openai/gpt-oss-120b" in text


def tool_use_failed() -> openai.BadRequestError:
    return openai.BadRequestError(
        "tool call validation failed",
        response=httpx2.Response(400, request=REQUEST),
        body={"code": "tool_use_failed", "message": "missing properties: 'qty'"},
    )


def test_tool_use_failed_retries_same_model_once():
    """Groq 檢查模型產生的工具參數失敗（400 tool_use_failed）時，同一個模型再試一次。"""
    groq = FakeClient(tool_use_failed(), completion("ok"))
    gateway, calls = make_gateway({("groq", "groq-1"): groq})

    assert run(gateway.complete(LLMRole.AGENT, USER)).content == "ok"
    assert [(c.model.provider, c.ok) for c in calls] == [("groq", False), ("groq", True)]
    assert calls[0].error == "BadRequestError (400 tool_use_failed)"


def test_other_bad_request_does_not_retry_same_model():
    bad = openai.BadRequestError(
        "bad", response=httpx2.Response(400, request=REQUEST), body={"code": "invalid"}
    )
    gemini = FakeClient(completion("ok"))
    gateway, calls = make_gateway(
        {("groq", "groq-1"): FakeClient(bad), ("gemini", "gemini-1"): gemini}
    )

    assert run(gateway.complete(LLMRole.AGENT, USER)).content == "ok"
    assert [c.model.provider for c in calls] == ["groq", "gemini"]


def test_gemini_signature_round_trip_and_cross_provider():
    """Gemini 3 的 thought_signature 要原樣送回；別家產生的工具呼叫補上略過檢查的值。"""
    signed = SimpleNamespace(
        id="c1",
        function=SimpleNamespace(name="search_products", arguments="{}"),
        extra_content={"google": {"thought_signature": "SIG"}},
    )
    gemini = FakeClient(completion("", [signed]))
    gateway, _ = make_gateway({("gemini", "gemini-1"): gemini}, groq_api_key="")
    message = run(gateway.complete(LLMRole.AGENT, USER)).assistant_message()
    assert message["tool_calls"][0]["extra_content"] == {"google": {"thought_signature": "SIG"}}

    groq_made = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": "c2", "type": "function", "function": {"name": "x", "arguments": "{}"}}
        ],
    }
    to_gemini = adapt_messages([message, groq_made], "gemini")
    assert to_gemini[0]["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == "SIG"
    assert (
        to_gemini[1]["tool_calls"][0]["extra_content"]["google"]["thought_signature"]
        == GEMINI_DUMMY_SIGNATURE
    )
    to_groq = adapt_messages([message], "groq")
    assert "extra_content" not in to_groq[0]["tool_calls"][0]
    # 原本的訊息不被修改
    assert message["tool_calls"][0]["extra_content"] == {"google": {"thought_signature": "SIG"}}
