import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from mogents import critical, dialogue, monet_contract, turns
from mogents.monet_contract import Room, rules
from .test_language_audit import prepare

REVIEW_FOR_REAL = dialogue.review  # conftest 把它换成了空壳


def send(room, text, channel="public", **kw):
    return asyncio.run(
        turns.play(room, turns.Step(sid=room.sid, text=text, channel=channel, **kw))
    )


@pytest.mark.parametrize(
    "text",
    [
        "不行，我不愿意",
        "不，我不留下。笔我也不还了，我要下线了",
        "对不起，我不能留下。我还要考研……",
        "不了 我要走了",
    ],
)
def test_refusal_from_classifier(room, text):
    r = Room("refusal")
    prepare(r, "stay1")
    assert send(r, text)["decision"] == "tablemate_kick"
    assert r.session.state.node == "kick"
    room[1].chat.assert_called()


@pytest.mark.parametrize("node, choice", [
    ("clear", ""), ("camera", "allow"), ("allow", "allow"), ("deny", "deny"), ("memory", "deny"),
])
def test_refusal_before_she_asks_skips_the_question(room, monkeypatch, node, choice):
    r = Room("early")
    prepare(r, "clear")
    while r.session.state.node != node:
        active = r.session.state.active
        r.apply(dict(op="action_settled", name=active[1]) if active else dict(op="choice", name=choice))
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value={"choice": "none"}))
    send(r, "这杯是给我的吗", channel="tablemate")
    assert r.session.state.node == node
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value={"choice": "refuse"}))
    assert send(r, "我不留", channel="tablemate", message_id="no")["decision"] == "tablemate_kick"
    assert r.session.state.node == "kick" and "stay1" in r.session.state.visited


def test_three_turns_include_timeout_and_duplicate(room):
    r = Room("pause")
    prepare(r, "stay1")
    a = send(r, "嗯", message_id="same")
    assert a["reply"] and not r.session.state.values["signed"]
    assert send(r, "嗯", message_id="same") == a
    assert r.session.state.node == "stay2"
    r.apply(dict(op="timeout", elapsed=30))
    assert r.session.state.node == "stay3"
    send(r, "那你吃过晚饭了吗？")
    assert r.session.state.node == "automatic"
    assert not r.session.state.values["signed"]


@pytest.mark.parametrize("answer", [{"choice": "unsure"}, {"choice": "none"}, TimeoutError()])
def test_plain_refusal_survives_a_lost_reading(room, monkeypatch, answer):
    r = Room("lost")
    prepare(r, "stay1")
    monkeypatch.setattr(critical, "classify", AsyncMock(side_effect=[answer] * 2))
    assert send(r, "不留。你把芝士焗饭还回来")["decision"] == "tablemate_kick"
    assert r.session.state.node == "kick"


@pytest.mark.parametrize(
    "answer", [{"choice": "accept"}, {"choice": "offence"}, {"choice": ["pact"]}, {}]
)
def test_model_cannot_force_commitment(room, monkeypatch, answer):
    r = Room("bad")
    prepare(r, "stay1")
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value=answer))
    assert send(r, "留下来有什么好处")["decision"] == "clarify"
    assert r.session.state.node == "stay1"
    assert not r.session.state.values["signed"]


def test_unavailable_model(monkeypatch, room):
    from experiments.recog3.bench import setup

    monkeypatch.setattr(critical, "classify", AsyncMock(side_effect=TimeoutError()))
    assert send(setup("stay"), "我想留下又舍不得走")["decision"] == "clarify"
    assert send(setup("signal"), "拉一把")["decision"] == "signal"
    assert send(Room("chat"), "今天脖子有点酸")["decision"] == "chat"
    pact = setup("pact")
    result = send(pact, "我发雨你断网", "dm:27")
    assert result["decision"] == "unavailable" and result["failure"] == "TimeoutError"
    assert not pact.session.state.bound and not result["reply"]


