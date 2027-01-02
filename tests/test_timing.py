import asyncio
import pytest
from .conftest import speech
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
    model = room[1]
    model.chat.return_value = speech("我对过你说的画面了，杯子真没动")
    asyncio.run(r.finish_messages())
    assert [(x["speaker"], x["text"]) for x in r.followups] == [
        ("27", "我对过你说的画面了，杯子真没动")
    ]
    model.chat.reset_mock()
    asyncio.run(r.finish_messages())
    model.chat.assert_not_called()


def test_early_clip_and_recipient(room):
    r = before("archive")
    send(r, "去看412回放最后", "dm:夜航")
    assert not r.pending
    send(r, "橘子汽水是哪天走的", "qbox")
    send(r, "去看412回放最后", "dm:夜航")
    r.save(1)
    r.restore(1)
    cmds = r.session.script.summaries["IV"].proofs["all_firm"].commands
    start = next(i for i, c in enumerate(cmds) if c.get("elapsed") == 1020)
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
    start = next(i for i, c in enumerate(cmds) if c.get("elapsed") == 1020)
    for c in cmds[start:]:
        r.apply(c)
        if c.get("event", {}).get("type") == "dark_done":
            break
    assert "old_pen_27" not in r.session.state.counts
    answer = "那支旧笔不是我的"
    room[1].chat.side_effect = [speech(answer), speech("她亲口说不是她的，那我信了")]
    asyncio.run(r.finish_messages())
    assert r.session.state.qa["old_pen"] == answer != a
    assert any(x.get("question") == q and x["text"] == answer for x in r.followups)
    assert r.session.state.counts["old_pen_27"] == 1
    # The late answer sits far from its question, and forwarding it still counts.
    room[1].chat.side_effect = None
    out = send(r, "转发", "dm:小满", forwarded_qbox={"q": q, "a": answer})
    assert out["decision"] == "old_pen_小满" and r.session.state.counts["old_pen_小满"] == 1


def test_old_post_is_genuine_but_never_evidence(room):
    r = before("negotiate")
    post = dict(q="第868天以后他还来吗", a="一直都在")
    points = dict(r.session.state.values)
    assert send(r, "转发", "dm:27", forwarded_qbox=post)["decision"] == "unverified"
    out = send(r, "转发", "dm:27", forwarded_qbox=post, forwarded_post=True)
    assert out["decision"] == "irrelevant" and out["reply"]
    prompt = room[1].chat.call_args.kwargs["user_prompt"]
    assert post["q"] in prompt and post["a"] in prompt
    assert r.session.state.values == points


def test_27_ignores_an_old_post_until_he_is_woken(room):
    r = Room("unanswered")
    for c in r.session.script.summaries["IV"].proofs["another_light"].commands:
        if r.session.state.node == "negotiate":
            break
        r.apply(c)
    out = send(r, "转发", "dm:27", forwarded_qbox=dict(q="主播多高？", a="156，不高"), forwarded_post=True)
    assert out["decision"] == "silent" and not out["reply"]


def test_proposal_can_be_cancelled(room):
    r = before("negotiate")
    send(r, "我发“今天雨好大”，你就断网", "dm:27")
    assert r.pending and not r.signals
    send(r, "之前的暗号作废", "dm:27")
    assert not r.pending and not r.signals


def test_absolute_clock_and_no_early_lock(room, monkeypatch):
    r = before("negotiate")
    monkeypatch.setattr(r, "elapsed", lambda: 2760)
    assert "stall" not in r.view()["choices"]
    assert r.session.state.node == "negotiate"
    monkeypatch.setattr(r, "elapsed", lambda: 2879)
    r.save(1)
    r.restore(1)
    assert r.view()["remaining"] == 1
    monkeypatch.setattr(r, "elapsed", lambda: 2880)
    r.advance()
    assert r.session.state.node == "clear"
    assert r.session.state.summaries["IV"]["fields"]["27"] == "idle"


