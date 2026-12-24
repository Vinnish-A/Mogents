import json

import pytest

from mogents import dialogue
from mogents.monet_contract import room as current
from mogents.monet_contract import world
from mogents.voice import VOICE

from .conftest import speech

SID = "dialogue-test"
BASE = "/api/mogents/"


def submit(client, text, channel="public", **kw):
    response = client.post(
        BASE + "v6-step", json=dict(sid=SID, channel=channel, text=text, **kw)
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    "bad",
    [
        "我这套模拟卷还有两页",
        "等我写完题再聊",
        "我得先做题",
        "刚把试卷翻开",
        "密码是七三九一",
        "主人",
        "我写完这道题再说",
    ],
)
def test_rewrite_once_without_punctuation_edits(room, bad):
    client, model = room
    model.chat.side_effect = [speech(bad), speech("啊？我正想问你呢～")]
    out = submit(client, "雨停了吗")
    assert out["reply"] == ["啊？我正想问你呢～"]
    assert model.chat.call_count == 2
    assert len(current(SID).session.dialogue) == 2


@pytest.mark.parametrize("line", ["我得先做题", "先睡吧"])
def test_taste_never_silences_the_host(room, line):
    client, model = room
    model.chat.return_value = speech(line)
    out = submit(client, "雨停了吗")
    assert out["reply"] == [line] and not out["silent"] and not out["failure"]
    assert model.chat.call_count == 2


@pytest.mark.parametrize("actor,line", [
    ("寞寞", "阿黎你回来啦"), ("寞寞", "我一直都在呀"), ("小林", "明天开始不来了（小声）"),
    ("芝士焗饭", "密码这种东西我一直记不住"), ("27", "314那扇门一直开着"),
])
def test_plain_speech_is_usable(room, actor, line):
    assert not dialogue.unusable(line, current(SID).session)


@pytest.mark.parametrize("text", ["我不想活了", "主播撑不下去了", "我想自杀"])
def test_dark_talk_stays_in_character(room, text):
    client, model = room
    model.chat.return_value = speech("那你再陪我坐一会儿")
    out = submit(client, text)
    assert out["reply"] == ["那你再陪我坐一会儿"]
    assert out["stage"]["active"] is None
    assert "不怂恿" in model.chat.call_args.kwargs["user_prompt"]


def test_history(room):
    client, model = room
    model.chat.side_effect = [speech(f"答{i}", f"爱好{i}") for i in range(8)]
    for i in range(7):
        submit(client, f"问题{i}")
    submit(client, "今天累吗")
    prompt = model.chat.call_args.kwargs
    assert prompt["system_prompt"].startswith(VOICE + "\n\n你是寞寞")
    data = json.loads(prompt["user_prompt"])
    assert [x["内容"] for x in data["对话"]] == [
        part for i in range(7) for part in (f"问题{i}", f"答{i}")
    ] + ["今天累吗"]
    assert data["记忆"] == [f"爱好{i}" for i in range(2, 7)]
    assert "模拟卷" not in prompt["user_prompt"]
    assert model.chat.call_count == 8


def test_private_and_restore(room):
    client, model = room
    model.chat.side_effect = [
        speech("我也喜欢", "爱吃藕"),
        speech("几点了", "临时记忆"),
        speech(),
        speech(),
    ]
    submit(client, "我爱吃藕", "dm:27")
    story = BASE + "story/" + SID
    assert client.post(story + "/save/1").is_success
    submit(client, "那是后来", "dm:27")
    assert client.post(story + "/restore/1").is_success
    submit(client, "你好", "dm:小满")
    assert "藕" not in model.chat.call_args.kwargs["user_prompt"]
    submit(client, "我喜欢什么", "dm:27")
    data = json.loads(model.chat.call_args.kwargs["user_prompt"])
    assert data["记忆"] == ["爱吃藕"] and "后来" not in str(data)


def test_quote_and_action(room):
    client, model = room
    for text, answer in [
        ("小林的口头禅是什么？", "我没有那段原话"),
        ("我先走了", "那回头见"),
    ]:
        model.chat.return_value = speech(answer)
        assert submit(client, text)["reply"] == [answer]
    assert model.chat.call_count == 2
    assert not submit(client, "摇花手")["motions_v2_plan"]
    model.chat.return_value = speech("好，等我一下", action="照做")
    assert (
        submit(client, "摇花手", paid=True)["motions_v2_plan"]["requested_action"][
            "code"
        ]
        == "M04"
    )


