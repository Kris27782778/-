"""Gemini 原生介面（generateContent）的轉接器，外觀和 openai.AsyncOpenAI 一樣。

ATP Token 閘道上的 Gemini 模型不走 OpenAI 相容介面，只能用 Gemini 原生格式呼叫。
這裡把 Gateway 送來的 OpenAI 格式請求轉成 Gemini 格式，回應再轉回 OpenAI 的樣子，
LLMGateway 的切換、重試、結構化輸出驗證就不用改。

只給 Audit Agent 用：它只需要文字與 JSON 輸出，不需要工具呼叫。
送了 tools 會回 400，Gateway 就會換下一個模型，不會默默忽略工具。
錯誤一律轉成 openai 的例外，Gateway 才會照常切換備用模型。
"""

from collections.abc import Mapping, Sequence
from types import SimpleNamespace
from typing import Any

import httpx2
import openai

_STATUS_ERRORS: dict[int, type[openai.APIStatusError]] = {
    400: openai.BadRequestError,
    401: openai.AuthenticationError,
    403: openai.PermissionDeniedError,
    404: openai.NotFoundError,
    409: openai.ConflictError,
    422: openai.UnprocessableEntityError,
    429: openai.RateLimitError,
}


def _text_of(content: Any) -> str:
    """OpenAI 訊息的 content 可能是字串，也可能是多段 [{"type": "text", "text": ...}]。"""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    return "".join(part.get("text", "") for part in content if isinstance(part, Mapping))


def to_gemini_request(
    messages: Sequence[Mapping[str, Any]],
    *,
    temperature: float | None = None,
    response_format: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """OpenAI 格式的對話轉成 generateContent 的請求內容。

    system 訊息（不論在對話中的哪個位置）合併成 systemInstruction；assistant 改叫 model。
    """
    system: list[str] = []
    contents: list[dict[str, Any]] = []
    for message in messages:
        role = message.get("role")
        text = _text_of(message.get("content"))
        if role == "system":
            system.append(text)
        elif role in ("user", "assistant"):
            contents.append(
                {"role": "model" if role == "assistant" else "user", "parts": [{"text": text}]}
            )
        else:
            raise ValueError(f"Gemini 原生介面轉接器不支援 {role!r} 訊息")
    body: dict[str, Any] = {"contents": contents}
    if system:
        body["systemInstruction"] = {"parts": [{"text": "\n\n".join(system)}]}
    config: dict[str, Any] = {}
    if temperature is not None:
        config["temperature"] = temperature
    if response_format and response_format.get("type") in ("json_object", "json_schema"):
        config["responseMimeType"] = "application/json"
    if config:
        body["generationConfig"] = config
    return body


def from_gemini_response(data: Mapping[str, Any]) -> Any:
    """generateContent 的回應轉成 OpenAI ChatCompletion 的樣子（只用到 Gateway 讀的欄位）。

    沒有候選回覆（例如被安全機制擋下）時 choices 是空的，Gateway 會當成失敗換下一個。
    """
    choices = []
    candidates = data.get("candidates") or []
    if candidates:
        parts = (candidates[0].get("content") or {}).get("parts") or []
        # 思考模型會附上 thought 段落，那是推理過程，不是回覆
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if text:
            message = SimpleNamespace(content=text, tool_calls=None)
            choices.append(SimpleNamespace(message=message))
    meta = data.get("usageMetadata") or {}
    usage = SimpleNamespace(
        prompt_tokens=meta.get("promptTokenCount", 0),
        completion_tokens=meta.get("candidatesTokenCount", 0),
        total_tokens=meta.get("totalTokenCount", 0),
    )
    return SimpleNamespace(choices=choices, usage=usage)


class _Completions:
    def __init__(self, client: "GeminiNativeClient") -> None:
        self._client = client

    async def create(self, **kwargs: Any) -> Any:
        return await self._client.generate(**kwargs)


class GeminiNativeClient:
    """用法和 openai.AsyncOpenAI 一樣：await client.chat.completions.create(model=, messages=)。"""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        timeout: float,
        transport: httpx2.AsyncBaseTransport | None = None,  # 測試用，換成假的網路
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._http = httpx2.AsyncClient(timeout=timeout, transport=transport)
        self.chat = SimpleNamespace(completions=_Completions(self))

    async def generate(
        self,
        *,
        model: str,
        messages: Sequence[Mapping[str, Any]],
        temperature: float | None = None,
        response_format: Mapping[str, Any] | None = None,
        tools: Sequence[Any] | None = None,
        **_ignored: Any,  # stream、tool_choice 等 OpenAI 參數，這裡用不到
    ) -> Any:
        url = f"{self._base_url}/models/{model}:generateContent"
        request = httpx2.Request("POST", url)
        if tools:
            raise openai.BadRequestError(
                "Gemini 原生介面轉接器不支援工具呼叫",
                response=httpx2.Response(400, request=request),
                body={"code": "tools_not_supported"},
            )
        body = to_gemini_request(messages, temperature=temperature, response_format=response_format)
        try:
            response = await self._http.post(
                url, json=body, headers={"x-goog-api-key": self._api_key}
            )
        except httpx2.TimeoutException as exc:
            raise openai.APITimeoutError(request=request) from exc
        except httpx2.HTTPError as exc:
            raise openai.APIConnectionError(request=request) from exc

        try:
            data = response.json()
        except ValueError:
            data = {}
        if response.status_code >= 400:
            error = data.get("error") if isinstance(data, dict) else None
            message = (error or {}).get("message") or f"HTTP {response.status_code}"
            if response.status_code >= 500:
                cls: type[openai.APIStatusError] = openai.InternalServerError
            else:
                cls = _STATUS_ERRORS.get(response.status_code, openai.APIStatusError)
            raise cls(message, response=response, body=error)
        return from_gemini_response(data)