def test_27_walkout_once_others_can_still_talk(room, monkeypatch):
    r = Room("unanswered")
    r.rung = {"early_bell": 1080}
    monkeypatch.setattr(r, "elapsed", lambda: 1900 if r.session.stage()["act"] == "IV" else 0)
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
    # Writing to 夜航 restarts the stall clock; the message 27 never receives does not.
    assert r.view()["remaining"] == 180


def test_fourth_stall_survives_public_chat_and_restore(room, monkeypatch):
    r = before("empty")
    now = 1300
    monkeypatch.setattr(r, "elapsed", lambda: now)
    assert r.view()["stall_in"] == 300
    now += 180
    r.apply(dict(op="timeout", elapsed=180))
    r.apply(dict(op="action_settled", name="back"))
    now += 30
    r.session.report(None, dict(channel="public", text="晚上好"))
    assert r.view()["stall_in"] == 90
    r.save(1)
    now += 89
    r.restore(1)
    assert r.view()["remaining"] == 1
    now += 1
    r.advance()
    assert r.session.state.node == "clear"
    assert r.session.records[-1]["command"]["name"] == "stall"
    assert r.session.state.summaries["IV"]["fields"]["小满"] == "idle"


def test_writing_to_residents_restarts_stall_without_replies(room, monkeypatch):
    r = before("negotiate")
    now = 1500
    monkeypatch.setattr(r, "elapsed", lambda: now)
    assert r.view()["remaining"] == 180
    for channel in ("dm:27", "qbox", "replay:868", "dm:小满"):
        now += 120
        r.advance()
        assert r.view()["remaining"] == 60
        r.session.report(None, dict(channel=channel, text="你去看第0天4分39秒"))
        assert r.view()["remaining"] == 180
    now += 120
    r.advance()
    assert r.session.state.node == "negotiate"


def test_only_story_progress_restarts_stall(room, monkeypatch):
    from mogents.turns import report

    r = before("negotiate")
    now = 1500
    monkeypatch.setattr(r, "elapsed", lambda: now)
    assert r.view()["remaining"] == 180
    for i, event in enumerate(("replay_open", "dark_done", "replay_open", "replay_control")):
        now += 120
        r.advance()
        assert r.view()["remaining"] == 60
        assert report(r, event, f"proof-{i}")
        assert r.view()["remaining"] == 180
    now += 120
    r.advance()
    assert r.session.state.node == "negotiate"


def test_archive_uses_original_deadline_after_pause(room, monkeypatch):
    r = before("archive")
    monkeypatch.setattr(r, "elapsed", lambda: 970)
    assert r.view()["remaining"] == 50
    send(r, "小林是哪天走的？", "qbox")
    r.apply(dict(op="choice", name="pause"))
    r.apply(dict(op="action_settled", name="shadow"))
    assert r.view()["remaining"] == 50
    r.apply(dict(op="choice", name="silent"))
    assert r.view()["remaining"] == 50
    monkeypatch.setattr(r, "elapsed", lambda: 1020)
    r.advance()
    assert r.session.state.node == "anonymous"


@pytest.mark.parametrize(
    "node,seconds", [("empty", 180), ("stay1", 30)]
)
def test_refresh_keeps_deadline_and_round(room, node, seconds):
    from mogents.monet_contract import room as get_room
    from .test_language_audit import prepare

    r = get_room("refresh")
    prepare(r, node)
    path = "/api/mogents/story/refresh"
    api = room[0]
    r.since -= 8
    before = r.view()
    assert api.post(path + "/screen", json={"ticket": before["ticket"]}).is_success
    assert api.post(path + "/leave").is_success
    r.left_at -= 3
    r.since -= 3
    after = api.post(path + "/return").json()
    assert after["node"] == node and seconds - 12 < after["remaining"] <= seconds - 11
    assert after.get("tablemate_evasion_count", 0) == 0
    assert after["ticket"] != before["ticket"]