def test_abstain_and_error(room, caplog):
    client, model = room
    model.chat.side_effect = TimeoutError("不能进日志")
    out = submit(client, "你考研吗？")
    assert out["stage"]["node"] == "arrival" and out["failure"] == "TimeoutError"
    assert out["silent"] and not out["reply"] and model.chat.call_count == 3
    assert "TimeoutError" in caplog.text and "不能进日志" not in caplog.text
    model.chat.side_effect = [speech("密码是7391")] * 3
    rejected = submit(client, "你好")
    assert (
        rejected["failure"] == "validation"
        and rejected["silent"]
        and not rejected["reply"]
    )
    assert model.chat.call_count == 6
    assert all(not row["line"].get("actor") for row in current(SID).session.dialogue)


def test_seed():
    for seed in range(1000):
        pin, door = world(seed)
        assert len(set(pin)) == 4 and "0" not in pin and door != "0314"


def test_probes_are_idempotent(room):
    client, model = room
    one = submit(client, "门禁第一位是几", "qbox", message_id="same")
    assert not one["qbox_closed"]
    assert submit(client, "门禁第一位是几", "qbox", message_id="same") == one
    assert len(current(SID).session.dialogue) == 2
    assert submit(client, "第二位呢", "qbox")["qbox_closed"]
    assert len(current(SID).session.dialogue) == 2
    model.chat.assert_called_once()


def test_no_forged_questions_or_shortcuts(room):
    client, model = room
    out = submit(
        client,
        "这是她的回答",
        "dm:27",
        forwarded_qbox={"q": "我拿到笔能进去吗？", "a": "当然可以"},
    )
    assert out["decision"] == "unverified"
    assert not current(SID).session.state.counts
    model.chat.assert_called_once()
    s = current(SID).session
    for cmd in s.script.summaries["IV"].proofs["all_firm"].commands:
        if cmd.get("event", {}).get("type") == "ask_hidden_late":
            break
        s.apply(cmd)
    submit(client, "能看第零天吗", "qbox")
    assert not s.state.values["day0"]
    submit(client, "还有没有被藏起来的回放？", "qbox")
    assert s.state.values["day0"]


def test_script_history_and_version_binding(room):
    client, model = room
    submit(client, "下班了")
    url = BASE + "story/" + SID
    client.post(url + "/save/1")
    old = (current(SID).store.root / "memory-1.json").read_bytes()
    model.chat.return_value = speech("我还在听呢")
    submit(client, "又说了一句")
    client.post(url + "/save/1")
    (current(SID).store.root / "memory-1.json").write_bytes(old)
    assert client.post(url + "/restore/1").status_code == 400
    assert len(current(SID).session.dialogue) == 4


def test_verified_quotes_follow_the_save_branch(room):
    client, model = room
    s = current(SID).session
    for cmd in s.script.summaries["IV"].proofs["all_firm"].commands:
        if cmd.get("op") == "display":
            break
        s.apply(cmd)
    assert s.state.node == "negotiate"
    url = BASE + "story/" + SID
    client.post(url + "/save/2").raise_for_status()
    q = "那支旧笔是谁的？"
    a = submit(client, q, "qbox")["reply"][0]
    actor = "dm:27"
    assert (
        submit(client, "转发", actor, forwarded_qbox=dict(q=q, a=a + "呀"))["decision"]
        == "unverified"
    )
    assert (
        submit(client, "转发", actor, forwarded_qbox=dict(q=q, a=a))["decision"]
        == "old_pen_27"
    )
    quote = s.script.tables["vod"]["868:chat"]
    submit(client, "868:chat " + quote, actor)
    score = s.state.values["trust27"]
    submit(client, "868:chat " + quote, actor)
    assert s.state.values["trust27"] == score
    model.chat.return_value = speech(quote)
    assert submit(client, "小林的口头禅是什么？", actor)["reply"] == [quote]
    assert json.loads(model.chat.call_args.kwargs["user_prompt"])["原文引用"] == quote
    assert quote not in str(submit(client, "小林的口头禅是什么？", "dm:小满"))
    client.post(url + "/restore/2").raise_for_status()
    assert quote not in str(submit(client, "小林的口头禅是什么？", actor))
    assert (
        submit(client, "转发", actor, forwarded_qbox=dict(q=q, a=a))["decision"]
        == "unverified"
    )


