import json
from unittest.mock import Mock

import pytest

from mogents.config import KIMI_FLASH, load_llm_config
from mogents.llm_client import MinimalLLMClient


@pytest.mark.parametrize("thinking", [False, True])
def test_kimi_uses_provider_temperature(monkeypatch, thinking):
    monkeypatch.setenv("MOMO_LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("MOMO_LLM_API_KEY", "test")
    monkeypatch.delenv("MOMO_LLM_MODEL", raising=False)
    client = MinimalLLMClient(load_llm_config())
    conn = Mock()
    conn.getresponse.return_value.status = 200
    conn.getresponse.return_value.read.return_value = b'{"choices":[{"message":{"content":"{}"}}]}'
    monkeypatch.setattr(client, "_checkout", lambda: conn)
    client.chat(system_prompt="", user_prompt="test", temperature=.05,
                disable_thinking=not thinking, effort="low" if thinking else None)
    data = json.loads(conn.request.call_args.kwargs["body"])
    assert data["model"] == KIMI_FLASH == "kimi-k3.2-flash"
    assert "temperature" not in data
    if thinking:
        assert data["reasoning_effort"] == "low"
    else:
        assert data["thinking"] == {"type": "disabled"}