def test_entrance_clock_starts_at_the_greeting(room, monkeypatch):
    import time
    from mogents.monet_contract import room as get_room

    api, sid = room[0], "slow-namer"
    path = "/api/mogents/story/" + sid
    real, mono = time.time_ns, time.monotonic
    late = [0]
    monkeypatch.setattr(time, "time_ns", lambda: real() + late[0] * 10**9)
    monkeypatch.setattr(time, "monotonic", lambda: mono() + late[0])
    r = get_room(sid)  # the page opens a session while the name box is still up
    late[0] = 600
    assert r.elapsed() < 1
    api.get(path)
    late[0] += 50  # nor while he chats without saying 在吗
    assert r.elapsed() < 1
    api.post(path + "/choose/zaima", json={})
    api.get(path)
    late[0] += 3
    first = api.post(path + "/settle", json=dict(name="hello", ticket=api.get(path).json()["ticket"])).json()
    assert first["remaining"] == pytest.approx(first["timeout"], abs=2)
    assert 2 < r.elapsed() < 5
    late[0] += 100  # reloading does not start it again
    api.get(path)
    assert 102 < r.elapsed() < 106
    r.apply(dict(op="choice", name="exam"))
    for name in ("exam", "delivery"):
        r.apply(dict(op="action_settled", name=name))
    assert 193 < api.get(path).json()["not_before"] < 198


def test_talk_before_entry_waits_for_the_story(room):
    """Before 在吗 she chats, but nothing moves; what he already told her is not asked again."""
    from mogents.monet_contract import room as get_room

    api, sid = room[0], "just-in"
    path = "/api/mogents/story/" + sid
    assert api.get(path).json()["node"] == "arrival"
    r = get_room(sid)
    said = api.post("/api/mogents/turn", json=dict(sid=sid, msgs=[dict(text="我在准备考研")])).json()
    assert said["beat"]["reply"] or said["beat"]["viewers"]
    assert r.session.state.node == "arrival" and r.greeted == "exam"
    r.since -= 60
    assert api.post(path + "/timeout", json={}).json()["node"] == "poke"
    assert api.post(path + "/choose/zaima", json={}).json()["node"] == "hello"
    first = api.post(path + "/settle", json=dict(name="hello", ticket=api.get(path).json()["ticket"])).json()
    assert first["node"] == "exam" and first.get("lines", []) == []


def test_never_greeting_gets_him_removed(room):
    from mogents.monet_contract import room as get_room, timing

    api, sid = room[0], "silent"
    path = "/api/mogents/story/" + sid
    for node in timing.GREETING:
        assert api.get(path).json()["node"] == node
        get_room(sid).since -= 60
        api.post(path + "/timeout", json={})
    view = api.get(path).json()
    api.post(path + "/settle", json=dict(ticket=view["ticket"], name="removed")).raise_for_status()
    assert api.get(path).json()["kick"]["cause"] == "zaima" and not get_room(sid).store.meta.exists()
    assert api.post(path + "/return").json()["node"] == "flood"


def test_return_accounts_for_missed_deadline_only_once(room):
    from .test_language_audit import prepare

    r = Room("grace")
    prepare(r, "stay1")
    r.since -= 24
    r.apply(dict(op="leave"))
    r.since -= 10
    after = r.apply(dict(op="return", elapsed=10))
    assert after["node"] == "stay2" and 25 < after["remaining"] <= 26
    assert after["tablemate_evasion_count"] == 1


def test_archive_expiry_during_shadow_response(room, monkeypatch):
    r = before("archive")
    send(r, "小林是哪天走的？", "qbox")
    r.apply(dict(op="choice", name="pause"))
    r.apply(dict(op="action_settled", name="shadow"))
    monkeypatch.setattr(r, "elapsed", lambda: 1021)
    r.advance()
    assert r.session.state.node == "anonymous"


def test_archive_question_budget_and_dates(room):
    r = before("archive")
    model = room[1]
    assert r.view()["qbox_quota"] == 3
    for i, line in enumerate(("十一月十六号", "在桌上呢", "已经喝过了")):
        model.chat.return_value = speech(line)
        result = send(r, ("一千天几号", "笔呢", "喝水了吗")[i], "qbox",
                      dates={"1000": "11月16日"}, message_id=str(i))
        assert result["reply"] == [line]
        assert result["qbox_quota"] == 2 - i
        assert result["qbox_closed"] == (i == 2)
        assert "11月16日" in model.chat.call_args.kwargs["user_prompt"]
    assert send(r, "在吗", "qbox")["decision"] == "locked"
    assert model.chat.call_count == 3