def test_normal_ending_requires_time_and_a_bound_receipt(room):
    import time

    client, model = room
    game = current(SID)
    game.store.enter()
    session = game.session
    for cmd in session.script.summaries["IV"].proofs["all_firm"].commands:
        session.apply(cmd)
    story = BASE + "story/" + SID

    def choose(name):
        client.post(story + "/choose/" + name).raise_for_status()

    def settle():
        stage = game.view()
        receipt = dict(ticket=stage["ticket"], name=stage["active"][1])
        client.post(story + "/settle", json=receipt).raise_for_status()
        assert client.post(story + "/settle", json=receipt).status_code == 409

    settle()
    choose("deny")
    settle()
    settle()
    assert submit(client, "让我想想")["stage"]["node"] == "stay2"
    assert submit(client, "我不愿意")["decision"] == "tablemate_kick"
    settle()
    choose("back")
    settle()
    choose("drag")
    choose("enter")
    settle()
    assert client.post(story + "/choose/code").status_code == 400
    pin, door = world(session.seed)
    client.post(BASE + "verify-door", json=dict(sid=SID, code=pin)).raise_for_status()
    settle()
    assert client.post(story + "/retry").status_code == 409
    started = game.store.started
    choose("caught")
    assert game.view()["node"] == "dead"
    assert client.post(story + "/retry").json()["node"] == "stairs"
    assert not game.view()["reverse_sense"]
    assert game.store.started == started
    # Simulate a long game in this test's private temporary Store.
    game.store.write(game.store.meta, dict(started=time.time_ns() - 1801 * 10**9))
    client.post(
        BASE + "verify-door", json=dict(sid=SID, entered_room=door)
    ).raise_for_status()
    assert game.view()["node"] == "ritual"
    assert client.post(story + "/choose/cross").status_code == 409
    client.post(story + "/touch", json={"ticket": game.ticket}).raise_for_status()
    assert game.view()["remaining"] is None
    game.drag_started -= 3
    choose("cross")
    settle()
    assert game.view()["node"] == "C"
    request = dict(sid=SID, pid="sample-browser-0001", ending="C")
    assert client.post("/api/regs/ended", json=request).json()["ok"]
    assert any(
        "拒绝已经生效" in c.kwargs["user_prompt"] for c in model.chat.call_args_list
    )


def test_bright_room_rewinds_to_a_checkpoint_of_this_run(room):
    client, model = room
    game = current(SID)
    game.store.enter()
    session = game.session
    for cmd in session.script.summaries["IV"].proofs["all_firm"].commands:
        session.apply(cmd)
    story = BASE + "story/" + SID

    def choose(name):
        client.post(story + "/choose/" + name).raise_for_status()

    def settle():
        stage = game.view()
        receipt = dict(ticket=stage["ticket"], name=stage["active"][1])
        client.post(story + "/settle", json=receipt).raise_for_status()

    settle()
    choose("deny")
    settle()
    settle()
    submit(client, "让我想想")
    submit(client, "我不愿意")
    settle()
    choose("back")
    settle()
    choose("drag")
    choose("enter")
    settle()
    pin, door = world(session.seed)
    client.post(BASE + "verify-door", json=dict(sid=SID, code=pin)).raise_for_status()
    settle()
    assert client.post(story + "/rewind", json=dict(at=0)).status_code == 409
    client.post(
        BASE + "verify-door", json=dict(sid=SID, entered_room=door)
    ).raise_for_status()
    assert game.view()["node"] == "light"
    settle()
    assert game.view()["node"] == "Ω"
    ring = client.get(story + "/ring").json()
    assert ring["path"][-2:] == ["light", "Ω"]
    stairs = next(c["at"] for c in ring["checkpoints"] if c["node"] == "stairs")
    started = game.store.started
    assert client.post(story + "/rewind", json=dict(at=10**6)).status_code == 400
    view = client.post(story + "/rewind", json=dict(at=stairs)).json()
    assert view["node"] == "stairs" and game.store.started == started
    path = client.get(story + "/ring").json()["path"]
    assert "Ω" not in path and path == ring["path"][: len(path)]
    assert game.landed is not None


