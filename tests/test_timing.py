import pytest
from .test_critical import send
from .test_reasoning_player import before
from mogents.monet_contract import Room


def test_early_observation_saved_and_consumed_once(room):
    r = before("desync")
    assert send(r, "我这边她没喝水", "dm:27")["decision"] == "pending"
    assert not r.session.state.values["truth"]
    r.save(1)
    r.restore(1)
    for name in ["desync", "compare"]:
        r.apply(dict(op="action_settled", name=name))
    assert r.session.state.node == "believed"
    assert r.session.state.values["truth"] and not r.pending
    assert any("之前" in x["text"] for x in r.followups)


def test_early_clip_and_recipient(room):
    r = before("archive")
    send(r, "去看412回放最后", "dm:夜航")
    assert not r.pending
    send(r, "橘子汽水是哪天走的", "qbox")
    send(r, "去看412回放最后", "dm:夜航")
    r.save(1)
    r.restore(1)
    cmds = r.session.script.summaries["IV"].proofs["all_firm"].commands
    start = next(i for i, c in enumerate(cmds) if c.get("name") == "continue")
    for c in cmds[start:]:
        if r.session.state.node == "empty":
            break
        r.apply(c)
    assert r.session.state.counts["orange_夜航"] == 1 and not r.pending
    assert r.session.state.values["trust夜航"] == 30


def test_early_forward_only_consumed_after_answer(room):
    r = before("archive")
    q = "那支旧笔是谁的？"
    a = send(r, q, "qbox")["reply"][0]
    assert not r.session.state.qa
    assert (
        send(r, "转发", "dm:27", forwarded_qbox={"q": q, "a": a + "呀"})["decision"]
        == "unverified"
    )
    send(r, "转发", "dm:27", forwarded_qbox={"q": q, "a": a})
    assert "old_pen_27" not in r.session.state.counts
    cmds = r.session.script.summaries["IV"].proofs["all_firm"].commands
    start = next(i for i, c in enumerate(cmds) if c.get("name") == "continue")
    for c in cmds[start:]:
        r.apply(c)
        if c.get("event", {}).get("type") == "dark_done":
            break
    assert r.session.state.qa["old_pen"] != a
    assert r.session.state.counts["old_pen_27"] == 1


def test_proposal_can_be_cancelled(room):
    r = before("negotiate")
    send(r, "我发“今天雨好大”，你就断网", "dm:27")
    assert r.pending and not r.signals
    send(r, "之前的暗号作废", "dm:27")
    assert not r.pending and not r.signals


def test_absolute_clock_and_no_early_lock(room, monkeypatch):
    r = before("negotiate")
    assert "done" not in r.view()["choices"]
    with pytest.raises(ValueError):
        r.apply(dict(op="choice", name="done"))
    monkeypatch.setattr(r, "elapsed", lambda: 2819)
    r.save(1)
    r.restore(1)
    assert r.view()["remaining"] == 1
    monkeypatch.setattr(r, "elapsed", lambda: 2820)
    r.advance()
    assert r.session.state.node == "clear"
    assert r.session.state.summaries["IV"]["fields"]["27"] == "idle"


def test_27_walkout_once_others_can_still_talk(room, monkeypatch):
    r = Room("unanswered")
    for c in r.session.script.summaries["IV"].proofs["another_light"].commands:
        if r.session.state.node == "negotiate":
            break
        r.apply(c)
    monkeypatch.setattr(r, "elapsed", lambda: 2100)
    r.advance()
    r.advance()
    assert r.session.state.active == ("insert", "walkout")
    assert r.session.state.counts["walkout"] == 1
    assert send(r, "我发救我，你就断网", "dm:夜航")["decision"] == "no_proof"
    assert send(r, "还在吗", "dm:27")["decision"] == "offline"
    assert r.view()["remaining"] == 720
