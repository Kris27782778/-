import httpx
import pytest
from groq import RateLimitError

from app.agents.system1 import agent


def _rate_limit() -> RateLimitError:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return RateLimitError("rate limited", response=httpx.Response(429, request=request), body=None)


class FakeClient:
    def __init__(self, result=None, error=None):
        self.calls = 0
        self._result, self._error = result, error
        self.chat = self
        self.completions = self

    def create(self, **kwargs):
        self.calls += 1
        if self._error:
            raise self._error
        return self._result


def test_backup_key_used_when_primary_rate_limited(monkeypatch):
    primary, backup = FakeClient(error=_rate_limit()), FakeClient(result="ok")
    monkeypatch.setattr(agent, "_clients", lambda: (primary, backup))
    assert agent._complete(model="m") == "ok"
    assert (primary.calls, backup.calls) == (1, 1)


def test_error_raised_when_all_keys_rate_limited(monkeypatch):
    clients = (FakeClient(error=_rate_limit()), FakeClient(error=_rate_limit()))
    monkeypatch.setattr(agent, "_clients", lambda: clients)
    with pytest.raises(RateLimitError):
        agent._complete(model="m")
