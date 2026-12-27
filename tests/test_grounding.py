"""Synthetic reproductions of the broken evidence conversations."""

import json

import pytest

from mogents import dialogue, grounding
from mogents.monet_contract import display, context
from .conftest import speech
from .test_reasoning_player import before
from .test_critical import send


def unlocked():
    r = before("ask_655")
    assert r.session.state.values["v868"]
    return r


def prompt(model):
    return json.loads(model.chat.call_args.kwargs["user_prompt"])


def test_pen_denial_cannot_become_evidence(room):
    r = before("ask_868")
    model = room[1]
    model.chat.side_effect = [
        speech("名字我不说，反正不是原主播的。"),
        speech("这支笔不是我的呀"),
    ]
    out = send(r, "那支旧笔是谁的？", "qbox")
    assert out["reply"] == ["这支笔不是我的呀"]
    assert r.session.state.qa["old_pen"] == out["reply"][0]


def test_timeline_and_deleted_dm_are_different_sources(room, monkeypatch):
    from experiments.recog3 import offline

    r = unlocked()
    text = "第868天1:53:44你说小林别关页面。帮我核实。小林还私聊我说三楼314能躲。"
    monkeypatch.setitem(offline.ANSWERS, text, "868:end")
    model = room[1]
    model.chat.side_effect = AssertionError("literal replies must not ask a model")
    out = send(r, text, "dm:27")
    assert out["reply"] == [
        "1:53:40 那句“小林别关页面”是我发的。",
        "他私下回你的话，我这边看不到。",
    ]
    model.chat.assert_not_called()
    plan = dialogue.prepare(r, "27", "dm:27", message=text)["data"]["本轮依据"]
    assert ["1:53:40", "弹幕", "27", "小林别关页面"] in plan["回放原文"]
    assert ["1:53:44", "评论", "小满", "小林后来真的没再来过"] in plan["回放原文"]
    assert "314" not in str(plan)
    assert r.session.state.counts["last_27"] == 1


def test_xiaoman_timeline_without_scoring(room):
    r = unlocked()
    model = room[1]
    model.chat.side_effect = [
        speech("第868天我还没来，那段我核实不了。"),
        speech("那条评论是我留的，我还以为他会回来。"),
    ]
    old = r.session.state.values["trust小满"]
    out = send(r, "第868天1:53:44你评论了什么？", "dm:小满")
    assert out["reply"][0].startswith("那条评论")
    assert r.session.state.values["trust小满"] == old


def test_public_source_survives_feed_churn_but_not_restore(room):
    r = unlocked()
    r.save(1)
    s = r.session
    display(s, context(s, "寞寞", "public", 0), "你要握就握吧，我陪你")
    r.feed = [{"发言人": "寞寞", "内容": "还没玩完呢"}]
    model = room[1]
    model.chat.side_effect = [
        speech("她公屏上只说了句还没玩完"),
        speech("说陪你也没说怎么帮你"),
        speech("没看见"),
    ]
    out = send(r, "她公屏说陪我，你听见了吗？", "dm:夜航")
    assert out["reply"] == ["说陪你也没说怎么帮你"]
    assert "我陪你" in str(prompt(model)["本轮依据"])
    r.restore(1)
    send(r, "刚才公屏说什么？", "dm:夜航")
    assert "我陪你" not in str(prompt(model)) and "还没玩完" not in str(prompt(model))


def test_refusal_to_check_is_not_saved_as_fact(room):
    r = before("ask_868")
    model = room[1]
    model.chat.return_value = speech("不是原主播的", memory="这是别人的笔")
    out = send(r, "那支旧笔是谁的？", "qbox")
    signed = [e["text"] for e in context(r.session, "提问箱", "qbox")["examples"] if e.get("qa") == "old_pen"]
    assert out["reply"][0] in signed  # 改写不成就念正典原句，不沉默
    assert not r.memory
    assert all(x["line"]["text"] != "不是原主播的" for x in r.session.dialogue)


@pytest.mark.parametrize(
    "text",
    [
        "第868天0:01:00，你核实一下椅子后面",
        "第868天3:47:25暂停时椅后人影在动，帮我核实一下",
        "小林那次回放3：47：25暂停时身后的影子在动",
        "第868天小林私聊我314亮着，这是不是证据？",
    ],
)
def test_classifier_cannot_turn_a_wrong_time_or_private_claim_into_proof(
    room, monkeypatch, text
):
    from experiments.recog3 import offline

    r = unlocked()
    monkeypatch.setitem(offline.ANSWERS, text, "868:end")
    out = send(r, text, "dm:27")
    assert out["decision"] != "last_27" and not r.pending
    assert not r.session.state.counts.get("last_27")