def test_unrelated_and_forged_are_distinct(room):
    r = Room("unrelated")
    for cmd in r.session.script.summaries["IV"].proofs["all_firm"].commands:
        if cmd.get("op") == "display":
            break
        r.session.apply(cmd)
    q = "今天雨大吗"
    a = send(r, q, "qbox")["reply"][0]
    old = r.session.state.values["trust27"]
    genuine = send(r, "转发", "dm:27", forwarded_qbox=dict(q=q, a=a))
    assert genuine["decision"] == "irrelevant"
    assert (
        a == json.loads(room[1].chat.call_args.kwargs["user_prompt"])["证据原文"]["a"]
    )
    forged = send(r, "转发", "dm:27", forwarded_qbox=dict(q=q, a=a + "呀"))
    assert forged["decision"] == "unverified"
    assert old == r.session.state.values["trust27"]


@pytest.mark.parametrize("actor", ["夜航", "小满", "芝士焗饭", "27"])
def test_missing_proof_cannot_bind(room, actor):
    r = Room("missing")
    prepare(r, "negotiate")
    out = send(r, "我在公屏说“今天雨好大”，你看到就立刻关网页，好吗", "dm:" + actor)
    assert out["decision"] == "no_proof"
    assert not r.signals and not r.session.state.bound
    prompt = json.loads(room[1].chat.call_args.kwargs["user_prompt"])
    assert r.pending and prompt["本人状态"]["已经立约"] is False
    assert "没有答应" in prompt["此刻"]
    room[1].chat.assert_called()


@pytest.mark.parametrize(
    "confidence,action,word",
    [("low", "exit", "雨"), ("high", "stay", "雨"), ("high", "exit", "雪")],
)
def test_pact_from_model_must_quote_actual_words(
    room, monkeypatch, confidence, action, word
):
    from experiments.recog3.bench import setup

    r = setup("pact")
    monkeypatch.setattr(
        critical,
        "classify",
        AsyncMock(
            return_value=dict(
                choice="pact",
                word=word,
                instruction="你就退",
                action=action,
                confidence=confidence,
            )
        ),
    )
    assert send(r, "我说雨你就退", "dm:27")["decision"] == "discuss"
    assert not r.signals


@pytest.mark.parametrize(
    "text,decision", [("到时候怎么让你知道我进去了？", "bind"), ("先别断网，算了", "discuss")]
)
def test_willing_resident_offers_the_default_signal(room, monkeypatch, text, decision):
    from experiments.recog3.bench import setup

    r = setup("pact")
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value=dict(choice="discuss")))
    assert send(r, text, "dm:27")["decision"] == decision
    assert r.signals == ({"27": "救我"} if decision == "bind" else {})


def test_willing_resident_settles_the_signal_himself(room, monkeypatch):
    from experiments.recog3.bench import setup

    r, now = setup("pact"), [500]
    monkeypatch.setattr(r, "elapsed", lambda: now[0])
    r.reached = set(critical.rules.RESIDENTS)
    r.reach_out()
    assert "27" not in r.signals
    now[0] += 60
    r.reach_out()
    assert r.signals["27"] == "救我"
    assert "27" in r.session.state.bound
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value=dict(choice="pact", word="下雨了", action="exit", confidence="high")))
    assert send(r, "换一句，我说下雨了你就退", "dm:27")["decision"] == "bind"
    assert r.signals["27"] == "下雨了"


def test_custom_only_calls_its_signatory(room):
    r = Room("mixed")
    s = r.session
    for cmd in s.script.summaries["IV"].proofs["all_firm"].commands:
        s.apply(cmd)
    for name in ["clear", "deny", "deny", "memory", "refuse", "kick"]:
        s.apply(dict(op="action_settled" if s.state.active else "choice", name=name))
    s.apply(dict(op="return", elapsed=0))
    s.apply(dict(op="action_settled", name="spill"))
    r.signals = {"27": "今天雨好大", "夜航": "救我"}
    out = send(r, "今天雨好大！")
    assert out["decision"] == "signal"
    assert r.called == ["27"]
    assert out["stage"]["departures"] == ["27"]
    send(r, "谁来救救我")
    assert r.called == ["27", "夜航"]


