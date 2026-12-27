"""Public speech: the page's feed and sky, private material kept apart, residents
volunteering between turns."""

import asyncio
import json

from mogents import dialogue
from mogents.llm_client import CallMetrics, LLMResponse
from mogents.monet_contract import Room

from .conftest import speech
from .test_language_audit import prepare


def test_feed_and_sky_reach_the_speaker(room):
    game = Room("feed")
    prepare(game, "delivery")
    game.feed = dialogue.heard(
        [
            dict(user="芝士焗饭", text="已经到了，手机静音了...两个未接来电"),
            dict(user="青枣", text="芝士外卖别退啊", self=True),
            dict(user="寞寞", text="可可凉了", her=True),
        ]
    )
    game.dark = 0.0
    data = dialogue.prepare(game, "寞寞", "public", message="芝士外卖别退啊")["data"]
    assert data["公屏最近"][0] == dict(发言人="芝士焗饭", 内容="已经到了，手机静音了...两个未接来电")
    assert data["公屏最近"][1]["发言人"] == "玩家"
    assert data["现在"].startswith("傍晚，外面下着雨，雨里还有夕阳")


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
    assert dialogue.private_issue(game, "27", "那个有脸的白影往镜头挪了")
    assert dialogue.invalid_line("寞寞", "我不下播的，你要是困了就先睡", "你几点下播", "")


def test_residents_stay_quiet_unless_someone_picks_up(room):
    model = room[1]
    game = Room("tick")
    prepare(game, "archive")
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
    assert asyncio.run(dialogue.volunteer(game, ["夜航", "27", "小满", "寞寞"], asked)) == dict(name="小满", text="第二十题了")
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


def test_party_sees_only_what_has_happened_so_far():
    game = Room("order")
    prepare(game, "delivery")
    p = dialogue.prepare(game, "芝士焗饭", "public", message="你等多久了")
    assert "防盗门" not in p["system"] and "防盗门" not in str(p["data"])
    assert "漏接" not in p["system"]
    game = Room("before-return")
    prepare(game, "visitor_return")
    early = dialogue.prepare(game, "27", "dm:27", message="他怎么了")["data"]
    assert "那个游客" not in early
    game = Room("before-pardon")
    prepare(game, "pardon")
    p = dialogue.prepare(game, "27", "dm:27", message="你还在等他吗")
    assert "叫你别惦记" not in p["system"] and "早没事了" not in str(p["data"])


def test_peer_reply_uses_the_public_speaker_and_only_visible_moves(room):
    game = Room("peer")
    prepare(game, "archive")
    game.memory["寞寞"] = ["玩家说他叫青枣"]
    game.signals["寞寞"] = "合上书"
    game.draft = {"text": "给玩家的草稿"}
    before = len(game.session.dialogue)
    calls = []

    def reply(**kw):
        data = json.loads(kw["user_prompt"])
        calls.append(data)
        if kw["system_prompt"] is dialogue.TICK:
            assert "寞寞" in data["可以接话的人"] and "芝士焗饭" not in data["可以接话的人"]
            return LLMResponse(json.dumps(dict(who="寞寞", reply_to="主播，可可凉了没")), CallMetrics(1))
        assert data["收信人"] == "芝士焗饭" and data["角色"] == "寞寞"
        assert "玩家这句是什么" not in data and "本局行为" not in data
        assert "合上书" not in str(data) and "青枣" not in str(data)
        return speech("还热着，刚喝了一口" if "重写" not in data else "还热乎着呢")

    room[1].chat.side_effect = reply
    feed = [dict(user="芝士焗饭", text="主播，可可凉了没", new=True)]
    result = asyncio.run(dialogue.volunteer(game, ["寞寞", "芝士焗饭"], feed))
    assert result == dict(name="寞寞", text="还热乎着呢", react="nod")
    assert len(calls) == 3 and "喝可可" in calls[-1]["重写"]["原因"]
    game.public_moves = ["sip"]
    assert asyncio.run(dialogue.volunteer(game, ["寞寞", "芝士焗饭"], feed))["text"] == "还热着，刚喝了一口"
    assert len(game.session.dialogue) == before
    assert game.memory["寞寞"] == ["玩家说他叫青枣"] and game.draft["text"] == "给玩家的草稿"


def test_public_pat_and_silence(room):
    game = Room("pat")
    prepare(game, "archive")
    model = room[1]
    line = dict(user="芝士焗饭", text="困死了", new=True)
    alive = ["芝士焗饭", "小满", "寞寞"]
    model.chat.return_value = LLMResponse(json.dumps(dict(who="小满", reply_to="困死了", how="拍一拍")), CallMetrics(1))
    assert asyncio.run(dialogue.volunteer(game, alive, [line])) == dict(name="小满", pat="芝士焗饭")
    assert model.chat.call_count == 1
    for rows in ([dict(line, ago=15)], [line, dict(line, self=True)], [dict(line, user="小林")]):
        assert asyncio.run(dialogue.volunteer(game, alive, rows)) is None
    assert model.chat.call_count == 1
    game = Room("quiet-pardon")
    prepare(game, "pardon")
    assert asyncio.run(dialogue.volunteer(game, alive, [line])) is None
    assert model.chat.call_count == 1


