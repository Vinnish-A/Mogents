"""Backstory is a per-turn reference, not player memory, evidence or a hint."""

import json
import pytest

from experiments.recog3 import offline
from mogents import critical, dialogue
from mogents.monet_contract import knowledge, rules
from .conftest import speech
from .test_critical import send
from .test_reasoning_player import before


@pytest.mark.parametrize("actor", rules.RESIDENTS)
@pytest.mark.parametrize("topic", ["arrival", "friend", "family", "habit", "host"])
def test_only_one_private_reference(room, monkeypatch, actor, topic):
    r = before("negotiate")
    model = room[1]
    s = r.session
    q = "以前有这样的事吗？"
    notes = knowledge.recollections(s, actor, "dm:" + actor, q)
    assert set(notes) == {"arrival", "friend", "family", "habit", "host"}
    monkeypatch.setitem(offline.ANSWERS, q, "recall:" + topic)
    model.chat.return_value = speech("有那么一次", memory="记下这段经历")
    original = s.state
    answer = send(r, q, "dm:" + actor)
    assert answer["decision"] == "chat" and answer["reply"]
    assert s.state == original and not r.memory and not r.pending
    args = model.chat.call_args.kwargs
    data = json.loads(args["user_prompt"])
    assert data["本轮依据"]["往事参考"] == notes[topic]
    assert critical.OPTIONS["prompts"]["agreement"] not in args["system_prompt"]
    assert "next_夜航" not in str(args) and "recall:" not in str(args)
    for name in rules.RESIDENTS:
        for key, value in s.script.tables["往事_" + name].items():
            if (name, key) != (actor, topic):
                assert value not in str(args)
    assert notes[topic] not in str(s.export())
    for channel in ("public", "dm:" + actor):
        next_turn = dialogue.prepare(r, actor, channel, message="雨停了吗？")
        assert "往事参考" not in next_turn["data"].get("本轮依据", {})
        assert notes[topic] not in str(next_turn)


@pytest.mark.parametrize("actor,name", [("小满", "阿柚"), ("27", "小林")])
def test_named_friend_needs_context(room, actor, name):
    s = before("negotiate").session
    assert "familiar" in knowledge.recollections(s, actor, "dm:" + actor, name)
    assert "familiar" not in knowledge.recollections(
        s, actor, "dm:" + actor, "你朋友呢？"
    )
    assert "familiar" not in knowledge.recollections(
        before("welcome").session, actor, "dm:" + actor, name
    )
    for channel in ("public", "qbox", "dm:夜航"):
        assert not knowledge.recollections(s, actor, channel, name)
    for node in ("empty", "knock", "compare"):
        assert not knowledge.recollections(
            before(node).session, actor, "dm:" + actor, name
        )


def test_no_reference_during_ordinary_or_evidence_turn(room):
    r = before("ask_655")
    model = room[1]
    for q in ("在吗？", "我室友在打游戏", "去看868回放中间小林告别那段"):
        send(r, q, "dm:27")
        data = json.loads(model.chat.call_args.kwargs["user_prompt"])
        assert "往事参考" not in data.get("本轮依据", {})


def test_one_detail_instead_of_a_monologue(room, monkeypatch):
    r = before("negotiate")
    q = "你跟以前的同事熟吗？"
    monkeypatch.setitem(offline.ANSWERS, q, "recall:friend")
    room[1].chat.side_effect = [
        speech("老周，交班的，耳背，听得见我车响"),
        speech("他听刹车就知道是我"),
    ]
    assert send(r, q, "dm:夜航")["reply"] == ["他听刹车就知道是我"]
    assert room[1].chat.call_count == 2


def test_length_alone_does_not_silence_a_reviewed_answer(room, monkeypatch):
    r = before("negotiate")
    q = "你当初怎么来的，怎么选了这里？"
    monkeypatch.setitem(offline.ANSWERS, q, "recall:arrival")
    line = "我和两个朋友一起找自习直播，之前那间一到整点就响铃，吓得我把耳机都摘了，换到这边等过整点也没响，我们三个就留下了。"
    room[1].chat.return_value = speech(line)
    assert send(r, q, "dm:小满")["reply"] == [line]
    assert room[1].chat.call_count == 2
    dialogue.review.assert_awaited_once()


