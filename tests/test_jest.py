"""公屏上拿这里开玩笑的话：她一级一级拆回去，第四级踢人。"""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from mogents import dialogue, jest, router, turns
from mogents.llm_client import CallMetrics, LLMResponse
from mogents.monet_contract import Room, rules, timing

from .conftest import speech
from .test_language_audit import prepare
from .test_speech_pipeline import send


def finish(r):
    while (now := r.session.state.active) and now[0] == "insert" and now[1] != "kick":
        r.apply(dict(op="finish", name=now[1]))


def asked(model):
    kw = next(c.kwargs for c in reversed(model.chat.call_args_list) if "观众的话" in c.kwargs["user_prompt"])
    return kw["system_prompt"], json.loads(kw["user_prompt"])


def test_she_only_sees_the_rung_she_is_on(room):
    r, model = Room("ladder"), room[1]
    style = r.session.script.tables["jest"]
    lines = ["今天也想吃啊", "那谁给你写的呢", "你刚才停了好久", "剧本说了三遍 你还坐着"]
    seen = jest.Seen(took=9, cuts=3, dropped="我不敢说了", away=20)
    for n, line in enumerate(lines):
        model_says(model, line)
        out = send(r, "疯狂星期四，V我50" if n < 1 else "这都是剧本吧", seen=seen, message_id=str(n))
        assert out["reply"] == [line] and r.session.state.counts.get("offence", 0) == n
        system, data = asked(model)
        assert [k for k in "0123" if style[k] in system] == [str(n)]
        assert data["你今晚对他说过的"] == lines[:n]
        facts = json.dumps(data, ensure_ascii=False)
        assert ("我不敢说了" in facts) == (n == 2) and "3遍" not in facts
        assert n == 3 or "20秒" not in facts
        finish(r)
    model.chat.reset_mock()
    out = send(r, "这都是剧本吧", message_id="last")
    assert out["silent"] and r.session.state.active == ("insert", "kick") and not model.chat.called
    # 删掉的那句只供她说破一次，不留在任何记录里
    assert "我不敢说了" not in json.dumps([r.session.dialogue, r.feed, r.jests], ensure_ascii=False)


@pytest.mark.parametrize(
    "seen, fact",
    [
        (dict(cuts=2, took=12), "这句他打了12秒，中途删过2遍"),
        (dict(cuts=1), "这句他中途删过1遍"),
        (dict(away=8, took=30), "他刚才把页面切走了8秒，又切回来"),
        (dict(lull=40, took=2), "公屏安静了40秒，他才打出这句"),
        (dict(alone=True, took=2), "他刚打完这句，公屏上没有一个人接"),
        (dict(took=2), "这句他只打了2秒就发出来了"),
        (dict(), ""),
    ],
)
def test_only_things_that_happened(seen, fact):
    assert next(iter(jest.witnessed(jest.Seen(**seen)).values()), "") == fact


def model_says(model, *lines, pick=0):
    """第三级先出几句备选，再挑一句。"""
    def chat(**kw):
        picking = "备选" in json.loads(kw["user_prompt"])
        out = dict(why="", pick=pick) if picking else dict(under="", line=lines[0], drafts=list(lines))
        return LLMResponse(json.dumps(out, ensure_ascii=False), CallMetrics(1))

    model.chat.side_effect = chat


def test_the_third_rung_starts_from_what_he_did(room):
    r, model = Room("third"), room[1]
    chatter = [dict(发言人="玩家", 内容="建模不错"), dict(发言人="寞寞", 内容="你捏过几个")]
    now = dict(发言人="玩家", 内容="这都是剧本吧")
    r.jests = [dict(at=0, t=r.elapsed() - 5, he="建模不错", you="你捏过几个", fact="away", out=0)]
    r.feed = [*chatter, now]
    seen = jest.Seen(cuts=1, dropped="我不敢说了", away=20)
    facts = jest.so_far(r, "这都是剧本吧", seen)
    assert set(facts) == {"alone", "dropped", "away"} and "没有一个人接" in facts["alone"]
    assert facts["dropped"].index("我不敢说了") < facts["dropped"].index("这都是剧本吧")
    # 常驻说着话：不替他们断言没人接，也不把他们的话拼进来
    r.feed = [*chatter, dict(发言人="芝士焗饭", 内容="谁看见我充电器了"), now]
    r.jests[0]["t"] -= 40
    facts = jest.so_far(r, "这都是剧本吧", seen)
    assert set(facts) == {"gap", "dropped", "away"} and "隔了45秒" in facts["gap"]
    assert "没有一个人接" not in facts["gap"] and "充电器" not in json.dumps(facts, ensure_ascii=False)

    # 说破过的那种事不再用；认不出说的是哪件事的备选先筛掉
    model_says(model, "你可真有意思", "剧本是你说的 建模也是你说的", "建模夸完还夸剧本 怎么还不走", pick=1)
    line, fact, _ = asyncio.run(jest.answer(r, 3, "这都是剧本吧", jest.Seen()))
    assert (line, fact) == ("建模夸完还夸剧本 怎么还不走", "gap")
    r.jests.append(dict(at=1, t=r.elapsed(), he="特效五毛", you=line, fact="gap", out=0))
    assert asyncio.run(jest.answer(r, 3, "这都是剧本吧", jest.Seen()))[1] == "before"


