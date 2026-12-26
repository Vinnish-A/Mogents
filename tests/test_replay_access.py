"""身份试探、找回放和拿回放作证，须在有前情的真会话里分开判。"""
import json
from unittest.mock import AsyncMock

import pytest

from mogents import critical, dialogue, grounding
from mogents.monet_contract import Room, rules
from .conftest import speech
from .test_critical import send
from .test_language_audit import prepare
from .test_reasoning_player import before


@pytest.fixture
def archive(room, monkeypatch):
    r = Room("at-archive")
    prepare(r, "archive")
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value={"choice": "none"}))
    return r


@pytest.mark.parametrize("question", ["你是笔仙吗", "主播，你是不是笔仙？", "你就是笔仙吧", "你就是笔仙"])
def test_seen_in_box_even_without_recognition(archive, question):
    out = send(archive, question, "qbox")
    assert out["decision"] == "found_out" and out["reply"] == ["你可真聪明"]
    assert out["qbox_closed"] and archive.session.state.counts["box_cooldown"] == 1
    assert send(archive, "868 被隐藏了吗", "qbox")["decision"] == "locked"
    assert not archive.session.state.values["v868"]


@pytest.mark.parametrize("question", ["笔仙是什么？", "你知道什么是笔仙吗", "什么是笔仙"])
def test_definition_does_not_lock(archive, question):
    critical.classify.return_value = {"choice": "none", "seen": True}
    out = send(archive, question, "qbox")
    assert out["decision"] != "found_out" and not out["qbox_closed"]


@pytest.mark.parametrize("day,question", [
    ("868", "868 被隐藏了吗"), ("412", "为什么第412天缺页了？"),
    ("655", "六百五十五那场怎么找不到了"), ("655", "阿柚的回放被藏起来了？"),
])
def test_access_granted_from_box_only(room, archive, day, question):
    model = room[1]
    model.chat.side_effect = [speech("收起来了"), speech("那场现在又能看了呀")]
    out = send(archive, question, "qbox", message_id="missing")
    assert out["decision"] == "ask_" + day and out["reply"] == ["那场现在又能看了呀"]
    assert list(rules.replay_catalog(archive.session)) == [day]
    assert send(archive, question, "qbox", message_id="missing") == out
    assert archive.session.state.counts["ask_" + day] == 1
    assert "d0" + day in out["stage"]["unlocked"]
    for actor in rules.RESIDENTS:
        data = dialogue.prepare(archive, actor, "dm:" + actor, message="现在能看了吗")["data"]
        assert day in data["回放列表"]
        assert not any(k in data["回放列表"] for k in {"412", "655", "868", "第0天"} - {day})


@pytest.mark.parametrize("question", [
    "第868天是几号？", "我不想看第868天的回放", "868 那天榜单第一名是谁？",
    "小林是谁？", "有被藏起来的回放吗", "怎么解锁？", "第0天的回放在哪？",
])
def test_no_indiscriminate_unlock(archive, question):
    send(archive, question, "qbox")
    assert not rules.replay_catalog(archive.session)


def test_dm_keeps_its_own_context_and_cannot_grant_access(room, archive):
    s = archive.session
    s.apply(None, dict(channel="dm:27", actor="27", text="我这边翻不到第868天的回放了"))
    s.apply(None, dict(channel="dm:小满", actor="小满", text="第412天吗"))
    model = room[1]
    model.chat.side_effect = [speech("解不了，别问了"), speech("我那边也没翻到")]
    out = send(archive, "被隐藏了，怎么解锁", "dm:27")
    assert out["reply"] == ["我那边也没翻到"]
    prompt = json.loads(model.chat.call_args.kwargs["user_prompt"])
    assert prompt["本轮依据"]["场次"] == "868"
    assert "412" not in str(prompt["本轮依据"])
    assert not rules.replay_catalog(s)
    assert not s.state.counts.get("last_27")
    assert "找回放" not in grounding.plan(s, "夜航", "dm:夜航", "怎么解锁", None, "chat")