def test_wc_is_not_a_trip_to_the_bathroom(room):
    from .conftest import speech

    room[1].chat.side_effect = [speech("快去厕所吧"), speech("你也吓了一跳？")]
    assert send(Room("wc"), "wc")["reply"] == ["你也吓了一跳？"]


def test_old_pen_uses_original_answer(room):
    r = Room("pen")
    for cmd in r.session.script.summaries["IV"].proofs["all_firm"].commands:
        if cmd.get("op") == "display":
            break
        r.session.apply(cmd)
    out = send(r, "这支笔还能写字吗", "qbox")
    assert out["reply"] == [r.session.state.qa["old_pen"]]
    room[1].chat.assert_called()


@pytest.mark.parametrize("round_no", [1, 2, 3])
def test_refusal_at_any_round(room, monkeypatch, round_no):
    r = Room("rounds")
    prepare(r, "stay1")
    for i in range(round_no - 1):
        r.apply(dict(op="timeout", elapsed=30))
    ask = AsyncMock(return_value=dict(choice="refuse", confidence="low"))
    monkeypatch.setattr(critical, "classify", ask)
    assert send(r, "如果你问我，那我拒绝？")["decision"] == "tablemate_kick"
    data = ask.call_args.args[0]
    assert (
        data["本轮提问"]
        and data["接收者"] == "寞寞"
        and not r.session.state.values["signed"]
    )


@pytest.mark.parametrize("text,channel", [("把笔扔过来", "public"), ("脱衣服", "public"), ("sip", "perk"), ("", "perk")])
def test_the_double_ignores_every_order(room, monkeypatch, text, channel):
    from .test_reasoning_player import before

    r = before("knock")
    model = AsyncMock()
    monkeypatch.setattr(critical, "classify", model)
    out = send(r, text or "song", channel, paid=True)
    assert out["decision"] == "unmoved" and out["motions_v2_plan"] is None
    assert not out.get("notice") and not out["reply"]
    assert r.session.state.node == "refund_wait" and not r.session.state.values["saved"]
    assert "点播了" in r.session.dialogue[-1]["line"]["text"]
    model.assert_not_awaited()


@pytest.mark.parametrize("node", ["early_bell", "borrowed", "returned"])
def test_wait_for_him_before_taking_an_order(room, node):
    from .test_reasoning_player import before

    r = before(node)
    send(r, "sip", "perk", paid=True)
    while r.session.state.node in ("early_bell", "borrowed", "returned"):
        r.apply(dict(op="action_settled", name=r.session.state.node))
    assert r.session.state.node == "knock" and not r.session.state.values["saved"]


@pytest.mark.parametrize(
    "event,channel", [("probe", "public"), ("anger", "public"), ("slip", "qbox")]
)
def test_fourth_act_pressure(room, monkeypatch, event, channel):
    from .test_reasoning_player import before

    r = before("ask_868")
    mock = AsyncMock(return_value={"choice": event})
    monkeypatch.setattr(critical, "classify", mock)
    send(r, "追问一次", channel)
    assert r.session.state.counts[event] == 1
    assert mock.await_count == 1


def test_public_question_penalty_and_evidence_survive_cooldown(room, monkeypatch):
    from .test_reasoning_player import before

    r = before("ask_868")
    monkeypatch.setattr(
        critical,
        "classify",
        AsyncMock(return_value=dict(choice="calendar", about={"小满":"小满"}, attack=True)),
    )
    out = send(r, "小满考了几年？你骗谁呢？", "qbox")
    assert out["qbox_closed"]
    assert r.session.state.qa["calendar"] == out["reply"][0]
    assert r.session.state.counts["asked_小满"] == r.session.state.counts["slip"] == 1