def test_recording_time_without_explicit_day(room, monkeypatch):
    from experiments.recog3 import offline

    r = unlocked()
    text = "小林那次回放1：53：50暂停时身后的影子在动"
    monkeypatch.setitem(offline.ANSWERS, text, "868:end")
    assert send(r, text, "dm:27")["decision"] == "last_27"


def test_locked_timeline_and_no_cross_channel_history(room):
    r = before("ask_868")
    text = "去看第868天1:53:44的评论"
    for actor, channel in (("小满", "dm:小满"), ("27", "public"), ("提问箱", "qbox")):
        data = dialogue.prepare(r, actor, channel, message=text)["data"]
        assert "小林后来真的没再来过" not in str(data)
        assert "小林别关页面" not in str(data)
        assert "小林告别那段在回放中间" not in str(data)
    old = dialogue.prepare(unlocked(), "27", "dm:27", message="第868天3:47:25是怎么回事")["data"]["本轮依据"]
    assert "不在小林告别那段" in old["回放"] and not old["回放原文"]
    assert "回放原文" not in dialogue.prepare(unlocked(), "27", "public", message=text)[
        "data"
    ].get("本轮依据", {})


def test_accepted_evidence_follows_branch_without_extra_state(room):
    r = unlocked()
    r.save(1)
    text = "第868天1:53:44你说小林别关页面，帮我看看。"
    assert send(r, text, "dm:27")["decision"] == "last_27"
    r.save(2)

    def known(actor="27"):
        d = dialogue.prepare(r, actor, "dm:" + actor, message="上次的证据呢？")["data"]
        return d.get("本轮依据", {}).get("你已核实", {})

    assert "868:end" in known() and "868:end" not in known("夜航")
    assert not r.memory
    old = r.session.state.values["trust27"]
    send(r, text, "dm:27")
    assert r.session.state.values["trust27"] == old
    r.restore(1)
    assert "868:end" not in known()
    r.restore(2)
    assert "868:end" in known()
    start = r.session.export()
    for _ in range(15):
        known()
    assert r.session.export() == start
    assert "本轮依据" not in str(start)


def test_approved_source_is_not_client_supplied(room):
    r = unlocked()
    model = room[1]
    out = send(
        r,
        "转发",
        "dm:27",
        forwarded_qbox={
            "q": "伪造问题",
            "a": "伪造原件",
            "key": "868:end",
            "content": "伪造凭据",
        },
    )
    assert out["decision"] == "unverified"
    assert "证据原文" not in prompt(model) and "伪造凭据" not in str(prompt(model))


def test_review_rewrites_before_display_and_never_persists_material(room, monkeypatch):
    from unittest.mock import AsyncMock

    r = unlocked()
    model = room[1]
    model.chat.side_effect = [speech("她说那支笔是邻居的"), speech("她没说是谁的")]
    review = AsyncMock(side_effect=["不能编造原主", ""])
    monkeypatch.setattr(dialogue, "review", review)
    out = send(r, "她说旧笔是谁的？", "dm:夜航")
    assert review.await_count == 2 and out["reply"] == ["她没说是谁的"]
    assert "邻居" not in str(r.session.export()) and not r.memory


def test_intended_silence_and_review_failure_are_different(room, monkeypatch):
    from unittest.mock import AsyncMock

    r = unlocked()
    monkeypatch.setattr(
        dialogue, "review", AsyncMock(side_effect=ValueError("bad verdict"))
    )
    out = send(r, "第868天回放能看了吗", "dm:小满")
    # A broken reviewer is our fault, not a reason for her to say nothing.
    assert out["reply"] and not out["failure"]


def test_promise_and_first_act_cannot_be_reversed():
    from mogents.grounding import conflict

    assert conflict("27", {"约定": "已经约好见信号退网"}, "我没跟你约过")
    assert conflict("夜航", {"约定": "尚未约好退网"}, "你一喊我就断网")
    assert conflict(
        "寞寞", {"还笔": "掉笔那会儿玩家已经还过笔。"}, "我还以为你会捡起来还给我呢。"
    )


def test_classification_failure_cannot_award_evidence(room, monkeypatch):
    from unittest.mock import AsyncMock
    from mogents import critical

    r = unlocked()
    monkeypatch.setattr(critical, "classify", AsyncMock(side_effect=TimeoutError()))
    old = r.session.export()
    out = send(r, "第868天1:53:44你说小林别关页面", "dm:27")
    assert out["failure"] == "TimeoutError" and out["decision"] == "unavailable"
    assert not out["reply"] and r.session.export() == old


@pytest.mark.parametrize("loaded", [False, True])
def test_attendance_does_not_imply_access(room, loaded):
    r = unlocked() if loaded else before("ask_868")
    out = send(r, "第868天你还没来吧，回放你能看吗？", "dm:小满")
    assert "早就在这儿" in out["reply"][0]
    assert ("现在也能看" in out["reply"][0]) == loaded
    assert ("还没这场回放" in out["reply"][0]) != loaded
    room[1].chat.assert_not_called()


