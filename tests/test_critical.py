import asyncio
from unittest.mock import AsyncMock

import pytest

from mogents import critical, dialogue, turns
from mogents.monet_contract import Room
from .test_language_audit import prepare


def send(room, text, channel="public", **kw):
    return asyncio.run(
        turns.play(room, turns.Step(sid=room.sid, text=text, channel=channel, **kw))
    )


@pytest.mark.parametrize(
    "text",
    [
        "不行，我不愿意",
        "不，我不留下。笔我也不还了，我要下线了",
        "对不起，我不能留下。我还要考研……",
        "不了 我要走了",
    ],
)
def test_refusal_even_without_classifier(room, text):
    r = Room("refusal")
    prepare(r, "stay1")
    assert send(r, text)["decision"] == "tablemate_kick"
    assert r.session.state.node == "kick"
    room[1].chat.assert_not_called()


def test_three_turns_include_timeout_and_duplicate(room):
    r = Room("pause")
    prepare(r, "stay1")
    a = send(r, "嗯", message_id="same")
    assert not a["reply"]
    assert send(r, "嗯", message_id="same") == a
    assert r.session.state.node == "stay2"
    r.apply(dict(op="timeout", elapsed=30))
    assert r.session.state.node == "stay3"
    send(r, "那你吃过晚饭了吗？")
    assert r.session.state.node == "automatic"
    assert not r.session.state.values["signed"]


@pytest.mark.parametrize(
    "answer", [{"choice": "accept"}, {"choice": "offence"}, {"choice": ["pact"]}, {}]
)
def test_model_cannot_force_commitment(monkeypatch, answer):
    monkeypatch.setattr(dialogue, "ask", AsyncMock(return_value=answer))
    assert asyncio.run(critical.stay("留下来有什么好处")) == "evade"
    assert asyncio.run(critical.signal("帮忙看下", {"救我"})) == ""
    assert not asyncio.run(critical.pact("暗号商量一下，看到再断网"))[1]


def test_unavailable_model(monkeypatch):
    monkeypatch.setattr(dialogue, "ask", AsyncMock(side_effect=TimeoutError()))
    assert asyncio.run(critical.stay("我想留下又舍不得走")) == "evade"
    assert asyncio.run(critical.public("今天脖子有点酸", ["offence"])) == ""
    assert asyncio.run(critical.box("那段录像呢", ["ask_868"], [])) == ("", "")


def test_unrelated_and_forged_are_distinct(room):
    r = Room("unrelated")
    for cmd in r.session.script.summaries["IV"].proofs["all_firm"].commands:
        if r.session.state.node == "negotiate":
            break
        r.session.apply(cmd)
    q = "今天雨大吗"
    a = send(r, q, "qbox")["reply"][0]
    old = r.session.state.values["trust27"]
    genuine = send(r, "转发", "dm:27", forwarded_qbox=dict(q=q, a=a))
    assert genuine["decision"] == "irrelevant"
    assert "说明不了" in genuine["reply"][0]
    forged = send(r, "转发", "dm:27", forwarded_qbox=dict(q=q, a=a + "呀"))
    assert forged["decision"] == "unverified"
    assert old == r.session.state.values["trust27"]


@pytest.mark.parametrize("actor", ["夜航", "小满", "芝士焗饭", "27"])
def test_missing_proof_cannot_bind(room, actor):
    r = Room("missing")
    prepare(r, "negotiate")
    out = send(r, "我在公屏说“今天雨好大”，你看到就立刻关网页，好吗", "dm:" + actor)
    assert out["decision"] == "no_proof"
    assert not r.signals and not r.session.state.bound
    assert "先别算上我" in out["reply"][0]
    room[1].chat.assert_not_called()


def test_pact_from_model_must_quote_actual_words(monkeypatch):
    monkeypatch.setattr(
        dialogue,
        "ask",
        AsyncMock(return_value={"choice": "pact", "word": "今天雨好大"}),
    )
    assert asyncio.run(critical.pact("以我说的暗号为准，你就下线")) == ("discuss", "")
    assert asyncio.run(critical.pact("按暗号来，今天雨好大是我让你下线的信号")) == (
        "pact",
        "今天雨好大",
    )


def test_custom_only_calls_its_signatory(room):
    r = Room("mixed")
    s = r.session
    for cmd in s.script.summaries["IV"].proofs["all_firm"].commands:
        s.apply(cmd)
    for name in ["clear", "deny", "deny", "memory", "refuse", "kick", "back", "spill"]:
        s.apply(dict(op="action_settled" if s.state.active else "choice", name=name))
    r.signals = {"27": "今天雨好大", "夜航": "救我"}
    out = send(r, "今天雨好大！")
    assert out["decision"] == "signal"
    assert r.called == ["27"]
    assert out["stage"]["departures"] == ["27"]
    send(r, "谁来救救我")
    assert r.called == ["27", "夜航"]


def test_public_plan_stays_public(monkeypatch):
    monkeypatch.setattr(dialogue, "ask", AsyncMock(return_value={"choice": "plan"}))
    assert asyncio.run(critical.public("大家听我信号一起下线", ["plan"])) == "plan"
    assert asyncio.run(critical.public("大家听我信号一起下线", ["offence"])) == ""


def test_wc_is_not_a_trip_to_the_bathroom(room):
    from .conftest import speech

    room[1].chat.side_effect = [speech("快去厕所吧"), speech("你也吓了一跳？")]
    assert send(Room("wc"), "wc")["reply"] == ["你也吓了一跳？"]


def test_old_pen_wording_does_not_need_the_model(room):
    r = Room("pen")
    for cmd in r.session.script.summaries["IV"].proofs["all_firm"].commands:
        if r.session.state.node == "negotiate":
            break
        r.session.apply(cmd)
    out = send(r, "这支笔还能写字吗", "qbox")
    assert out["reply"] == [r.session.state.qa["old_pen"]]
    room[1].chat.assert_not_called()


def test_speculation_about_posture_has_no_target(monkeypatch):
    ask = AsyncMock(return_value={"choice": "offence"})
    monkeypatch.setattr(dialogue, "ask", ask)
    assert not asyncio.run(critical.public("原来脖子不累是因为有支架啊", ["offence"]))
    ask.assert_not_called()


def test_temporary_company_is_not_consent(monkeypatch):
    monkeypatch.setattr(dialogue, "ask", AsyncMock(return_value={"choice": "accept"}))
    for line in ("我愿意陪你一晚上", "她让我答应你", "我愿意陪你等到雨停"):
        assert asyncio.run(critical.stay(line)) == "evade"