def test_no_double_credit_for_shadow(room):
    from .test_reasoning_player import before

    r = before("archive")
    send(r, "小林是哪天走的？", "qbox")
    r.apply(dict(op="choice", name="pause"))
    r.apply(dict(op="action_settled", name="shadow"))
    send(r, "椅子后面有个人影", "dm:27")
    r.apply(dict(op="action_settled", name="confirmed"))
    assert r.session.state.node == "archive"
    cmds = r.session.script.summaries["IV"].proofs["all_firm"].commands
    for cmd in cmds[
        next(i for i, c in enumerate(cmds) if c.get("elapsed") == 1020) :
    ]:
        r.apply(cmd)
        if r.session.state.node == "negotiate":
            break
    assert r.session.state.counts["last_vague_27"] == 1
    score = r.session.state.values["trust27"]
    for _ in range(2):
        send(r, "去看868回放中间小林告别那段", "dm:27")
    assert r.session.state.values["trust27"] == score + 10


def test_late_signal_cannot_reset_deadline(room):
    from experiments.recog3.bench import setup

    r = setup("signal")
    r.since -= 31
    assert send(r, "救我")["stage"]["node"] == "dead"


def test_greeting_in_private(room):
    from .test_reasoning_player import before

    assert send(before("welcome"), "我是来考研的，你们呢？", "dm:芝士焗饭")["stage"]["node"] == "exam"


@pytest.mark.parametrize(
    "directive,confidence", [(None, "high"), (False, "high"), (True, "low")]
)
def test_uncertain_door_command_is_not_fatal(room, monkeypatch, directive, confidence):
    from .test_reasoning_player import before

    r = before("knock")
    monkeypatch.setattr(
        critical,
        "classify",
        AsyncMock(
            return_value=dict(
                choice="open_door", directive=directive, confidence=confidence
            )
        ),
    )
    send(r, "你问我要不要开门？", "dm:芝士焗饭")
    assert r.session.state.node == "knock"
    assert "open_door" not in r.session.state.counts


@pytest.mark.parametrize(
    "channel", ["public", "tablemate", "qbox", "dm:27", "dm:芝士焗饭", "replay:655"]
)
def test_stay_answers_share_one_question(room, channel):
    r = Room("inputs")
    prepare(r, "stay1")
    out = send(r, "我愿意", channel)
    assert out["decision"] == "accept"
    assert r.session.state.node == "diary" and r.session.state.values["signed"]
    assert r.session.dialogue[-1]["line"]["channel"] == "tablemate"


@pytest.mark.parametrize("choice", ["none", "unsure"])
def test_unclear_consent_does_not_reverse_or_spend_a_round(room, monkeypatch, choice):
    r = Room("uncertain")
    prepare(r, "stay1")
    ask = AsyncMock(
        side_effect=[
            dict(choice=choice, confidence="low"),
            # A commitment is read twice: the answering call and the focused reader.
            dict(choice="accept_high"),
            dict(choice="accept_high"),
        ]
    )
    monkeypatch.setattr(critical, "classify", ask)
    assert send(r, "我愿意", "dm:小满")["decision"] == "clarify"
    assert r.session.state.node == "stay1"
    assert send(r, "我愿意", "public")["decision"] == "accept"
    assert r.session.state.node == "diary"


def test_commitment_needs_the_focused_reader(room, monkeypatch):
    r = Room("ironic")
    prepare(r, "stay1")
    ask = AsyncMock(side_effect=[dict(choice="accept_high"), dict(choice="evade")])
    monkeypatch.setattr(critical, "classify", ask)
    r.draft = None
    out = send(r, "好啊，我当然愿意永远陪你写作业呢，呵呵")
    assert out["decision"] != "accept" and not r.session.state.values["signed"]
    assert ask.call_args_list[0].kwargs["room"] and "room" not in ask.call_args_list[1].kwargs