def test_tick_does_not_hold_the_room_or_record_an_unsent_line(room, monkeypatch):
    from mogents.monet_contract import room as get_room

    client, _ = room
    sid = client.post("/api/session").json()["sid"]
    game = get_room(sid)
    prepare(game, "archive")
    before = len(game.session.dialogue)

    async def slow(snapshot, alive, rows):
        assert snapshot.session is not game.session
        assert not game.lock.locked()
        assert "寞寞" in alive
        snapshot.session.dialogue.clear()
        game.ticket = "next"
        return dict(name="寞寞", text="刚才说什么来着")

    monkeypatch.setattr(dialogue, "volunteer", slow)
    out = client.post("/api/regs/tick", json=dict(
        sid=sid, pid="p"*20, ticket=game.ticket, alive=["小满"],
        card=dict(lines=[dict(user="小满", text="寞寞", new=True)]),
    ))
    assert out.json() == dict(ok=True, lines=[])
    assert len(game.session.dialogue) == before


def test_momo_and_xiaoman_remember_the_same_joke_differently(room):
    game = Room("moment")
    prepare(game, "archive")
    text = "小满刚才也截图了，你怎么不管她？"
    for actor, channel in (("寞寞", "public"), ("提问箱", "qbox"), ("小满", "dm:小满"), ("夜航", "dm:夜航")):
        data = dialogue.prepare(game, actor, channel, message=text)["data"]
        assert data["小满在公屏打过的字"][0] == "主播名场面+1"
        if actor in ("寞寞", "提问箱"):
            assert "由着她" in data["你和小满"]
            assert "替小满拍也不行" in data["谁能截图"]
        else:
            assert "你和小满" not in data and "谁能截图" not in data
        if actor == "小满":
            assert "自己手机" in data["你存的图"]
        if channel != "qbox":
            assert "发不了截图" in data["聊天方式"]

    data = dialogue.prepare_peer(game, "寞寞", "小满", "我又截了一张")["data"]
    assert "偷笑" in data["你和小满"] and "你存的图" not in data
    data = dialogue.prepare_peer(game, "小满", "寞寞", "这回做了多久呀")["data"]
    assert "你存的图" in data and "你和小满" not in data


def test_returning_visitor_does_not_message_a_silent_player(room):
    from mogents.turns import stage_lines

    game = Room("quiet")
    game.session.apply(None, dict(channel="public", text="比心"))
    prepare(game, "visitor_return")
    assert all(x["channel"] == "public" for x in stage_lines(game, record=True))
    game.session.apply(None, dict(actor="芝士焗饭", channel="public", text="求你了主播，再来一次吧"))
    game.session.apply(None, dict(channel="public", text="今天几点下播"))
    game.session.apply(None, dict(channel="dm:27", text="你那边也这样？"))
    data = dialogue.prepare(game, "夜航", "dm:夜航", message="我问什么了")["data"]
    assert not data["对话"] and "你来提醒他的缘由" not in data
    assert data["玩家刚才在公屏说过的话"] == ["今天几点下播"]
    assert all("求你" not in text for text in data["玩家刚才在公屏说过的话"])
    assert any(x["发言人"] == "芝士焗饭" and "求你" in x["内容"] for x in data["旁听记录"])
    assert "你那边也这样" not in json.dumps(data, ensure_ascii=False)


def test_night_warning_follows_the_players_own_line(room, monkeypatch):
    from unittest.mock import AsyncMock
    from mogents import critical
    from .test_critical import send

    for node, choice, text in (
        ("visitor", "urge_leave", "你快把网页关了，快走"),
        ("visitor_return", "visitor_alarm", "刚才是主播在敲他家的门吗"),
    ):
        game = Room(node)
        prepare(game, node)
        monkeypatch.setattr(critical, "decide", AsyncMock(return_value={"choice": choice}))
        room[1].chat.return_value = speech("别在公屏说这个")
        out = send(game, text, message_id="once")
        assert out["extra_lines"] == [
            dict(channel="dm:夜航", speaker="夜航", text="别在公屏说这个", delay_ms=4800)
        ]
        assert send(game, text, message_id="once") == out
        data = dialogue.prepare(game, "夜航", "dm:夜航", message="我问什么了")["data"]
        assert data["你来提醒他的缘由"] == text
        assert [x["内容"] for x in data["对话"]] == ["别在公屏说这个"]
        assert "你来提醒他的缘由" not in dialogue.prepare(game, "27", "dm:27", message="在吗")["data"]
