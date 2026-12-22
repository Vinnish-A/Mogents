"""Public speech: the page's feed and clock, private material kept apart, residents
volunteering between turns."""

import asyncio
import json

from mogents import dialogue
from mogents.llm_client import CallMetrics, LLMResponse
from mogents.monet_contract import Room

from .conftest import speech
from .test_language_audit import prepare


def test_feed_and_clock_reach_the_speaker(room):
    game = Room("feed")
    prepare(game, "delivery")
    game.feed = dialogue.heard(
        [
            dict(user="芝士焗饭", text="还真到了，手机静音了...两个未接来电"),
            dict(user="青枣", text="芝士外卖别退啊", self=True),
            dict(user="寞寞", text="可可凉了", her=True),
        ]
    )
    game.hour, game.dark = 17, True
    data = dialogue.prepare(game, "寞寞", "public", message="芝士外卖别退啊")["data"]
    assert data["公屏最近"][0] == dict(发言人="芝士焗饭", 内容="还真到了，手机静音了...两个未接来电")
    assert data["公屏最近"][1]["发言人"] == "玩家"
    assert data["现在"] == "傍晚5点多，天已经黑了"


def test_dms_stay_apart_on_the_public_feed(room):
    game = Room("apart")
    prepare(game, "archive")
    s = game.session
    s.dialogue.append(dict(at=0, line=dict(channel="dm:27", actor="27", text="我这边她没喝水，坐着没动")))
    data = dialogue.prepare(game, "27", "public", message="27在吗")["data"]
    assert "没喝水" not in json.dumps(data, ensure_ascii=False)
    assert "私下" in data
    private = dialogue.prepare(game, "27", "dm:27", message="在吗")["data"]
    assert "私下" not in private and "没喝水" in json.dumps(private, ensure_ascii=False)


def test_copies_and_private_lines_are_rejected_on_public(room):
    game = Room("copy")
    prepare(game, "archive")
    game.feed = [dict(发言人="芝士焗饭", 内容="看见了看见了，挥得挺标准w")]
    assert dialogue.public_issue(game, "小满", "挥得挺标准，比我自己试的时候自然多了")
    assert not dialogue.public_issue(game, "小满", "我这页还没写完")
    game.session.dialogue.append(dict(at=0, line=dict(channel="dm:27", actor="27", text="有脸的白影往镜头挪")))
    assert dialogue.public_issue(game, "27", "那个有脸的白影往镜头挪了")
    assert dialogue.invalid_line(
        dict(line="我不下播的，你要是困了就先睡", react="none", memory="", action=""),
        game.session, "", "你几点下播", "",
    )


def test_residents_stay_quiet_unless_someone_picks_up(room):
    model = room[1]
    game = Room("tick")
    prepare(game, "rooster")
    model.chat.reset_mock()
    old = [dict(user="寞寞", text="雨好大", her=True)]
    assert asyncio.run(dialogue.volunteer(game, ["小满", "27"], old)) is None
    mine = [dict(user="青枣", text="大家好", self=True, new=True)]
    assert asyncio.run(dialogue.volunteer(game, ["小满"], mine)) is None
    assert not model.chat.called
    asked = [dict(user="寞寞", text="小满你写到第几题了", her=True, new=True)]
    calls = []

    def reply(**kwargs):
        calls.append(kwargs["system_prompt"])
        if kwargs["system_prompt"] is dialogue.TICK:
            return LLMResponse(json.dumps(dict(who="小满", reply_to="小满你写到第几题了")), CallMetrics(1))
        return speech("第二十题了")

    model.chat.side_effect = reply
    assert asyncio.run(dialogue.volunteer(game, ["夜航", "27", "小满"], asked)) == dict(name="小满", text="第二十题了")
    assert "你是小满" in calls[1]


def test_a_named_resident_answers_under_his_own_name(room, monkeypatch):
    from mogents import router

    client, _ = room

    async def play(current, step, **kw):
        return dict(reply=["到了到了，刚拿上来"], decision="chat", speaker="芝士焗饭", viewers=[])

    monkeypatch.setattr(router, "play", play)
    out = client.post("/api/mogents/turn", json=dict(sid="named", msgs=[dict(text="芝士，你外卖还没到吗")])).json()
    assert out["beat"]["reply"] == []
    assert out["beat"]["viewers"] == [dict(name="芝士焗饭", text="到了到了，刚拿上来")]


def test_the_page_calendar_reaches_the_host_and_the_box(room):
    game = Room("dates")
    prepare(game, "archive")
    game.dates = {"1000": "11月16日", "1030": "12月16日"}
    assert dialogue.prepare(game, "提问箱", "qbox", message="第1000天是几号")["data"]["哪天是几号"]["第1000天"] == "11月16日"
    assert "哪天是几号" not in dialogue.prepare(game, "27", "dm:27", message="几号")["data"]