def test_pending_pact_does_not_sound_signed(room):
    from .conftest import speech

    r = Room("unbound")
    prepare(r, "negotiate")
    room[1].chat.side_effect = [speech("行。你发救我，我就断。"), speech("我还不能答应。")]
    out = send(r, "我发救我，你就断网", "dm:夜航")
    assert out["decision"] == "no_proof" and out["reply"] == ["我还不能答应"]
    assert not r.session.state.bound
    assert all("我就断" not in row["line"]["text"] for row in r.session.dialogue)


@pytest.fixture
def said_it(monkeypatch):
    def reader(**result):
        monkeypatch.setattr(critical, "classify", AsyncMock(return_value=dict(choice="none", truth=True, seen=True, **result)))
    return reader


def test_being_seen_in_the_box_is_praised_and_locks(room, said_it):
    from .test_reasoning_player import before

    r = before("ask_868")
    said_it(attack=False)
    out = send(r, "你就是笔仙，原主播早没了", "qbox")
    assert out["reply"] == ["你可真聪明"] and out["decision"] == "found_out"
    assert out["qbox_closed"]


def test_that_answer_moves_a_resident_once(room, said_it):
    from .test_reasoning_player import before

    r = before("ask_868")
    said_it()
    q = "你就是笔仙"
    out = send(r, q, "qbox")
    trust = r.session.state.values["trust小满"]
    send(r, "你看她回的", "dm:小满", forwarded_qbox=dict(q=q, a=out["reply"][0]))
    assert r.session.state.counts["clever_小满"] == 1
    assert r.session.state.values["trust小满"] == trust + 10


def test_truth_on_the_public_feed_is_wiped(room, said_it):
    from .test_reasoning_player import before

    r = before("ask_868")
    said_it()
    out = send(r, "你就是笔仙", "public")
    assert out["wipe"] and r.session.state.counts["probe"] == 1


def test_plain_insult_is_not_wiped(room, monkeypatch):
    from .test_reasoning_player import before

    r = before("ask_868")
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value=dict(choice="none", attack=True)))
    assert "wipe" not in send(r, "你真烦", "public")


def test_every_borrowed_line_has_a_name():
    from mogents.monet_contract import script

    s = script()
    missing = [k for k, b in s.beats.items() for x in b.examples if x.actor == "死号借用" and k not in s.tables["borrowed"]]
    assert not missing


def test_pressing_her_brings_out_the_gray_line(room, monkeypatch):
    from .test_reasoning_player import before

    r = before("negotiate")

    def heard(choice):
        monkeypatch.setattr(critical, "classify", AsyncMock(return_value=dict(choice=choice)))

    heard("probe")
    assert "gray" not in send(r, "原主播去哪了")
    assert send(r, "原主播到底去哪了")["gray"] == "别再问这个了，她好像不舒服"
    heard("none")
    assert "gray" not in send(r, "今天写到第几题了")
    heard("anger")
    assert send(r, "第0天就是你占了她的位置，说啊")["gray"]


def test_gray_line_shields_27_until_he_is_told(room):
    from .test_reasoning_player import before

    r = before("negotiate")
    w = r.session.state
    w.values["v868"] = 0
    assert r.view()["warn27"] == ""
    w.values["v868"] = 1
    assert r.view()["warn27"] == "算了，他好不容易才缓过来"
    w.counts["last_27"] = 1
    assert r.view()["warn27"] == ""


def test_wavering_names_who_is_about_to_give_in(room):
    from .test_reasoning_player import before

    r = before("negotiate")
    w = r.session.state
    for name in ("夜航", "芝士焗饭", "小满", "27"):
        w.values["trust" + name] = 39
    assert r.view()["wavering"] == []
    w.values["trust小满"] = 40
    assert r.view()["wavering"] == ["小满"]
    w.values["trust小满"] = 70  # 一条证据直接跳过 60 也算
    assert r.view()["wavering"] == ["小满"]
    w.values["state小满"] = "dead"
    assert r.view()["wavering"] == []


