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
    merged, spoken = [], []

    def reply(**kwargs):
        data = json.loads(kwargs["user_prompt"])
        if "判断规则" not in data:
            # The kick carries a plot task, so its line is written after Monet decides.
            spoken.append(data)
            return speech("行，那就不算你")
        assert kwargs["json_mode"] and "json" in kwargs["system_prompt"].lower()
        merged.append(data)
        first = len(merged) == 1
        return LLMResponse(
            json.dumps(
                dict(
                    判断理由="",
                    choice="evade" if first else "refuse",
                    line="你想参加什么呀" if first else "那就不算你了",
                    react="none",
                    memory="",
                )
            ),
            CallMetrics(1),
        )

    model.chat.side_effect = reply
    assert send(game, "算我一个吧")["stage"]["node"] == "stay2"
    assert send(game, "等会儿，我反悔了，不算我")["stage"]["node"] == "kick"
    assert not game.session.state.values["signed"]
    # One call per turn: the reading goes to Monet, the line is what the player sees.
    assert len(merged) == 2 and "accept_high" in merged[0]["选项"]
    assert "移出" in spoken[-1]["判定"]
    assert stage_lines(game)[0]["text"] == "行，那就不算你"


def test_public_proposal_is_only_context(room, monkeypatch):
    from experiments.recog3.bench import setup

    game = setup("signal")
    model = room[1]

    async def propose(data, **_):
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
    assert "鸡你太美" in data["可能用到的梗"]


def test_acknowledgement_is_not_new_information():
    assert dialogue.repeated("嗯嗯", ["嗯。"])
    assert not dialogue.repeated("嗯，外卖还没到", ["嗯。"])


def test_chatter_passes_without_a_call(room):
    game = Room("chatter")
    model = room[1]
    model.chat.reset_mock()
    out = send(game, "哈哈哈哈哈")
    assert out["reply"] == [] and not model.chat.called


def test_typing_habits_are_tidied_not_rejected():
    assert dialogue.tidy("嗯", "夜航") == "嗯"
    assert dialogue.tidy("没看懂就再说一遍，有证据私聊发", "夜航") == "没看懂就再说一遍\n有证据私聊发"
    assert dialogue.tidy("真的吗？我等了……", "芝士焗饭") == "真的吗?我等了..."
    assert dialogue.tidy("那号一直亮着不说话是不是最早那个我不敢说不过它今晚开口了", "夜航").split("\n") == [
        "那号一直亮着不说话", "是不是最早那个", "我不敢说", "不过它今晚开口了"]
    assert dialogue.tidy("脚都软了...。不敢开……，", "芝士焗饭") == "脚都软了...不敢开..."
    assert dialogue.tidy("我看了 这支笔", "27") == "我看了，这支笔"


def test_public_line_can_go_to_a_resident_or_nobody(room, monkeypatch):
    monkeypatch.setattr(critical, "classify", live_classifier)
    model = room[1]
    game = Room("who")
    prepare(game, "archive")
    picks = iter(["芝士焗饭", ""])
    merged, spoken = [], []

    def reply(**kwargs):
        data = json.loads(kwargs["user_prompt"])
        if "判断规则" not in data:
            spoken.append((kwargs["system_prompt"], data))
            return speech("我这边也在下w")
        merged.append(data)
        return LLMResponse(
            json.dumps(dict(choice="none", who=next(picks), line="寞寞不该说这句", react="none", memory="")),
            CallMetrics(1),
        )

    model.chat.side_effect = reply
    out = send(game, "今天好冷啊，你们那边下雨吗")
    assert "芝士焗饭" in merged[0]["谁接"] and "寞寞" in merged[0]["谁接"]
    assert out["reply"] == [] and out["viewers"] == [dict(name="芝士焗饭", text="我这边也在下w")]
    assert "你是芝士焗饭" in spoken[0][0]
    out = send(game, "刚来，大家好")
    assert out["reply"] == [] and out["silent"] and len(spoken) == 1


def test_a_blocked_exchange_is_asked_again_without_the_earlier_lines(room):
    # The provider's filter refuses the same bytes every time, so the box retried one question forever.
    model = room[1]
    model.chat.side_effect = [
        LLMResponse("作为一个人工智能语言模型", CallMetrics(1), filtered=True),
        LLMResponse('{"choice":"zero"}', CallMetrics(1)),
    ]
    data = {"最近对话": [{"text": "小林最后去哪了"}], "玩家的话": "那天椅子上坐的是谁"}
    assert asyncio.run(dialogue.ask("s", data)) == {"choice": "zero"}
    assert json.loads(model.chat.call_args.kwargs["user_prompt"]) == {"玩家的话": "那天椅子上坐的是谁"}


def test_nobody_promises_to_call_out_on_the_public_feed():
    # 玩家喊了“散局”，三个说好跟着喊的人一个都没出声
    for line in ("喊，我陪你喊。可那东西我没亲眼见过", "喊那一声我跟着喊...", "我在外面喊"):
        assert dialogue.shouts_along(line)
    for line in ("散局我不喊，我喊不出口。", "你让我跟着喊，我不敢", "我喊过他好几回", "你在公屏发救我，我第一个断网"):
        assert not dialogue.shouts_along(line)