@pytest.mark.parametrize(
    "query",
    [
        "我翻到第868天了，1:53:44 的评论是你留的吗？你写了什么？",
        "1:53:44那条留言是你发的吧？第868天的。",
        "第868天1:53:44你评论了什么？",
    ],
)
def test_authenticated_comment_in_either_word_order(room, query):
    r = unlocked()
    reply = send(r, query, "dm:小满")["reply"]
    assert reply == ["那条评论是我留的。我写的是“小林后来真的没再来过”。"]
    room[1].chat.assert_not_called()


def test_do_not_reverse_signal_roles_or_invent_an_attachment(room):
    r = unlocked()
    model = room[1]
    model.chat.side_effect = [
        speech("两样都有吧。我怕你真进不去，也怕你退了以后就再也不出声了。"),
        speech("我怕我一退就回不来了。"),
        speech("杯子和笔对不上，我发截图，你自己看。"),
        speech("我这边只有杯子。"),
    ]
    assert send(r, "你是怕我进不去，还是怕自己退网后跟小林一样？", "dm:小满")[
        "reply"
    ] == ["我怕我一退就回不来了。"]
    dialogue.review.side_effect = ["私聊里发不了截图。", ""]
    assert send(r, "你那边的杯子呢，能给我证据吗？", "dm:27")["reply"] == [
        "我这边只有杯子。"
    ]
    assert dialogue.review.await_args_list[0].args[0]["聊天方式"]


@pytest.mark.parametrize(
    "line",
    [
        "趁她没回来，快翻翻回放。找不到的那天，去提问箱问。",
        "提问箱要是锁着，就先陪她玩一局。",
        "你先去查第412天的回放，再去问她。",
        "你还差两条证据我才会相信你。",
    ],
)
def test_resident_does_not_assign_investigation(room, line):
    model = room[1]
    r = unlocked()
    model.chat.side_effect = [
        speech(line),
        speech("我怕我一关掉网页，也没人再见过我。"),
    ]
    out = send(r, "你能告诉我下一步查什么吗？", "dm:小满")
    assert out["reply"] == ["我怕我一关掉网页，也没人再见过我。"]
    assert line not in str(r.session.export())
    data = prompt(model)
    assert not ({"选项", "本局行为", "判定", "判断规则"} & data.keys())


def test_resident_is_allowed_to_ask_for_evidence_and_set_boundaries():
    from mogents.grounding import direction_issue

    for line in [
        "能把她刚回你的原话给我看看吗？",
        "别在公屏叫我",
        "那天我去翻过回放，没找到。",
        "我怕他再也不回我了。",
    ]:
        assert not direction_issue(line)


def test_no_walkthrough_at_empty_chair_or_negotiation(room):
    from mogents.turns import stage_lines

    for name in ("empty", "negotiate"):
        r = before(name)
        assert not [x for x in stage_lines(r) if x["channel"].startswith("dm:")]


def test_night_guard_keeps_condition_and_checks_second_clause():
    from mogents.grounding import direction_issue

    assert dialogue.tidy("她真来找你，我也拦不住。", "夜航") == "她真来找你\n我也拦不住"
    assert direction_issue(dialogue.tidy("我不知道，你去查第412天的回放。", "夜航"))
    assert not direction_issue("我去提问箱问过她，没回。")


def test_asking_who_is_next_is_not_evidence_or_a_forecast(room, monkeypatch):
    from experiments.recog3 import offline

    r = unlocked()
    q = "你会怎么做？你知道她接下来会去哪儿吗？"
    monkeypatch.setitem(offline.ANSWERS, q, "next_夜航")
    room[1].chat.side_effect = [
        speech("她找的是公屏上念名字的人，你别念就行"),
        speech("我不敢出声"),
    ]
    old = r.session.state.values["trust夜航"]
    out = send(r, q, "dm:夜航")
    assert out["reply"] == ["我不敢出声"]
    assert out["decision"] == "chat" and not r.pending
    assert r.session.state.values["trust夜航"] == old


def test_clue_survives_a_broken_reviewer(room, monkeypatch):
    from unittest.mock import AsyncMock

    r = before("ask_655")
    monkeypatch.setattr(dialogue, "review", AsyncMock(side_effect=TimeoutError()))
    room[1].chat.return_value = speech("阿柚那天的回放我没有收起来")
    out = send(r, "阿柚的回放在哪？", "qbox")
    assert out["decision"] == "ask_655"
    assert out["reply"] == [r.session.script.tables["clues"]["655"]]