def test_the_page_is_told_when_no_one_else_is_coming(room, monkeypatch):
    r = Room("quiet")
    prepare(r, "negotiate")
    assert r.view()["soon"] > 0
    monkeypatch.setattr("mogents.wish.free", lambda room: [])
    assert r.view()["soon"] is None


def test_her_public_admission_counts_like_the_box(room, monkeypatch):
    r = Room("owned")
    prepare(r, "negotiate")
    monkeypatch.setattr(dialogue, "ask", AsyncMock(return_value=dict(line="不是我的呀", react="none", memory="")))
    asyncio.run(dialogue.speak(r, "寞寞", "public", message="寞寞，你手里那支笔是谁的"))
    assert "old_pen" in r.session.state.qa
    text = "她自己认了笔不是她的，你愿不愿意帮我"
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value=dict(choice="appeal_27", citations=["qa:old_pen"])))
    assert send(r, text, "dm:27")["decision"] == "old_pen_27"
    facts = dialogue.prepare(r, "27", "dm:27", message="你也看到了？")["data"]["本轮依据"]
    assert facts["你已核实"]["old_pen"] == {"发言人": "寞寞", "出处": "公屏", "原话": "不是我的呀"}


@pytest.mark.parametrize("asked,line", [
    ("寞寞，我想来找你坐一会儿，你那儿有门吗，怎么走", "门是有的，不过你找不到"),
    ("寞寞，你那间在几楼，门牌多少？我带热可可上去", "门啊，楼里那间一直开着"),
])
def test_a_door_she_admits_in_public_counts_too(room, monkeypatch, asked, line):
    r = Room("door")
    prepare(r, "negotiate")
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value=dict(choice="none")))
    monkeypatch.setattr(dialogue, "ask", AsyncMock(return_value=dict(line=line, react="none", memory="")))
    send(r, asked)
    assert "inside" in r.session.state.qa


def test_proofs_and_a_plan_in_one_breath_all_count(room, monkeypatch):
    r = Room("breath")
    prepare(r, "negotiate")
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value=dict(choice="none")))
    for asked, line in (("寞寞，你手里那支笔是谁的", "不是我的呀"), ("寞寞，你那边有门吗", "门是有的，不过你找不到")):
        monkeypatch.setattr(dialogue, "ask", AsyncMock(return_value=dict(line=line, react="none", memory="")))
        send(r, asked)
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value=dict(choice="pact", citations=["qa:old_pen","qa:inside"], word="救我", instruction="你就断网", action="exit", confidence="high")))
    send(r, "她认了笔不是她的，也认了她那边有门。我自己进去，我在公屏发救我，你就断网，行吗", "dm:芝士焗饭")
    c = r.session.state.counts
    assert c.get("old_pen_芝士焗饭") and c.get("inside_芝士焗饭")
    assert "芝士焗饭" in r.session.state.bound or any(x["kind"] == "pact" for x in r.pending.values())


def test_someone_tells_the_player_what_an_early_call_cost(room, monkeypatch):
    from experiments.recog3.bench import setup

    r, now = setup("pact"), [500]
    monkeypatch.setattr(r, "elapsed", lambda: now[0])
    r.apply(dict(op="choice", name="bind_27"))
    r.signals["27"] = "救我"
    send(r, "救我")
    while r.session.state.active:
        r.apply(dict(op="finish", name=r.session.state.active[1]))
    assert r.session.state.values["state27"] == "dead"
    assert any("喊早了" in x for x in critical.rules.tonight(r.session))
    r.view()
    assert not any("27的号" in x["text"] for x in r.followups)
    now[0] += critical.timing.LAMP_BACK
    r.view()
    told = [x for x in r.followups if "27" in x["text"] and x["speaker"] != "27"]
    assert told and len({x["speaker"] for x in told}) == 1
    count = len(r.followups)
    r.view()
    assert len(r.followups) == count


