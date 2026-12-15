"""Exercise room prompts and accounting through the same model client as stage turns."""
import asyncio
import json
import shutil
import time
from unittest.mock import Mock

import pytest
from monet import dialogue as monet_dialogue
from mogents import dialogue, usage
from mogents.config import LLMConfig
from mogents.live_schemas import TurnReq, ViewerLine
from mogents.llm_client import MinimalLLMClient
from mogents.monet_contract import load_monet_bundle
from mogents.regs import TickOut
from mogents.v6_stage_engine import V6SessionEngine, clean_v6_line


@pytest.fixture
def model(monkeypatch, tmp_path):
    monkeypatch.setattr(usage, "ROOT", str(tmp_path))
    monkeypatch.setattr(usage, "DAYS", {})
    monkeypatch.setattr(usage, "_dirty", set())
    client = MinimalLLMClient(LLMConfig("http://test.local", "unused"))
    conn = Mock()
    monkeypatch.setattr(client, "_make_conn", lambda: conn)
    monkeypatch.setattr(dialogue, "client", lambda: client)

    def reply(payload):
        response = conn.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps({
            "choices": [{"message": {"content": json.dumps(payload)}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10, "prompt_cache_hit_tokens": 70},
        }).encode()
        return conn

    return reply


def request(kind):
    return TurnReq(sid="test", kind=kind, stage=2, key=kind,
                   msgs=[{"self": True, "text": "今晚写题吗"}],
                   cands=[{"id": "m01", "name": "例子"}])


@pytest.mark.parametrize("kind,name", [
    ("chat", "Say"), ("ambient", "Say"), ("extra", "Lines"),
    ("gift", "Beat"), ("npc", "NpcBatch"), ("crowd", "CrowdBatch"), ("callback", "CallbackPick"),
])
def test_dialogue_calls_shared_client(model, kind, name):
    conn = model({})
    out, _ = asyncio.run(dialogue.run(kind, request(kind)))
    assert type(out).__name__ == name
    assert conn.request.call_count == 1
    body = json.loads(conn.request.call_args.kwargs["body"])
    assert body["response_format"]["type"] == "json_object"
    assert name in body["messages"][0]["content"]
    assert body["messages"][1]["content"]
    usage.flush()
    day = usage.read_day(time.strftime("%Y-%m-%d"))
    summary = day["purposes"][kind]
    assert summary["total"] == 110 and summary["hit"] == 70
    assert summary["http"] == 1 and summary["calls"] == 1
    assert "今晚写题吗" not in json.dumps(day, ensure_ascii=False)


def test_moderation_has_no_host_lines(model):
    conn = model({"reply": ["别让这个出现"], "order": True, "meme_used": "越界"})
    out, _ = asyncio.run(dialogue.run("moderation", request("chat")))
    assert out.reply == [] and out.meme_used == "" and out.order
    system = json.loads(conn.request.call_args.kwargs["body"])["messages"][0]["content"]
    assert '"reply":' not in system


def test_meme_cache_and_vetting(model, monkeypatch):
    monkeypatch.setattr(dialogue, "MEMECHECK_CACHE", {})
    conn = model({"meme": True, "id": "m01", "conf": 0.85})
    req = request("memecheck")
    result, cached = asyncio.run(dialogue.memecheck(req))
    assert result["meme"] and not cached
    assert asyncio.run(dialogue.memecheck(req)) == (result, True)
    assert conn.request.call_count == 1
    model({"bad": [2]})
    lines = [ViewerLine(name="小满", text=t) for t in ("先睡了", "晚安")]
    assert asyncio.run(dialogue.vet(req, lines)) == lines[:1]
    assert asyncio.run(dialogue.vet_crowd(req, ["还没走", "快跑"])) == ["还没走"]
    model({"judge": {"sincere": 2}})
    assert asyncio.run(dialogue.regulars("场景", TickOut, act=3)).judge.sincere == 2


def test_invalid_provider_payload_surfaces(model):
    conn = model({})
    conn.getresponse.return_value.status = 500
    with pytest.raises(RuntimeError, match="LLM HTTP 500"):
        V6SessionEngine(llm_client=dialogue.client()).step(act=1, channel="public", player_text="你好呀")
    assert conn.request.call_count == 1


def test_restart_reads_monet_changes(monkeypatch, tmp_path):
    cards = monet_dialogue.files("monet.catalog.momo").joinpath("cards")
    shutil.copytree(cards, tmp_path / "cards")
    monkeypatch.setattr(monet_dialogue, "files", lambda _: tmp_path)
    (tmp_path / "cards/cast/her.md").write_text("台词来自新的人物卡", encoding="utf-8")
    load_monet_bundle.cache_clear()
    try:
        assert dialogue.load_prompts()["her"] == "台词来自新的人物卡"
        assert load_monet_bundle()["room_text"]["AT_VOICE"]["小满"]
    finally:
        load_monet_bundle.cache_clear()


@pytest.mark.parametrize("text,expected", [("先刷真题", ""), ("一 二 三", "一 二 三"), ("算了两遍 还是错", "算了两遍，还是错")])
def test_consistent_lint(text, expected):
    stage, _ = clean_v6_line(text, act=1, speaker="寞寞", is_unpaid_cmd=False)
    lines, _ = dialogue.clean_her([text])
    assert stage == expected == "".join(lines)
