"""身份试探、找回放和拿回放作证，须在有前情的真会话里分开判。"""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from mogents import critical, dialogue, grounding
from mogents.monet_contract import Room, rules
from .conftest import speech
from .test_critical import send
from .test_language_audit import prepare
from .test_reasoning_player import before

REAL_READER = critical.classify


@pytest.fixture
def archive(room, monkeypatch):
    r = Room("at-archive")
    prepare(r, "archive")
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value={"choice": "none"}))
    return r


@pytest.mark.parametrize("question", ["你是笔仙吗", "主播，你是不是笔仙？", "你就是笔仙吧", "你就是笔仙"])
def test_seen_in_box_by_agent(archive, question):
    critical.classify.return_value = {"choice": "none", "seen": True}
    out = send(archive, question, "qbox")
    assert out["decision"] == "found_out" and out["reply"] == ["你可真聪明"]
    assert out["qbox_closed"] and archive.session.state.counts["box_cooldown"] == 1
    assert send(archive, "868 被隐藏了吗", "qbox")["decision"] == "locked"
    assert not archive.session.state.values["v868"]


@pytest.mark.parametrize("question", ["笔仙是什么？", "你知道什么是笔仙吗", "什么是笔仙"])
def test_definition_does_not_lock(archive, question):
    critical.classify.return_value = {"choice": "none", "seen": False}
    out = send(archive, question, "qbox")
    assert out["decision"] != "found_out" and not out["qbox_closed"]


@pytest.mark.parametrize("day,question", [
    ("868", "868 被隐藏了吗"), ("412", "为什么第412天缺页了？"),
    ("655", "六百五十五那场怎么找不到了"), ("655", "阿柚的回放被藏起来了？"),
])
def test_access_granted_from_box_only(room, archive, day, question):
    critical.classify.return_value = {"choice": "ask_"+day}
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
    monkeypatch.setattr(critical, "classify", AsyncMock(side_effect=[
        {"choice":"qa:inside"}, {"choice":"none"}, {"choice":"qa:old_pen"},
    ]))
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
    monkeypatch.setattr(critical, "classify", AsyncMock(side_effect=[{"choice": "listed"}, {"choice": "ask_hidden"}]))
    send(r, "868 之前是隐藏的吗？", "qbox")
    assert not r.session.state.values["day0"] and not r.pending
    send(r, "除了868、412和655，还有没有别的隐藏回放？", "qbox")
    assert r.session.state.values["day0"]


@pytest.mark.parametrize("question,day", [
    ("868 被隐藏了吗", "868"), ("868", "868"), ("我想看第868天的回放", "868"),
    ("第412天呢？", "412"), ("六百五十五那场", "655"),
])
def test_first_act_request_appears_once_at_second_act(room, monkeypatch, question, day):
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value={"choice":"ask_"+day}))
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
    monkeypatch.setattr(critical, "classify", AsyncMock(side_effect=[{"choice":"zero"}, {"choice":"ask_hidden"}]))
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


@pytest.mark.parametrize("question", [
    # 两位试玩者实际投进提问箱的原句。
    "还有没有没被公开的回放？第一天开播以前有试播吗？",
    "还有没有被藏起来的回放？谁在最初的试播里留下了这支笔？",
    "第一天开播以前有试播吗？", "你第一次正式开播之前，播过没？",
    "412里说的试播那场还能看吗？", "刚才这三场就全了吗？",
    "还有没放出来的那场直播吗", "不止这仨吧，你还藏了哪场？",
    "除了这三天，还有哪场没放出来？", "还有没有被藏起来的回放？",
    "列表之外难道就没别的录像了？",
])
@pytest.mark.parametrize("late", [False, True])
def test_trial_agent_choice_maps_to_current_event(room, archive, question, late):
    critical.classify.return_value = {"choice": "ask_hidden"}
    r = before("ask_hidden_late") if late else archive
    if not late:
        for day in ("412", "655", "868"):
            r.session.report(dict(type="ask_" + day, source="qbox", origin="test",
                                  message_id=day, confidence=1))
    room[1].chat.return_value = speech("还有一场试播，只给你看")
    expected = "ask_hidden_late" if late else "ask_hidden"
    out = send(r, question, "qbox", message_id="trial")
    assert out["decision"] == expected and out["reply"]
    assert "d0001" in out["stage"]["unlocked"] and "d0001" not in out["stage"]["public_replays"]
    assert send(r, question, "qbox", message_id="trial") == out
    assert r.session.state.counts[expected] == 1