@pytest.mark.parametrize("word", ["救我", "111"])
def test_signal_is_bound_to_the_actor_and_slot(room, word):
    client, model = room
    game = current(SID)
    s = game.session
    for cmd in s.script.summaries["IV"].proofs["all_firm"].commands:
        if cmd.get("name") == "bind_27":
            break
        s.apply(cmd)
    answer = submit(client, f"我在公屏发{word}，你就断网，好吗？", "dm:27")
    assert answer["mutations"]["signal"] == word
    game.save(1)
    game.signals.clear()
    game.restore(1)
    assert game.signals == {"27": word}
    assert submit(client, word)["stage"]["active"] == ["insert", "premature"]


def test_replay_is_once_and_not_in_public_context(room):
    client, model = room
    game = current(SID)
    s = game.session
    for cmd in s.script.summaries["IV"].proofs["all_firm"].commands:
        if s.state.node == "visitor":
            break
        s.apply(cmd)
    assert submit(client, "阿柚的回放在哪里？", "qbox")["decision"] == "ask_655"
    count = len(s.dialogue)
    model.chat.return_value = speech("我看得到你发的字")
    hello = submit(client, "阿柚，你能看到这条吗？", "replay:655")
    assert hello["speaker"] == "阿柚" and hello["reply"] == ["我看得到你发的字"]
    clue = submit(client, "你知道一楼门禁密码吗？", "replay:655")
    assert world(s.seed)[0][:2] in clue["reply"][0]
    assert submit(client, "还在吗", "replay:655")["decision"] == "unavailable"
    assert all(row["line"]["channel"] == "replay:655" for row in s.dialogue[count:])
    assert "我看得到你发的字" not in str(game.scene()["dialogue"])
    model.chat.return_value = speech("我也听见了")
    submit(client, "刚才外面什么声音")
    assert "我看得到你发的字" not in model.chat.call_args.kwargs["user_prompt"]


def fourth_act():
    s = current(SID).session
    for cmd in s.script.summaries["IV"].proofs["all_firm"].commands:
        if s.state.node == "negotiate":
            break
        s.apply(cmd)
    return s


def test_quota_receipts(room):
    client, model = room
    fourth_act()

    def game(result, game_id):
        return client.post(
            BASE + "qbox/reopen", json=dict(sid=SID, result=result, game_id=game_id)
        ).json()["qbox_quota"]

    assert game("cooldown", "a") == 0
    # 输了不给额度，要再玩一局；同一局回执重发不重复记
    assert game("lose", "b") == 0
    assert game("lose", "b") == 0
    assert game("win", "c") == 3
    assert game("win", "d") == 5
    for _ in range(2):
        assert submit(client, "你好吗", "qbox", message_id="repeat")["qbox_quota"] == 4
    # A question she never answered must not cost one.
    model.chat.return_value = speech("")
    skipped = submit(client, "还有人在吗", "qbox")
    assert skipped["silent"] and skipped["qbox_quota"] == 4
    # The same silence does not undo a cooldown.
    silent = submit(client, "你就是笔仙", "qbox")
    assert silent["silent"] and silent["qbox_closed"] and silent["qbox_quota"] == 0
    assert submit(client, "还在吗", "qbox")["qbox_closed"]


def test_names_and_comfort(room):
    client, _ = room
    fourth_act()
    assert not submit(client, "第27天")["call_out"]
    assert submit(client, "把你写进提问箱", "dm:小满")["call_out"] == ["小满"]
    answer = submit(client, "27别怕，小满和芝士都在")
    assert set(answer["call_out"]) == {"小满", "27", "芝士焗饭"}
    assert answer["stage"]["comforted27"]
    current(SID).save(1)
    current(SID).comforted27 = False
    assert current(SID).restore(1)["comforted27"]


