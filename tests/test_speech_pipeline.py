"""Regression tests at the transport, Monet and speaker boundaries."""

import asyncio
import json

from mogents import critical, dialogue
from mogents.critical import classify as live_classifier
from mogents.llm_client import CallMetrics, LLMResponse
from mogents.monet_contract import Room
from mogents.turns import stage_lines

from .conftest import speech
from .test_critical import send
from .test_language_audit import prepare


def test_stay_transport_and_reversal(room, monkeypatch):
    # Keep the real request builder. An offline classifier hid HTTP 400 on all
    # stay decisions because the prompt omitted the JSON format requirement.
    monkeypatch.setattr(critical, "classify", live_classifier)
    model = room[1]
    game = Room("reversal")
    prepare(game, "stay1")
    spoken = []

    def reply(**kwargs):
        data = json.loads(kwargs["user_prompt"])
        if "选项" in data:
            assert kwargs["json_mode"] and "json" in kwargs["system_prompt"].lower()
            choice = "refuse" if spoken else "evade"
            return LLMResponse(json.dumps(dict(choice=choice)), CallMetrics(1))
        spoken.append(data)
        return speech("你想参加什么呀" if len(spoken) == 1 else "行，那就不算你")

    model.chat.side_effect = reply
    assert send(game, "算我一个吧")["stage"]["node"] == "stay2"
    assert send(game, "等会儿，我反悔了，不算我")["stage"]["node"] == "kick"
    assert not game.session.state.values["signed"]
    assert "反悔" in spoken[-1]["玩家这句是什么"]["意图"]
    assert "移出" in spoken[-1]["判定"]
    assert stage_lines(game)[0]["text"] == "行，那就不算你"


def test_reviewer_veto_rewrites_and_keeps_only_accepted_turn(monkeypatch, room):
    game = Room("uncertain")
    prepare(game, "stay1")
    drafts = iter(("那我就当你答应了", "你想参加什么呀"))

    async def ask(system, data, *args, **kwargs):
        if system == dialogue.REVIEW:
            return dict(ok=True, unauthorized="当你答应" in data["候选台词"])
        line = next(drafts)
        if line.startswith("你想"):
            assert "含混" in data["重写"]["原因"]
        return dict(line=line, memory="", action="", react="none")

    monkeypatch.setattr(dialogue, "ask", ask)
    out = asyncio.run(
        dialogue.speak(
            game, "寞寞", "tablemate", message="算我一个吧", decision="evade"
        )
    )
    assert out["line"] == "你想参加什么呀"
    assert [x["line"]["text"] for x in game.session.dialogue] == [out["line"]]


def test_public_proposal_is_only_context(room, monkeypatch):
    from experiments.recog3.bench import setup

    game = setup("signal")
    model = room[1]

    async def propose(data):
        return (
            dict(choice="propose_signal", word="雨停了")
            if data["玩家的话"].startswith("等")
            else dict(choice="none")
        )

    monkeypatch.setattr(critical, "classify", propose)
    send(game, "等我打雨停了你就下线")
    send(game, "雨停了！")
    meaning = json.loads(model.chat.call_args.kwargs["user_prompt"])["玩家这句是什么"]
    assert (
        meaning["口令原文"] == "雨停了"
        and meaning["意图"]
        == game.session.script.tables["speech_decisions"]["codeword"]
    )
    assert not game.called and "雨停了" not in game.signals.values()


def test_meme_context_and_welcome(room):
    game = Room("banter")
    assert not any("提问箱" in x["text"] for x in stage_lines(game))
    send(game, "鸡你太美 666666")
    data = json.loads(room[1].chat.call_args.kwargs["user_prompt"])
    assert "鸡你太美" in data["玩家这句是什么"]["可能用到的梗"]


def test_review_covers_whole_message_and_shared_point_is_not_repeated(
    room, monkeypatch
):
    game = Room("reviewboth")
    seen = []
    drafts = iter(("粥还温着呢", "我就喝了小半碗"))

    async def ask(system, data, *args, **kwargs):
        if system == dialogue.REVIEW:
            seen.append(data["候选台词"])
            return {"ok": True}
        return dict(
            line=next(drafts), extra="等会儿再吃点", memory="", action="", react="none"
        )

    monkeypatch.setattr(dialogue, "ask", ask)
    for text in ("粥呢", "喝完了吗"):
        asyncio.run(
            dialogue.speak(game, "寞寞", "public", message=text, task="晚点再吃")
        )
    assert seen == ["粥还温着呢。等会儿再吃点", "我就喝了小半碗"]


def test_acknowledgement_is_not_new_information():
    assert dialogue.repeated("嗯嗯", ["嗯。"])
    assert not dialogue.repeated("嗯，外卖还没到", ["嗯。"])