@pytest.mark.parametrize("question", [
    "第0天还有回放吗", "第零天呢", "868那天还有没公开的录像吗",
    "试播那天桌上那支旧笔，原来是谁的？", "试播的时长是多少",
    "我不想看试播", "小林还有别的回放吗？",
])
def test_trial_is_not_just_a_keyword(room, archive, question):
    r = before("ask_hidden_late")
    critical.classify.return_value = {"choice":"none"}
    send(r, question, "qbox")
    assert not r.session.state.values["day0"]


def test_trial_is_not_queued_before_the_three_recordings(room, archive):
    send(archive, "第一天开播以前有试播吗？", "qbox")
    for day in ("412", "655", "868"):
        archive.session.report(dict(type="ask_" + day, source="qbox", origin="test",
                                    message_id=day, confidence=1))
    archive.reconcile()
    assert not archive.session.state.values["day0"]
    send(archive, "第一天开播以前有试播吗？", "dm:27")
    assert not archive.session.state.values["day0"]


def test_trial_semantic_followup_and_no_lost_answer(room, archive):
    r = before("ask_hidden_late")
    critical.classify.return_value = {"choice":"ask_hidden"}
    room[1].chat.return_value = speech("刚才那三场都在列表里。")
    out = send(r, "往前翻就到头了？", "qbox")
    assert out["decision"] == "ask_hidden_late"
    assert "试播" in "".join(out["reply"]) and not out["silent"]
    assert "d0001" in out["stage"]["unlocked"]


def test_answer_about_the_trial_does_not_repeat_access(room, archive):
    critical.classify.return_value = {"choice":"ask_hidden"}
    r = before("ask_hidden_late")
    room[1].chat.side_effect = [
        speech("有一场试播，你能看，给你看了，你那边能看到"),
        speech("嗯，之前还试播过一回"),
    ]
    out = send(r, "第一天开播以前有试播吗？", "qbox")
    assert out["reply"] == ["嗯，之前还试播过一回"]
    assert r.session.state.counts["ask_hidden_late"] == 1


@pytest.mark.parametrize("text", ["还有没放出来的那场直播吗", "第一天开播以前有试播吗？", "就这三场吗？"])
def test_no_automatic_trigger_for_literal_trial_requests(room, archive, text):
    r = before("ask_hidden_late")
    critical.classify.return_value = {"choice":"none"}
    out = send(r, text, "qbox")
    assert "ask_hidden" in critical.classify.call_args.args[0]["选项"]
    assert out["decision"] == "chat" and not r.session.state.values["day0"]


def test_missing_choice_does_not_spend_the_question(room, archive):
    r = before("ask_hidden_late")
    quota = r.view()["qbox_quota"]
    critical.classify.side_effect = TimeoutError
    out = send(r, "还有没放出来的那场直播吗", "qbox")
    assert out["failure"] and r.view()["qbox_quota"] == quota
    assert not r.session.state.values["day0"]
    critical.classify.side_effect = None
    critical.classify.return_value = {"choice":"ask_hidden"}
    assert send(r, "还有没放出来的那场直播吗", "qbox")["decision"] == "ask_hidden_late"


def test_interprets_only_recent_box_history_as_this_character(room, monkeypatch):
    monkeypatch.setattr(critical, "classify", REAL_READER)
    r = before("ask_hidden_late")
    for channel, actor, text in (("qbox", "提问箱", "三场都放回去了"), ("dm:27", "27", "私聊的事")):
        r.session.apply(None, dict(channel=channel, actor=actor, text=text))

    events = [e["type"] for e in r.session.stage()["events"] if e["source"]=="qbox"]
    monkeypatch.setattr(dialogue, "ask", AsyncMock(return_value={"choice":"ask_hidden"}))
    result = asyncio.run(critical.decide(r, "提问箱", "qbox", "就这些？", events))
    assert result["choice"] == "ask_hidden_late"
    system, data = dialogue.ask.call_args.args[:2]
    assert dialogue.context(r.session, "提问箱", "qbox", 0)["card"] in system
    assert data["你管理的回放"]["0"] == "隐藏"
    assert "ask_hidden" in data["选项"] and "ask_hidden_late" not in data["选项"]
    assert "三场都放回去了" in str(data["最近对话"]) and "私聊的事" not in str(data)