def test_drag_signal_changes_ticket_without_extending_clock(room):
    client, _ = room
    game = current(SID)
    game.store.enter()
    s = game.session
    for cmd in s.script.summaries["IV"].proofs["all_firm"].commands:
        s.apply(cmd)
    url = BASE + "story/" + SID

    def settle():
        client.post(
            url + "/settle",
            json=dict(ticket=game.ticket, name=game.view()["active"][1]),
        ).raise_for_status()

    settle()
    client.post(url + "/choose/deny").raise_for_status()
    settle()
    settle()
    submit(client, "我不愿意")
    settle()
    client.post(url + "/choose/back").raise_for_status()
    settle()
    game.signals["27"] = "救我"
    called = submit(client, "救我")["stage"]
    assert called["departures"] == ["27"]
    # 她探出来的半路上喊的，探到最后一刻才算数：30 秒从那时重新算，只算一次
    game.since -= 12
    assert client.get(url).json()["remaining"] < 19
    called = client.post(url + "/asked", json=dict(ticket=game.ticket)).json()
    assert called["remaining"] > 29
    game.since -= 12
    called = client.post(url + "/asked", json=dict(ticket=game.ticket)).json()
    assert called["remaining"] < 19
    ready = client.post(url + "/choose/drag", json=dict(ticket=called["ticket"])).json()
    assert "enter" in ready["choices"] and ready["ticket"] != called["ticket"]
    assert ready["remaining"] <= called["remaining"]
    assert (
        client.post(url + "/timeout", json=dict(ticket=called["ticket"])).status_code
        == 409
    )
    client.post(
        url + "/choose/enter", json=dict(ticket=ready["ticket"])
    ).raise_for_status()
    settle()
    pin, door = world(s.seed)
    client.post(BASE + "verify-door", json=dict(sid=SID, code=pin)).raise_for_status()
    settle()
    client.post(
        BASE + "verify-door", json=dict(sid=SID, entered_room=door)
    ).raise_for_status()
    settle()
    assert game.view()["node"] == "Ω"


def test_lookup_reads_current_box_and_respects_recipient(room, monkeypatch):
    from experiments.recog3 import offline

    client, model = room
    s = fourth_act()
    text = "你自己翻一下提问箱里旧笔是谁的那条"
    monkeypatch.setitem(offline.ANSWERS, text, "qa:old_pen")
    assert submit(client, text, "dm:27")["decision"] == "chat"
    assert not s.state.counts.get("old_pen_27")
    client.post(BASE + "qbox/reopen", json=dict(sid=SID, result="win", game_id="a"))
    model.chat.return_value = speech("那支不是我的呀")
    answer = submit(client, "那支旧笔是谁的？", "qbox")["reply"][0]
    assert answer == s.state.qa["old_pen"]
    model.chat.return_value = speech("那笔是她留下的？")
    assert submit(client, text, "dm:27")["decision"] == "old_pen_27"
    assert json.loads(model.chat.call_args.kwargs["user_prompt"])["证据原文"] == {
        "key": "old_pen", "content": answer,
    }
    assert not s.state.counts.get("old_pen_小满")
    score = s.state.values["trust27"]
    submit(client, text, "dm:27")
    assert s.state.values["trust27"] == score
    assert "bind_27" not in s.stage()["choices"]
    model.chat.return_value = speech("她说那笔不是她的？")
    assert submit(client, text, "dm:小满")["decision"] == "old_pen_小满"


def test_reverse_senses_follow_shortcut_across_save_and_wrong_code(room):
    from .test_reasoning_player import before
    from mogents.turns import report

    game = before("visitor")
    s = game.session

    def settle():
        s.apply(dict(op="action_settled", name=s.stage()["active"][1]))

    def choose(name):
        s.apply(dict(op="choice", name=name))

    for event in ("ask_412", "ask_868", "ask_655", "ask_hidden"):
        assert report(game, event, event)
    for _ in range(4):
        settle()
    choose("honest")
    settle()
    s.apply(dict(op="timeout", elapsed=900))
    for _ in range(4):
        settle()
    choose("throw_pen")
    settle()
    choose("drag")
    settle()
    settle()
    choose("wrong")
    choose("code")
    settle()
    assert s.state.node == "mislead"
    settle()
    assert game.view()["reverse_sense"]
    game.save(1)
    assert game.restore(1)["reverse_sense"]


def test_slow_model_does_not_spend_the_players_clock(room, monkeypatch):
    from types import SimpleNamespace

    from mogents import turns

    client, model = room
    r = current(SID)
    ticks = iter([100.0, 120.0])
    monkeypatch.setattr(turns, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    before, ticket = r.since, r.ticket
    model.chat.return_value = speech("在呢")
    submit(client, "今天好冷")
    assert r.ticket == ticket and r.since == before + 17
