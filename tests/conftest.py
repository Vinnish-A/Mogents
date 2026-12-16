import json
import os
from tempfile import TemporaryDirectory
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

_state = TemporaryDirectory()
os.environ["MOMO_STATE"] = _state.name

from mogents import dialogue, monet_contract, nickname, router
from mogents.llm_client import CallMetrics, LLMResponse


def speech(line="刚下班啊，吃过饭了吗？", memory="", action=""):
    return LLMResponse(
        json.dumps(dict(line=line, memory=memory, react="nod", action=action)),
        CallMetrics(1),
    )


@pytest.fixture
def room(monkeypatch, tmp_path):
    monkeypatch.setenv("MOMO_STATE", str(tmp_path))
    monet_contract.rooms.clear()
    original = dialogue.ask

    async def ask(system, data, *args, **kwargs):
        if system == dialogue.REVIEW:
            return {"ok": True}
        return await original(system, data, *args, **kwargs)

    monkeypatch.setattr(dialogue, "ask", ask)
    model = Mock()
    model.chat.return_value = speech()
    model.chat_structured.side_effect = lambda schema, **kw: (
        schema(verdict="ok", category="ok", confidence=0.99),
        CallMetrics(1),
    )
    monkeypatch.setattr(dialogue, "client", lambda: model)
    monkeypatch.setattr(
        nickname.LiveMemeSuggestProbe, "should_probe", lambda *a, **kw: False
    )
    app = FastAPI()
    app.include_router(
        router.create_router(
            record=Mock(), memes=Mock(**{"find.return_value": None}), on_name=Mock()
        )
    )
    with TestClient(app) as client:
        yield client, model
    monet_contract.rooms.clear()


@pytest.fixture(autouse=True)
def scripted_classifier(monkeypatch):
    from experiments.recog3 import offline
    from mogents import critical

    monkeypatch.setattr(critical, "classify", offline.classify)