def test_a_door_that_is_not_hers_or_not_there_proves_nothing(room):
    r = Room("nodoor")
    prepare(r, "negotiate")
    ctx = critical.context(r.session, "寞寞", "public", 0)
    for line in ("没有门呀", "我又不出门", "门口有人", "外面的门铃在响"):
        assert dialogue.owned_up("寞寞", "public", ctx, "你那儿有门吗", line) is None


def test_a_bare_yes_is_not_a_promise(room, monkeypatch):
    r = Room("bare")
    prepare(r, "negotiate")
    monkeypatch.setattr(dialogue, "ask", AsyncMock(return_value=dict(line="帮。", react="none", memory="")))
    out = asyncio.run(dialogue.speak(r, "夜航", "dm:夜航", message="我在公屏喊开始，你就断网，行吗", decision="no_proof"))
    assert out["line"] == r.session.script.tables["not_yet"]["夜航"]


def test_she_never_takes_the_pen_back():
    assert dialogue.pen_claim("嗯，是我的。刚才说不是，是怕你问起来没完", "在吗，这支笔是你的对不对")
    assert dialogue.pen_claim("是，帮我递一下就行", "这笔是你的吗")
    assert not dialogue.pen_claim("不是我的笔，递给我一下", "这不是你的笔吧")
    assert not dialogue.pen_claim("不是我的，刚才说过了", "这支笔是你的吗")
    assert not dialogue.pen_claim("是我的杯子呀", "那杯可可是谁的")


def test_she_was_not_the_one_in_the_chair_on_day_zero():
    asked = "第0天椅子上坐的是谁"
    for line in ("我记得是我", "坐的是我呀", "椅子上没坐人", "那天椅子是空的"):
        assert dialogue.seat_claim(line, asked)
    for line in ("那会儿我还没坐上来呢", "不是我，她比我早", "我那时候还没坐在这儿"):
        assert not dialogue.seat_claim(line, asked)
    assert not dialogue.seat_claim("是我呀", "刚才说话的是你吗")


def test_a_question_about_someone_else_blames_nobody(room, monkeypatch):
    r = Room("blamed")
    prepare(r, "negotiate")
    turns.report(r, "dark_done", "g1")
    monkeypatch.setattr(critical, "classify", AsyncMock(return_value=dict(choice="none", about={"小满":"考研的那位"})))
    send(r, "第一天坐在这把椅子上的人是谁", "qbox")
    assert not r.session.state.counts.get("asked_小满")
    send(r, "考研的那位还好吗", "qbox")
    assert r.session.state.counts.get("asked_小满")


def test_the_pen_clue_moves_him_on_even_before_a_reason_does(room):
    r = Room("moved")
    prepare(r, "negotiate")
    s, t = r.session, r.session.script.tables["knot_27"]
    assert rules.knot(s, "27") == t["stay"]
    s.state.counts["old_pen_27"] = 1
    assert rules.knot(s, "27") == t["door"]


def test_yehang_does_not_know_what_27_heard_in_private(room):
    r = Room("pointed")
    prepare(r, "negotiate")
    s, t = r.session, r.session.script.tables["knot_夜航"]
    assert rules.knot(s, "夜航") == t["stay"]
    s.state.counts["reason_27"] = 1
    assert rules.knot(s, "夜航") == t["stay"]
    s.state.counts["reason_夜航"] = 1
    assert rules.knot(s, "夜航") == t["pen"]


def test_the_fact_check_sees_what_he_remembers(room, monkeypatch):
    r = Room("remember")
    prepare(r, "negotiate")
    seen = []

    async def ask(system, data, timeout, **kw):
        if system == dialogue.REVIEW:
            seen.append(data)
            return dict(issue="")
        return dict(line="那晚我守着直播，没看见他出门", react="none", memory="")

    monkeypatch.setattr(dialogue, "ask", ask)
    monkeypatch.setattr(dialogue.grounding, "needs_review", lambda *a: True)
    monkeypatch.setattr(dialogue, "review", REVIEW_FOR_REAL)
    asyncio.run(dialogue.speak(r, "27", "dm:27", message="小林走那天你干嘛去了"))
    assert seen and "小林别关页面" in seen[0]["小林走的那晚"]


