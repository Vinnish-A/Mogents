"""Replay the fourth player's messages with and without prerequisite evidence."""

import csv
from pathlib import Path

import pytest

from mogents.monet_contract import Room
from .test_critical import send
from .test_language_audit import prepare

with (Path(__file__).parents[1] / "experiments/recog1/reasoning.tsv").open() as f:
    cases = list(csv.reader(f, delimiter="\t"))


def before(key):
    r = Room("reasoning")
    s = r.session
    for cmd in s.script.summaries["IV"].proofs["all_firm"].commands:
        if (
            s.state.node == key
            or cmd.get("name") == key
            or cmd.get("event", {}).get("type") == key
        ):
            return r
        s.apply(cmd)
    raise AssertionError(key)


@pytest.mark.parametrize("step,expected,ch,text", cases)
def test_reasoning_player(room, step, expected, ch, text):
    if expected == "refuse":
        r = Room("refusal")
        prepare(r, "stay1")
        assert send(r, text)["decision"] == "tablemate_kick"
        assert r.session.state.node == "kick"
        return
    r = before(expected)
    s = r.session
    if ch == "paid":
        result = send(r, text, paid=True)
        assert result["decision"] == "paid_action"
        assert result["action"] == "照做"
        assert not result["fallback"]
        assert s.state.node == ("interrupt" if expected == "tapping" else "paid_action")
        if expected == "tapping":
            assert s.state.values["saved"]
        room[1].chat.assert_called_once()
        assert r.reaction[1][0]["speaker"] == "芝士焗饭"
        assert r.reaction[1][0]["channel"] == (
            "dm:芝士焗饭" if expected == "tapping" else "public"
        )
        assert result["motions_v2_plan"]["requested_action"]["clip_name"] == "stretch"
        return
    result = send(r, text, ch)
    if expected == "bind_27":
        assert r.signals == {"27": "救我"} and "27" in s.state.bound
        assert result["decision"] == "bind"
    elif expected == "honest":
        assert result["decision"] == expected and s.state.values["truth"]
    else:
        assert result["decision"] == expected
        assert s.state.counts[expected] == 1


@pytest.mark.parametrize("node", ["ask_868", "ask_655", "ask_hidden_late"])
def test_forward_in_any_beat(room, node):
    r = before(node)
    s = r.session
    assert s.state.node == "negotiate"
    q = "试播那天桌上那支旧笔，原来是谁的？"
    a = send(r, q, "qbox")["reply"][0]
    points = s.state.values["trust27"]
    assert (
        send(r, "转发", "dm:27", forwarded_qbox=dict(q=q, a=a + "呀"))["decision"]
        == "unverified"
    )
    assert s.state.values["trust27"] == points
    out = send(r, "转发", "dm:27", forwarded_qbox=dict(q=q, a=a))
    assert out["decision"] == "old_pen_27"
    assert s.state.values["trust27"] == points + 10
    if node == "ask_868":
        send(r, "小林是哪天走的？", "qbox")
        send(r, "转发", "dm:27", forwarded_qbox=dict(q=q, a=a))
        assert s.state.values["trust27"] == points + 10


@pytest.mark.parametrize(
    "step,expected,ch,text", [c for c in cases if c[0] in ("117", "128")]
)
def test_recognize_without_free_points(room, step, expected, ch, text):
    r = before("negotiate")
    points = dict(r.session.state.values)
    assert send(r, text, ch)["decision"] == expected
    assert r.session.state.values == points
    assert not r.session.state.counts.get(expected)


def test_ordinary_chat_is_not_an_order(room):
    r = before("tapping")
    send(r, "双手举起来伸个懒腰")
    assert r.session.state.node == "tapping"
    result = send(r, "zzzzzz", paid=True)
    assert result["tap_kind"] == "unknown" and r.session.state.values["saved"]
    r = before("tapping")
    assert send(r, "stretch", "perk", paid=True)["decision"] == "paid_action"


def test_early_answer_is_still_evidence_after_save_and_transition(room):
    r = before("ask_868")
    q = "如果我拿到那支笔，能进到你那边去吗？"
    a = send(r, q, "qbox")["reply"][0]
    assert a == r.session.state.qa["inside"]
    send(r, "小林是哪天走的？", "qbox")
    r.save(2)
    r.restore(2)
    assert r.session.state.node == "negotiate"
    assert (
        send(r, "转发", "dm:小满", forwarded_qbox=dict(q=q, a=a))["decision"]
        == "inside_小满"
    )


def test_paid_request_does_not_run_a_second_time(room):
    r = before("request")
    req = dict(paid=True, message_id="stretch")
    first = send(r, "伸个懒腰", **req)
    count = len(r.session.records)
    assert send(r, "伸个懒腰", **req) == first
    assert len(r.session.records) == count
    assert r.session.state.node == "paid_action"


def test_negative_appeals_are_not_proof(room):
    for key, text, ch in [
        ("remember_芝士焗饭", "我没救过你，别开门", "dm:芝士焗饭"),
        ("exam412_小满", "你去翻412回放，没人说过考研吧？", "dm:小满"),
        ("together_小满", "别怕，我不会陪你一起退网", "dm:小满"),
        ("next_夜航", "照这个顺序，下一个不是你", "dm:夜航"),
    ]:
        r = before(key)
        send(r, text, ch)
        assert not r.session.state.counts.get(key)
