"""ATP Token 上的 Gemini 原生介面轉接器，以及 Gateway 接上 ATP 的設定。

用假的網路（httpx2.MockTransport），不呼叫真的 API。
"""

import asyncio
import json
from typing import Any

import httpx2
import openai
import pytest
from pydantic import BaseModel

from app.agents.system2.gemini_native import (
    GeminiNativeClient,
    from_gemini_response,
    to_gemini_request,
)
from app.agents.system2.llm_gateway import LLMGateway, LLMRole, openai_client_factory
from app.core.config import Settings


def run(coro):
    return asyncio.run(coro)


def gemini_reply(text: str, *, thought: str | None = None) -> dict[str, Any]:
    parts = ([{"text": thought, "thought": True}] if thought else []) + [{"text": text}]
    return {
        "candidates": [{"content": {"role": "model", "parts": parts}}],
        "usageMetadata": {
            "promptTokenCount": 80,
            "candidatesTokenCount": 20,
            "totalTokenCount": 100,
        },
    }


def native_client(handler) -> tuple[GeminiNativeClient, list[httpx2.Request]]:
    seen: list[httpx2.Request] = []

    def record(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return handler(request)

    client = GeminiNativeClient(
        api_key="atp-test",
        base_url="https://atp.test/v1beta/",
        timeout=5,
        transport=httpx2.MockTransport(record),
    )
    return client, seen


# ─────────────────────────── 格式轉換 ───────────────────────────


def test_request_merges_system_messages_and_renames_assistant():
    body = to_gemini_request(
        [
            {"role": "system", "content": "你是稽核員"},
            {"role": "user", "content": "檢查這句"},
            {"role": "assistant", "content": "{}"},
            {"role": "system", "content": "只輸出 JSON"},  # complete_structured 加在最後的指示
        ],
        temperature=0.0,
        response_format={"type": "json_object"},
    )
    assert body["systemInstruction"] == {"parts": [{"text": "你是稽核員\n\n只輸出 JSON"}]}
    assert [c["role"] for c in body["contents"]] == ["user", "model"]
    assert body["generationConfig"] == {"temperature": 0.0, "responseMimeType": "application/json"}


def test_request_rejects_tool_messages():
    with pytest.raises(ValueError):
        to_gemini_request([{"role": "tool", "tool_call_id": "x", "content": "{}"}])


def test_response_skips_thought_parts_and_keeps_usage():
    raw = from_gemini_response(gemini_reply('{"pass": true}', thought="先想一想"))
    assert raw.choices[0].message.content == '{"pass": true}'
    assert raw.choices[0].message.tool_calls is None
    assert (raw.usage.prompt_tokens, raw.usage.completion_tokens, raw.usage.total_tokens) == (
        80,
        20,
        100,
    )


def test_blocked_response_has_no_choices():
    assert from_gemini_response({"candidates": [], "usageMetadata": {}}).choices == []


# ─────────────────────────── 送出請求 ───────────────────────────


def test_client_calls_generate_content_with_key_header():
    client, seen = native_client(lambda _r: httpx2.Response(200, json=gemini_reply("好")))

    raw = run(
        client.chat.completions.create(
            model="gemini-3-5-flash-lite",
            messages=[{"role": "user", "content": "嗨"}],
            stream=False,  # Gateway 一律會帶，轉接器要能忽略
        )
    )

    assert raw.choices[0].message.content == "好"
    assert (
        str(seen[0].url) == "https://atp.test/v1beta/models/gemini-3-5-flash-lite:generateContent"
    )
    assert seen[0].headers["x-goog-api-key"] == "atp-test"
    assert "authorization" not in seen[0].headers
    assert json.loads(seen[0].content)["contents"] == [{"role": "user", "parts": [{"text": "嗨"}]}]


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (429, openai.RateLimitError),
        (401, openai.AuthenticationError),
        (402, openai.APIStatusError),
        (422, openai.UnprocessableEntityError),
        (503, openai.InternalServerError),
    ],
)
def test_http_errors_become_openai_errors(status, error):
    """轉成 openai 的例外，Gateway 才會照常換下一個模型。"""
    client, _ = native_client(
        lambda _r: httpx2.Response(status, json={"error": {"code": status, "message": "x"}})
    )
    with pytest.raises(error):
        run(client.chat.completions.create(model="m", messages=[{"role": "user", "content": "嗨"}]))


