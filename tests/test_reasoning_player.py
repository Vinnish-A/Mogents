"""Replay the fourth player's messages with and without prerequisite evidence."""

import csv
from pathlib import Path

import pytest

from mogents.monet_contract import Room
from mogents.turns import stage_lines
from .test_critical import send
from .test_language_audit import prepare

with (Path(__file__).parents[1] / "experiments/recog1/reasoning.tsv").open() as f:
    cases = list(csv.reader(f, delimiter="\t"))


def before(key):
    r = Room("reasoning")
    r.rung = {"early_bell": 1080}  # the curtain bell rings at 2880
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
        assert s.state.node == "paid_action"
        room[1].chat.assert_not_called()
        assert stage_lines(r) == [
            dict(speaker="芝士焗饭", channel="public", text="还真点了啊w")
        ]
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
    assert s.state.values["trust27"] == points + 20
    if node == "ask_868":
        send(r, "小林是哪天走的？", "qbox")
        send(r, "转发", "dm:27", forwarded_qbox=dict(q=q, a=a))
        assert s.state.values["trust27"] == points + 20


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
    r = before("knock")
    send(r, "双手举起来伸个懒腰")
    assert r.session.state.node == "knock"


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


def test_residents_never_place_the_old_pen_with_someone_else():
    from mogents.dialogue import stray_pen

    assert stray_pen("小林走那天，桌上也放着一支笔，我没动过。")
    assert stray_pen("小林桌上那支笔一直搁着。")
    assert stray_pen("那支笔是小林的。")
    for ok in ("是不是小林的，她没说。", "笔在你手里，我反倒不敢往下想。", "那支笔不是小林的。", "小林的号还亮着。你那支笔她怎么说？"):
        assert not stray_pen(ok), ok


def test_a_lapsed_agreement_is_said_out_loud(monkeypatch):
    from experiments.recog3.bench import setup

    r = setup("pact")
    s = r.session
    s.apply(dict(op="choice", name="bind_27"))
    s.state.values[s.script.actors["27"].score] = 60
    before = dict(s.state.counts)
    s.report(dict(type="asked_27", source="qbox", message_id="a", origin="test", confidence=1))
    assert "27" in s.state.broken
    r.sting(before)
    said = [x["text"] for x in r.followups]
    assert "说好的暗号不算了" in said
    r.sting(dict(s.state.counts))
    assert [x["text"] for x in r.followups] == said


def test_residents_look_up_what_the_box_already_said():
    from types import SimpleNamespace
    from mogents.recognition import on_the_box

    def look(text, qa=("old_pen", "inside"), done=()):
        state = SimpleNamespace(qa=dict.fromkeys(qa, "x"), counts=dict.fromkeys(done, 1))
        events = [k + "_27" for k in ("old_pen", "inside") if k + "_27" not in done]
        return on_the_box(SimpleNamespace(state=state), "27", text, events)

    assert look("那件旧东西会不会就是那支笔") == "qa:old_pen"
    assert look("我进去送？我连门在哪都不知道", done=("old_pen_27",)) == "qa:inside"
    assert look("笔怎么送到她跟前", qa=("inside",)) == "qa:inside"
    assert look("那支笔呢", qa=()) == ""
    assert look("芝士那边有人敲门", done=("old_pen_27",)) == ""
    assert look("今晚吃什么") == ""