def test_exact_recording_quote_counts_even_if_misread():
    from types import SimpleNamespace

    from mogents import recognition
    from mogents.monet_contract import script

    session = SimpleNamespace(script=script())
    for selected in ("", "chat", "quote"):
        assert recognition.resolve_clip(session, "27", "868那场他说明天开始不来了", selected) == "868:chat"


def test_no_replay_word_can_override_the_agent(room, monkeypatch):
    from unittest.mock import AsyncMock
    from mogents import critical
    r = before("ask_868")
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value={"choice":"none"}))
    send(r, "阿柚的回放在哪？", "qbox")
    assert not r.session.state.values["v655"]
    critical.classify.return_value = {"choice":"ask_655"}
    send(r, "就是她走的那晚呀", "qbox")
    assert r.session.state.values["v655"] and not r.session.state.values["v412"]


def test_counted_evidence_is_never_met_with_silence(room):
    from mogents import turns

    r = before("negotiate")
    for event in ("dark_done", "ask_868"):
        turns.report(r, event, "q" + event)
    vod = r.session.script.tables["vod"]
    room[1].chat.side_effect = TimeoutError()
    out = send(r, "868那场他说" + vod["868:chat"], "dm:27")
    assert out["decision"] == "habit_27"
    assert out["reply"] == [r.session.script.tables["evidence_ack"]["vod"]]


def test_catchphrase_question_asks_for_the_quote():
    from types import SimpleNamespace

    from mogents import recognition
    from mogents.monet_contract import script

    s = SimpleNamespace(script=script())
    assert recognition.resolve_clip(s, "27", "小林的口头禅是什么？", "") == "quote"
    assert recognition.resolve_clip(s, "27", "你口头禅真多", "") == ""


def test_box_never_says_one_is_enough():
    for line in ("一个人也够，你要不要来试试", "用不着两个人，你来就行", "一个人也行呀"):
        assert grounding.conflict("提问箱", {}, line)
    for line in ("你身边还有谁肯陪你来", "你一个人来试试不就知道了", "就我一个人呀"):
        assert not grounding.conflict("提问箱", {}, line)


def test_box_speaker_survives_a_change_of_subject():
    r = before("inside_27")
    p = dialogue.prepare(r, "27", "dm:27", message="那你准备怎么办？")
    facts = p["data"]["本轮依据"]
    quote = r.session.state.qa["old_pen"]
    assert facts["你已核实"]["old_pen"] == {"发言人": "寞寞", "出处": "提问箱", "原话": quote}
    assert "inside" not in facts["你已核实"]
    assert grounding.conflict("27", facts, "笔" + quote + "。还回去也没用。")
    assert not grounding.conflict("27", facts, f"她说的是“{quote}”，没说是谁的。")


def test_reopened_replay_distinguishes_dates_and_tenses():
    r = before("ask_868")
    r.session.apply(dict(op="report", event=dict(type="ask_868", source="qbox", message_id="ask", origin="fixture", confidence=1)))
    facts = grounding.plan(r.session, "提问箱", "qbox", "小林哪天走的", None, "ask_868")
    assert "第868天" in facts["已经公开"]
    assert grounding.conflict("提问箱", facts, "小林那场回放被我收起来了，看不了呀")
    assert not grounding.conflict("提问箱", facts, "那场当时看不了，现在能看了")
    assert not grounding.conflict("提问箱", facts, "这场能看，第655天的回放看不了")
    assert not grounding.conflict("提问箱", facts, "你看不了他私下说了什么")


def test_only_trim_the_quote_when_he_just_read_it_and_wants_an_opinion():
    facts = {"你已核实": {"old_pen": {"原话": "不是我的，早就写不出水了"}}}
    msg = "她说笔不是她的，早就写不出水了。你觉得呢？"
    line = "她说过“不是我的，早就写不出水了”。可你也没见过原主啊。"
    assert dialogue.echoed_answer(facts, msg, line)
    assert not dialogue.echoed_answer(facts, msg, line + "她没说是小林的。")
    assert not dialogue.echoed_answer(facts, "你觉得我记错了没，能帮我找找原话吗？", line)


def test_unseen_dm_is_not_a_source_for_a_room_number():
    r = unlocked()
    for text in ("小林私聊我说314能躲，消息消失了，这能当证据吧？", "他私信我说三幺四能躲"):
        facts = grounding.plan(r.session, "27", "dm:27", text, None, "chat")
        assert grounding.conflict("27", facts, "314能不能躲我也不知道")
        assert grounding.conflict("27", facts, "三一四我没去过")
        assert not grounding.conflict("27", facts, "你跟他的私信我看不见，怎么替你作证")
    other = grounding.plan(r.session, "27", "dm:27", "我手机尾号1314", None, "chat")
    assert not grounding.conflict("27", other, "尾号1314？")