@pytest.mark.parametrize("end", ["game_end", "dark_lost", "dark_done"])
def test_long_game_stops_inactivity_until_exit(room, monkeypatch, end):
    from mogents.turns import report

    r = before("negotiate")
    now = 1500
    monkeypatch.setattr(r, "elapsed", lambda: now)
    assert r.view()["stall_in"] == 180
    now += 150
    assert report(r, "game_start", "begin")
    assert r.view()["stall_in"] is None
    now += 195
    r.advance()
    assert r.session.state.node == "negotiate"
    assert r.view()["stall_in"] is None
    assert report(r, end, "end")
    assert r.view()["stall_in"] == 180
    now += 179
    r.advance()
    assert r.session.state.node == "negotiate"
    now += 1
    r.advance()
    assert r.session.state.node == "clear"


def test_game_cannot_extend_normal_curtain_or_pause_restored_slot(room, monkeypatch):
    from mogents.turns import report

    r = before("negotiate")
    now = 2460
    monkeypatch.setattr(r, "elapsed", lambda: now)
    assert r.view()["remaining"] == 180
    assert report(r, "game_start", "first")
    assert r.view()["remaining"] == 420
    r.save(1)
    now += 60
    r.restore(1)
    assert r.view()["stall_in"] == 120
    assert report(r, "game_start", "second")
    now = 2880
    r.advance()
    assert r.session.state.node == "clear"
    assert r.session.records[-1]["command"]["op"] == "timeout"


def test_everyone_who_promised_says_one_last_thing_after_the_stream_ends(room, monkeypatch):
    r = before("negotiate")
    monkeypatch.setattr(type(r), "exited", property(lambda self: ["小满", "27"]))
    r.session.state.node = "C"
    monkeypatch.setattr(r, "outcome", lambda: dict(dead=["27"], broken={"夜航": dict(reason="not_called")}))
    room[1].chat.return_value = speech("外面没声了")
    asyncio.run(r.aftermath())
    assert set(r.last_words) == {"小满", "夜航"}
    room[1].chat.reset_mock()
    asyncio.run(r.aftermath())
    room[1].chat.assert_not_called()


def test_one_clock_for_the_whole_room():
    from mogents.monet_contract import timing

    def shows(t, bell=None):
        p = timing.pomodoro(t, bell)
        return p["mode"], p["left"]

    assert shows(0) == ("focus", 300) and shows(299) == ("focus", 1)
    assert shows(300) == ("break", 300) and shows(600) == ("focus", 1500)
    assert shows(1080) == ("focus", 1020)  # 芝士灭灯前，钟上还剩十几分钟
    assert shows(1080, 1080) == ("break", 300) and shows(1380, 1080) == ("focus", 1500)
    assert shows(2880, 1080) == ("break", 300)


def at_the_door(monkeypatch, key="early_bell"):
    r = before(key)
    clock = [1080]
    r.rung = {}
    monkeypatch.setattr(r, "elapsed", lambda: clock[0])
    r.ring()
    while r.session.state.node != "knock":
        r.apply(dict(op="action_settled", name=r.session.state.node))
    assert r.view()["pomodoro"] == dict(mode="break", left=300) and r.view()["absent"]
    return r, clock


def test_nobody_answers_him(room, monkeypatch):
    r, clock = at_the_door(monkeypatch)
    clock[0] += 20
    r.advance()
    assert r.view()["interruption"]["lines"] == ["主播不是在椅子上坐着吗", "那肯定不是她啊"]
    r.apply(dict(op="finish", name="excuse"))
    clock[0] += 24
    r.advance()
    assert r.session.state.node == "knock"
    clock[0] += 1
    r.advance()
    assert r.session.state.active == ("action", "taken")
    r.apply(dict(op="action_settled", name="taken"))
    clock[0] = 1379
    r.advance()
    assert r.session.state.node == "gone"
    clock[0] = 1380
    r.advance()
    assert r.session.state.node == "round" and r.view()["pomodoro"]["mode"] == "focus"