def _before_wand(session):
    """老版本的摘要还不包含四个新剧情变量。"""
    from monet import Session
    from scripts.momo import migrate

    old = Session(migrate._pre_wand(session.script), session.seed)
    lines = {row["at"]: row["line"] for row in session.dialogue}
    for at, row in enumerate(session.records, 1):
        assert old.apply(row["command"], lines.get(at))
    return old.export()


def test_previous_compare_dialogue_migrates_only_the_scripted_message(room):
    from copy import deepcopy
    from monet import replay
    from monet.schema import digest
    from scripts.momo import migrate
    from mogents.turns import stage_lines

    r = Room("previous-compare")
    prepare(r, "compare")
    stage_lines(r, record=True)
    session = r.session
    session.apply(None, dict(channel="dm:27", text="我这边是这样的"))
    data = _before_wand(session)
    data["decisions"]["script"] = migrate.IMAGE_CHAT
    row = next(x for x in data["dialogue"] if x["line"]["text"] == "我这边她端着杯子，半天没放下")
    row["line"]["text"] = "我这边是这样的"
    data["decisions"]["records"][row["at"] - 1]["line"] = digest(row["line"])
    restored = replay(session.script, migrate.upgrade(deepcopy(data)))
    assert restored.export() == session.export()
    damaged = deepcopy(data)
    damaged["decisions"]["records"][row["at"] - 1]["line"] = ""
    with pytest.raises(ValueError, match="invalid dialogue record"):
        migrate.upgrade(damaged)
    data["decisions"]["script"] = "unknown"
    with pytest.raises(ValueError, match="script mismatch"):
        replay(session.script, migrate.upgrade(data))


@pytest.mark.parametrize("version", ["IMAGE_CHAT", "TEXT_CHAT", "CONTROLS", "DESK_SLAM", "XIAOMAN"])
def test_previous_compare_in_manual_and_live_saves(room, version):
    from hashlib import sha256
    from monet.schema import digest
    from scripts.momo import migrate
    from mogents.turns import stage_lines

    sid = "compare-upgrade"
    r = Room(sid)
    prepare(r, "compare")
    stage_lines(r, record=True)
    expected = r.session.export()
    r.save(1)
    r.persist()
    store = r.store
    manual = store.slot(1)
    live = store.root / "live.json"
    meta = store.root / "memory-1.json"
    for path in (manual, live):
        data = json.loads(path.read_text())
        story = _before_wand(r.session)
        if path == manual:
            data = story
        else:
            data["story"] = story
        decisions = story["decisions"]
        decisions["script"] = getattr(migrate, version)
        if version == "IMAGE_CHAT":
            row = next(x for x in story["dialogue"] if x["line"].get("example") == 2
                       and x["line"]["channel"] == "dm:27")
            row["line"]["text"] = "我这边是这样的"
            decisions["records"][row["at"] - 1]["line"] = digest(row["line"])
        store.write(path, data)
    store.write(meta, dict(json.loads(meta.read_text()), digest=sha256(manual.read_bytes()).hexdigest()))
    restored = Room(sid)
    restored.resume()
    assert restored.session.export() == expected
    restored = Room(sid)
    restored.restore(1)
    assert restored.session.export() == expected


def test_old_unprompted_warning_removed_without_losing_later_messages(room):
    from monet import replay
    from scripts.momo import migrate

    r = Room("old-night")
    prepare(r, "visitor_return")
    s = r.session
    s.apply(None, dict(actor="夜航", channel="dm:夜航", example=0, text="少在公屏问这些"))
    s.apply(None, dict(channel="dm:夜航", text="我说什么了？"))
    s.apply(None, dict(actor="夜航", channel="dm:夜航", text="少在公屏问这些"))
    old = _before_wand(s)
    old["decisions"]["script"] = migrate.XIAOMAN
    restored = replay(s.script, migrate.upgrade(old))
    assert [x["line"]["text"] for x in restored.dialogue] == ["我说什么了？", "少在公屏问这些"]
    assert len(restored.records) == len(s.records) - 1