def test_network_failure_becomes_connection_error():
    def fail(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("down", request=request)

    client, _ = native_client(fail)
    with pytest.raises(openai.APIConnectionError):
        run(client.chat.completions.create(model="m", messages=[{"role": "user", "content": "嗨"}]))


def test_tools_are_refused_without_sending():
    client, seen = native_client(lambda _r: httpx2.Response(200, json=gemini_reply("好")))
    with pytest.raises(openai.BadRequestError):
        run(
            client.chat.completions.create(
                model="m",
                messages=[{"role": "user", "content": "嗨"}],
                tools=[{"type": "function"}],
            )
        )
    assert seen == []


# ─────────────────────────── 接上 Gateway ───────────────────────────


def test_factory_picks_client_by_provider():
    s = Settings(_env_file=None, atp_api_key="atp-test")
    atp = openai_client_factory("atp", "atp-test", s)
    assert isinstance(atp, openai.AsyncOpenAI)
    assert str(atp.base_url).rstrip("/") == "https://api.atptoken.ai/v1"
    assert isinstance(openai_client_factory("atp-gemini", "atp-test", s), GeminiNativeClient)


def test_both_atp_providers_share_the_atp_key():
    s = Settings(_env_file=None, atp_api_key="a1", atp_api_key_backup="a2")
    gateway = LLMGateway(s)
    assert gateway.routes(LLMRole.AGENT) == [
        (s.llm_agent_model, "primary"),
        (s.llm_agent_model, "backup"),
        (s.llm_agent_fallback, "primary"),
        (s.llm_agent_fallback, "backup"),
    ]
    assert {m.provider for m, _ in gateway.routes(LLMRole.AUDIT)} == {"atp-gemini"}


class Verdict(BaseModel):
    passed: bool


def test_audit_structured_output_through_native_client():
    """Audit Agent 的 complete_structured 經轉接器走到 Gemini 原生介面。"""
    reply = gemini_reply('{"passed": false}')
    client, seen = native_client(lambda _r: httpx2.Response(200, json=reply))
    gateway = LLMGateway(
        Settings(_env_file=None, atp_api_key="atp-test"),
        client_factory=lambda provider, _key, _s: client if provider == "atp-gemini" else None,
    )

    verdict, response = run(
        gateway.complete_structured(
            LLMRole.AUDIT, [{"role": "user", "content": "這句有編造帳號嗎"}], Verdict
        )
    )

    assert verdict.passed is False
    assert str(response.model) == "atp-gemini:gemini-3-5-flash-lite"
    body = json.loads(seen[0].content)
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert "JSON Schema" in body["systemInstruction"]["parts"][0]["text"]


def test_audit_falls_back_to_second_gemini_when_rate_limited():
    def handler(request: httpx2.Request) -> httpx2.Response:
        if "flash-lite" in str(request.url):
            return httpx2.Response(429, json={"error": {"code": 429, "message": "busy"}})
        return httpx2.Response(200, json=gemini_reply('{"passed": true}'))

    client, seen = native_client(handler)
    gateway = LLMGateway(
        Settings(_env_file=None, atp_api_key="atp-test"),
        client_factory=lambda *_: client,
    )

    verdict, response = run(
        gateway.complete_structured(LLMRole.AUDIT, [{"role": "user", "content": "檢查"}], Verdict)
    )

    assert verdict.passed is True
    assert str(response.model) == "atp-gemini:gemini-3-5-flash"
    assert response.fallback_used


def test_gateway_always_sends_stream_false():
    """ATP 的 chat/completions 預設串流，沒寫 stream=False 會拿到串流格式。"""
    from tests.agents.test_llm_gateway import FakeClient, completion

    fake = FakeClient(completion("好"))
    gateway = LLMGateway(
        Settings(_env_file=None, atp_api_key="atp-test"), client_factory=lambda *_: fake
    )
    run(gateway.complete(LLMRole.AGENT, [{"role": "user", "content": "嗨"}]))
    assert fake.requests[0]["stream"] is False
    assert fake.requests[0]["model"] == "gpt-5.6-luna"