def test_talking_buys_time_until_the_last_minute(room, monkeypatch):
    r, clock = at_the_door(monkeypatch)
    room[1].chat.return_value = speech("还在敲...")
    while clock[0] < 1280:
        clock[0] += 40
        r.advance()
        assert r.session.state.node == "knock"
        if r.session.state.active:
            r.apply(dict(op="finish", name="excuse"))
        send(r, "你先别动", "dm:芝士焗饭", message_id=str(clock[0]))
    clock[0] = 1320
    r.advance()
    assert r.session.state.node == "taken"


def test_a_kick_at_the_door_brings_her_back(room, monkeypatch):
    from mogents.turns import report

    r, clock = at_the_door(monkeypatch)
    for i in range(4):
        report(r, "offence", str(i))
        while r.session.state.active and r.session.state.active[1] != "kick":
            r.apply(dict(op="finish", name=r.session.state.active[1]))
    clock[0] += 200
    r.advance()
    assert r.session.state.active == ("insert", "kick")
    monkeypatch.setattr("mogents.monet_contract.time.monotonic", lambda: clock[0])
    r.apply(dict(op="finish", name="kick"))
    assert r.session.state.node == "knock" and r.view()["kick"]["remaining"] == 30
    clock[0] += 20
    r.apply(dict(op="return", elapsed=0))
    assert r.session.state.node == "recalled" and r.session.state.values["saved"]


def kicked(r, clock, monkeypatch, key="shots"):
    from mogents.turns import report

    monkeypatch.setattr("mogents.monet_contract.time.monotonic", lambda: clock[0])
    assert report(r, key, f"{key}-{len(r.session.records)}")
    while r.session.state.active != ("insert", "kick"):
        kind, name = r.session.state.active
        r.apply(dict(op="action_settled" if kind == "action" else "finish", name=name))
    r.apply(dict(op="finish", name="kick"))


def test_the_kick_count_is_kept_with_the_run(room, monkeypatch):
    r, clock = at_the_door(monkeypatch)
    r.save(1)
    kicked(r, clock, monkeypatch)
    r.apply(dict(op="return", elapsed=0))
    kicked(r, clock, monkeypatch)
    clock[0] += 6
    r.save(2)
    assert r.view()["kick"] == dict(counts=dict(shots=2), times=2, cause="shots", remaining=9)
    r.restore(1)
    assert r.view()["kick"] == dict(counts={}, times=0, cause=None) and not r.outside
    r.restore(2)
    assert r.outside and r.view()["kick"]["times"] == 2
    assert Room("fresh").view()["kick"]["times"] == 0


def test_closing_the_page_runs_out_the_time_outside(room, monkeypatch):
    r, clock = at_the_door(monkeypatch)
    kicked(r, clock, monkeypatch)
    clock[0] += 32
    r.advance()
    assert r.outside
    clock[0] += 2
    r.advance()
    assert r.session.state.node == "dead" and r.view()["kick"]["cause"] == "shots"


def test_warning_keeps_one_interruption_through_the_refund(room, monkeypatch):
    r, _ = at_the_door(monkeypatch)
    before = r.ticket
    assert r.excuse()
    assert r.ticket != before
    interrupted = r.ticket
    r.apply(dict(op="choice", name="paid_action"))
    assert r.ticket == interrupted
    assert r.session.state.active == ("insert", "excuse")
    assert r.view()["node"] == "refund_wait"
    r.apply(dict(op="finish", name="excuse"))
    assert r.ticket != interrupted and not r.session.state.active
    assert r.session.state.node == "refund_wait"
    r.apply(dict(op="timeout", elapsed=10))
    assert r.session.state.node == "knock"
    assert not r.excuse()
    assert "use_wand" in r.view()["choices"]
    assert not r.view()["saved"]