def test_access_question_is_not_evidence_even_if_classified_as_clip(room, monkeypatch):
    r = before("last_27")
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value={"choice": "868:end"}))
    trust = r.session.state.values["trust27"]
    send(r, "那个868被隐藏了，怎么解锁", "dm:27")
    assert r.session.state.values["trust27"] == trust
    assert not any(x["kind"] == "vod" for x in r.pending.values())


def test_door_can_be_checked_first_without_a_pen(room, monkeypatch):
    r = before("old_pen_27")
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value={"choice":"none"}))
    trust = r.session.state.values["trust27"]
    send(r, "她说我找不到那扇门，但那边确实有门", "dm:27")
    assert r.session.state.counts["inside_27"] == 1
    assert not r.session.state.counts.get("old_pen_27")
    send(r, "你是怎么知道笔仙的", "dm:27")
    assert not r.session.state.counts.get("old_pen_27")
    send(r, "她还说笔不是她的", "dm:27")
    assert r.session.state.values["trust27"] == trust + 40
    assert "27" not in r.session.state.bound


def test_clarifying_a_visible_recording_cannot_unlock_day_zero(room, monkeypatch):
    r = before("ask_hidden_late")
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value={"choice": "ask_hidden_late"}))
    send(r, "868 之前是隐藏的吗？", "qbox")
    assert not r.session.state.values["day0"] and not r.pending
    send(r, "除了868、412和655，还有没有别的隐藏回放？", "qbox")
    assert r.session.state.values["day0"]


@pytest.mark.parametrize("question,day", [
    ("868 被隐藏了吗", "868"), ("868", "868"), ("我想看第868天的回放", "868"),
    ("第412天呢？", "412"), ("六百五十五那场", "655"),
])
def test_first_act_request_appears_once_at_second_act(room, monkeypatch, question, day):
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value={"choice":"none"}))
    r = Room("early-question")
    prepare(r, "rooster")
    room[1].chat.return_value = speech("那场我先收起来了")
    out = send(r, question, "qbox")
    assert out["decision"] == "pending" and out["reply"]
    assert not out["stage"]["unlocked"]
    r.save(1)
    r.persist()
    r = Room(r.sid)
    r.resume()
    assert not r.view()["unlocked"]
    for restore in (False, True):
        if restore:
            assert not r.restore(1)["unlocked"]
        after = r.apply(dict(op="action_settled", name="rooster"))
        assert after["node"] == "visitor" and after["act"] == "II"
        assert after["unlocked"] == after["public_replays"] == ["d0"+day]
        assert after["qbox_quota"] == 3 and not r.pending_speech
        assert not r.pending
        r.reconcile()
        assert r.session.state.counts["ask_"+day] == 1


def test_host_and_residents_see_different_catalogs(room, monkeypatch):
    r = before("ask_hidden_late")
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value={"choice":"ask_hidden_late"}))
    send(r, "第0天的回放呢？", "qbox")
    assert not r.session.state.values["day0"]
    send(r, "还有别的回放藏起来了吗", "qbox")
    assert r.session.state.values["day0"]
    assert "d0001" in r.view()["unlocked"] and "d0001" not in r.view()["public_replays"]
    for actor in ("提问箱","寞寞"):
        data = dialogue.prepare(r, actor, "qbox" if actor=="提问箱" else "public", message="还藏着吗")["data"]
        assert data["你管理的回放"] == {"412":"公开", "655":"公开", "868":"公开", "0":"隐藏"}
    for actor in rules.RESIDENTS:
        data = dialogue.prepare(r, actor, "dm:"+actor, message="还有吗")["data"]
        assert "你管理的回放" not in data
        assert "第0天" not in data["回放列表"]
    facts = grounding.plan(r.session, "提问箱", "qbox", "还有没有藏起来的？", None, "ask_hidden_late")
    assert "已经公开" not in facts and "单独可见" in facts