@pytest.mark.parametrize("actor,channel", [("寞寞", "public"), ("提问箱", "qbox")])
@pytest.mark.parametrize("topic", ["cocoa", "wish", "stream", "classmate"])
def test_host_reference_only_after_a_question(room, monkeypatch, actor, channel, topic):
    r = before("welcome")
    s = r.session
    model = room[1]
    q = {
        "cocoa": "你为什么这么喜欢喝热可可？",
        "wish": "小时候有什么梦想？",
        "stream": "当初怎么想起开直播的？",
        "classmate": "能讲讲以前和同桌的事吗？",
    }[topic]
    monkeypatch.setitem(offline.ANSWERS, q, "recall:" + topic)
    notes = s.script.tables["往事_寞寞"]
    model.chat.return_value = speech("有点记不清了")
    assert send(r, q, channel)["reply"]
    args = model.chat.call_args.kwargs
    assert json.loads(args["user_prompt"])["本轮依据"]["往事参考"] == notes[topic]
    for name in (*rules.RESIDENTS, "寞寞"):
        for key, value in s.script.tables["往事_" + name].items():
            if (name, key) != ("寞寞", topic):
                assert value not in str(args)
    assert not r.memory
    for message in ("我也喝热可可", "下雨了吗？", ""):
        turn = dialogue.prepare(r, actor, channel, message=message)
        assert "往事参考" not in turn["data"].get("本轮依据", {})
        assert all(value not in str(turn) for value in notes.values())
    assert not knowledge.recollections(s, actor, channel, "")
    assert not knowledge.recollections(before("knock").session, actor, channel, q)


@pytest.mark.parametrize("actor,channel", [("寞寞", "public"), ("提问箱", "qbox")])
def test_current_drink_does_not_offer_childhood(room, monkeypatch, actor, channel):
    import asyncio
    from unittest.mock import AsyncMock

    r = before("welcome")
    read = AsyncMock(return_value={"choice": "none"})
    monkeypatch.setattr(critical, "classify", read)
    for q in ("你杯子里是什么？", "我今天喝了热可可。", "还在喝热可可吗？"):
        asyncio.run(critical.decide(r, actor, channel, q, []))
        assert "recall:cocoa" not in read.call_args.args[0]["选项"]
    asyncio.run(critical.decide(r, actor, channel, "怎么喜欢上热可可的？", []))
    assert "recall:cocoa" in read.call_args.args[0]["选项"]


def test_homework_explains_origin_of_study_stream(room, monkeypatch):
    r = before("welcome")
    q = "寞寞，你最初为什么开自习直播啊？"
    monkeypatch.setitem(offline.ANSWERS, q, "recall:stream")
    line = "以前一起写作业光顾着聊天，就试了试不开麦的直播。"
    room[1].chat.return_value = speech(line)
    assert send(r, q, "qbox")["reply"] == [line]
    dialogue.review.assert_awaited_once()


@pytest.mark.parametrize("actor,channel", [("寞寞", "public"), ("提问箱", "qbox")])
def test_playmates_change_with_the_act(room, actor, channel):
    question = "你以前最喜欢玩什么？"
    for node, table in (
        ("welcome", "往事_寞寞"),
        ("archive", "往事_放学后"),
        ("negotiate", "往事_笔仙_" + channel),
    ):
        r = before(node)
        s = r.session
        notes = knowledge.recollections(s, actor, channel, question)
        assert notes["classmate"] == s.script.tables["往事_寞寞"]["classmate"]
        for key in ("company", "waiting", "game"):
            assert notes[key] == s.script.tables[table][key]
        for key in ("hands", "voice", "parting"):
            assert (key in notes) == (node == "negotiate")
        for name in rules.RESIDENTS:
            assert not notes.keys() & knowledge.recollections(
                s, name, "dm:" + name, question
            ).keys()
        for message in ("", "我也喜欢星期三", "你在喝什么？"):
            p = dialogue.prepare(r, actor, channel, message=message)
            assert "往事参考" not in p["data"].get("本轮依据", {})
            for group in ("往事_放学后", "往事_笔仙_public", "往事_笔仙_qbox"):
                assert all(line not in str(p) for line in s.script.tables[group].values())


@pytest.mark.parametrize("channel", ["public", "qbox"])
@pytest.mark.parametrize("topic", ["company", "game", "waiting", "voice", "hands", "parting"])
def test_late_playmate_references_stay_separate(room, monkeypatch, channel, topic):
    r = before("ask_655")
    s = r.session
    q = "还记得以前的玩伴吗？"
    monkeypatch.setitem(offline.ANSWERS, q, "recall:" + topic)
    room[1].chat.return_value = speech("记得呀")
    assert send(r, q, channel)["reply"] == ["记得呀"]
    args = room[1].chat.call_args.kwargs
    ref = s.script.tables["往事_笔仙_" + channel][topic]
    assert json.loads(args["user_prompt"])["本轮依据"]["往事参考"] == ref
    for group, notes in s.script.tables.items():
        if group.startswith("往事_"):
            assert all(line not in str(args) for line in notes.values() if line != ref)
    assert not r.memory and ref not in str(s.export())
    dialogue.review.assert_awaited_once()


def test_anonymous_questioner_was_not_a_playmate(room, monkeypatch):
    r = before("ask_655")
    q = "你们以前玩什么？"
    monkeypatch.setitem(offline.ANSWERS, q, "recall:game")
    room[1].chat.side_effect = [
        speech("你们问，我在纸上圈字。"),
        speech("她们问，我在纸上圈字。"),
    ]
    assert send(r, q, "qbox")["reply"] == ["她们问，我在纸上圈字。"]
    dialogue.review.assert_awaited_once()
