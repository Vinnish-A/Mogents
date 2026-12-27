"""第四幕灰字可照常说出口，原样采纳不增加私聊信任。"""
from unittest.mock import AsyncMock

import pytest

from mogents import critical
from mogents.monet_contract import Room, room as current
from .test_critical import send
from .test_language_audit import prepare
from .test_reasoning_player import before
from .test_turns import SID, submit


def test_adopted_dm_cannot_spend_a_real_piece_of_evidence(room):
    client, _ = room
    r = current(SID)
    s = r.session
    for cmd in s.script.summaries["IV"].proofs["all_firm"].commands:
        if cmd.get("event", {}).get("type") == "last_27":
            break
        s.apply(cmd)
    trust = s.state.values["trust27"]
    out = submit(client, "去看868回放中间小林告别那段", "dm:27", ghost_adopted=True)
    assert out["decision"] == "chat" and out["reply"]
    assert s.state.values["trust27"] == trust and not s.state.counts.get("last_27")
    assert not r.pending
    assert submit(client, "去看868回放中间小林告别那段", "dm:27", ghost_adopted=False)["decision"] == "last_27"
    assert s.state.values["trust27"] == trust + 20


@pytest.mark.parametrize("choice", ["none", "qa:old_pen", "reason_27"])
def test_adopted_dm_cannot_credit_door_pen_or_reason(room, monkeypatch, choice):
    r = before("old_pen_27")
    trust = r.session.state.values["trust27"]
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value={"choice": choice}))
    send(r, "那支旧笔不是她的，她还说我找不到门", "dm:27", ghost_adopted=True)
    assert r.session.state.values["trust27"] == trust
    assert not any(r.session.state.counts.get(k + "_27") for k in ("old_pen", "inside", "reason"))
    assert not r.pending


def test_adopted_warning_and_penalty_still_count(room, monkeypatch):
    r = before("old_pen_27")
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value={"choice": "warned_27"}))
    send(r, "我要在提问箱问你的事", "dm:27", ghost_adopted=True)
    assert r.session.state.counts["warned_27"] == 1
    critical.classify.return_value = {"choice": "panic"}
    send(r, "小满，下一个就是你", "dm:小满", ghost_adopted=True)
    assert r.session.state.values["state小满"] == "dead"


def test_adoption_does_not_change_questions_or_early_branches(room):
    r = Room("early")
    prepare(r, "archive")
    out = send(r, "868被隐藏了吗", "qbox", ghost_adopted=True)
    assert out["decision"] == "ask_868" and r.session.state.values["v868"]
    r = Room("knock")
    prepare(r, "knock")
    assert send(r, "千万别开门", "dm:芝士焗饭", ghost_adopted=True)["decision"] == "warn"


def test_ghost_cannot_wake_silent_resident_or_queue_an_appeal(room, monkeypatch):
    r = Room("silent")
    for cmd in r.session.script.summaries["IV"].proofs["another_light"].commands:
        if r.session.state.node == "negotiate":
            break
        r.session.apply(cmd)
    r.reset_clock()
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value={"choice": "wake_reason"}))
    out = send(r, "芝士的号亮着，人却没回来，跟小林一样", "dm:27", ghost_adopted=True)
    assert out["decision"] == "silent" and not r.session.state.values["awake"]
    critical.classify.return_value = {"choice": "warm_27"}
    send(r, "我陪着你", "dm:27", ghost_adopted=True)
    assert not r.pending
    critical.classify.return_value = {"choice": "wake_reason"}
    send(r, "芝士跟小林一样，再没说过一句话", "dm:27")
    assert r.session.state.values["awake"]
    trust = r.session.state.values["trust27"]
    critical.classify.return_value = {"choice": "cold_27"}
    send(r, "你也会和小林一样消失", "dm:27", ghost_adopted=True)
    assert r.session.state.values["trust27"] == trust - 20