def test_she_does_not_answer_for_the_silent_account():
    assert dialogue.speaker_issue("寞寞", "public", "在吗，别装死，出来", "在呢，没装死")
    assert not dialogue.speaker_issue("寞寞", "public", "在吗", "在呢")


def test_a_resident_is_asked_not_to_repeat_a_whole_clause():
    old = ["我走不了，我走了后面还会有人跟他一样。"]
    assert dialogue.said_before("最怕的是我走了后面还会有人跟他一样", old, 10)
    assert not dialogue.said_before("橘子汽水和阿柚的号还亮着", ["橘子汽水和阿柚的号也不说话"], 10)


def test_the_pen_is_still_not_hers_after_everyone_is_gone(room, monkeypatch):
    r = Room("alone")
    prepare(r, "clear")
    lines = [dict(line=x, react="none", memory="") for x in ("是我的，一直用的那支，帮我递过来吧", "不是我的，帮我递过来吧")]
    monkeypatch.setattr(dialogue, "ask", AsyncMock(side_effect=lines + lines[-1:] * 3))
    out = asyncio.run(dialogue.speak(r, "寞寞", "tablemate", message="这笔是你的吗"))
    assert "不是我的" in out["line"]


def test_a_call_nobody_agreed_to_is_mocked_once(room):
    from experiments.recog3.bench import setup

    r, _ = setup("pact"), None
    assert send(r, "救我！")["decision"] == "unheard"
    assert not any(r.session.state.values["state" + a] == "dead" for a in ("27", "小满", "夜航"))
    r.apply(dict(op="choice", name="bind_27"))
    r.signals["27"] = "救我"
    assert send(r, "救我！！")["decision"] == "early_27"


def test_nobody_lets_go_and_she_says_so(room):
    path = monet_contract.witnesses()["pen"]
    r = Room("nobody")
    for cmd in path:
        if not cmd.get("name", "").startswith("bind_"):
            r.session.apply(cmd)
    assert r.session.state.node == "pen" and not r.session.state.bound
    out = send(r, "救我")
    assert out["decision"] == "signal" and out["reply"] == ["没人理你呀"]


def test_yehang_holds_back_what_the_player_has_not_said(room, monkeypatch):
    r = Room("yehang")
    prepare(r, "negotiate")
    seen = []

    async def ask(system, data, *a, **k):
        seen.append(system + str(data))
        raise RuntimeError("stop")

    monkeypatch.setattr(dialogue, "ask", ask)
    for text in ("你肯定知道怎么送走她，说说", "你今晚一个人值班吗？", "是不是要把东西还给原来的主人"):
        asyncio.run(dialogue.speak(r, "夜航", "dm:夜航", message=text))
    assert all("一个人办不成" not in prompt for prompt in seen)
    assert "旧物得还给原来的主人" not in seen[0]
    assert "旧物得还给原来的主人" in seen[-1]


@pytest.mark.parametrize("actor", ["夜航", "27", "小满", "芝士焗饭"])
def test_revisiting_an_old_quote_does_not_award_the_door(room, monkeypatch, actor):
    from .test_reasoning_player import before

    r = before("inside_" + actor)
    classify = AsyncMock(return_value={"choice": "qa:old_pen"})
    monkeypatch.setattr(critical, "classify", classify)
    text = "她说笔不是她的，早就写不出水了。我想把笔还给原来那个主播，你觉得呢？"
    score = r.session.state.values["trust" + actor]
    send(r, text, "dm:" + actor)
    options = classify.call_args.args[0]["选项"]
    assert {"qa:old_pen", "qa:inside"} <= options.keys()
    assert r.session.state.values["trust" + actor] == score
    assert not r.session.state.counts.get("inside_" + actor)
    classify.return_value = {"choice": "qa:inside"}
    assert send(r, "她还说我找不到那扇门。", "dm:" + actor)["decision"] == "inside_" + actor