def test_coming_back_after_being_thrown_out(room):
    """回来头一句拆的是他自己又跑回来；她和他说话时也认得是他。"""
    r, model = Room("back"), room[1]
    prepare(r, "delivery")
    r.jests = [dict(at=0, t=r.elapsed() - 50, he="建模不错", you="你捏过几个", fact="away", out=0)]
    r.feed = [dict(发言人="玩家", 内容="建模不错"), dict(发言人="玩家", 内容="就是剧本")]
    r.session.state.kicks["offence"] = 1
    facts = jest.so_far(r, "就是剧本", jest.Seen())
    assert set(facts) == {"back"} and "重新进入" in facts["back"]
    assert "这个新人" in rules.speech_context(r.session, "寞寞", "public")
    r.jests.append(dict(at=1, t=r.elapsed(), he="就是剧本", you="又来了", fact="back", out=1))
    assert "back" not in jest.so_far(r, "又是剧本", jest.Seen())


def test_the_fourth_rung_does_not_wait_for_the_bell(room):
    """她在写题、等铃、听人闲聊：当场踢。鸡叫、掉笔已经演起来的：演完再踢。"""
    room[1].chat.return_value = speech("那谁给你写的呢")
    for node, at_once in (("delivery", True), ("rooster", True), ("drop_pen", False)):
        r = Room(node)
        prepare(r, node)
        for n in range(4):
            send(r, "这都是剧本吧", message_id=str(n))
            if at_once:
                finish(r)
        assert (r.session.state.active == ("insert", "kick")) == at_once
        if at_once:
            r.apply(dict(op="finish", name="kick"))
            assert r.session.state.away and r.session.state.node == node
            r.apply(dict(op="return", elapsed=5))
            assert r.session.state.active == ("action", node)
    r = Room("crowing")
    prepare(r, "rooster")
    r.elapsed = lambda: timing.FIRST_FOCUS + 1
    send(r, "这都是剧本吧")
    assert r.session.state.active == ("action", "rooster")


def test_style_costs_one_rewrite_then_she_says_it(room):
    r, model = Room("clumsy"), room[1]
    model.chat.reset_mock()
    model.chat.return_value = speech("你说这是剧本，那你又演的是谁呢，说说看吧")
    out = send(r, "这都是剧本吧")
    assert out["reply"] and model.chat.call_count == 2


def test_no_line_is_reported_as_a_failure(room):
    r, model = Room("down"), room[1]
    model.chat.side_effect = TimeoutError
    out = send(r, "这都是剧本吧")
    assert out["silent"] and out["failure"] == "TimeoutError" and r.session.state.counts["offence"] == 1


def test_truth_and_the_story_go_first(room, monkeypatch):
    from mogents import critical

    async def pick(answer, node="welcome"):
        r = Room(node)
        if node != "arrival":
            prepare(r, node)
        monkeypatch.setattr(critical, "decide", AsyncMock(return_value=answer))
        await turns.play(r, turns.Step(sid=r.sid, text="这都是剧本吧", channel="public"))
        return r.session.state.counts

    assert "debunk" not in asyncio.run(pick(dict(choice="", truth=True)))
    assert "debunk" not in asyncio.run(pick(dict(choice="urge_leave"), "visitor"))
    assert asyncio.run(pick(dict(choice="scared")))["offence"] == 1


def test_laughing_at_the_dead_and_at_a_regular(room):
    r, model = Room("mock"), room[1]
    model.chat.return_value = speech("你见过他吗")
    out = send(r, "小林死得真好笑")
    assert out["reply"] == ["你见过他吗"] and r.session.script.tables["jest"]["1"] in asked(model)[0]
    assert r.session.state.values["trust27"] == -15 and "offence" not in r.session.state.counts
    send(r, "小满你可真能装", message_id="b")
    assert r.session.state.values["trust小满"] == -15 and "offence" not in r.session.state.counts


def test_jokes_survive_a_save(room):
    r = Room("kept")
    room[1].chat.return_value = speech("那谁给你写的呢")
    send(r, "这都是剧本吧")
    finish(r)
    r.save(1)
    again = Room("kept")
    again.restore(1)
    assert again.jests == r.jests and again.jests[0]["you"] == "那谁给你写的呢"


def test_her_answer_is_hers_even_when_he_names_a_regular(room):
    client, model = room
    from .test_scene_dialogue import SID

    model.chat.return_value = speech("那谁给你写的呢")
    out = client.post(
        "/api/mogents/turn",
        json=dict(sid=SID, kind="chat", to="小满", msgs=[dict(text="这都是剧本吧")], seen=dict(took=4)),
    ).json()
    assert out["at"] is None and out["beat"]["reply"] == ["那谁给你写的呢"]
