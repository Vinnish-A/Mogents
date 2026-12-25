"""常驻自己拿主意：能不能动归代码管，动什么由模型定。"""
import asyncio
from unittest.mock import AsyncMock

import pytest

from mogents import dialogue, monet_contract, wish

from .test_critical import prepare


@pytest.fixture
def scene(room, monkeypatch):
    r = monet_contract.room("wish")
    prepare(r, "negotiate")
    now = [1000.0]
    monkeypatch.setattr(r, "elapsed", lambda: now[0])
    r.back_at = None
    r.reach_out()
    now[0] += 60
    r.session.apply(None, dict(channel="public", text="你手里那支笔是谁的"))
    wish.next_up(r)  # 玩家刚说完
    now[0] += 30
    return r, now


def decide(monkeypatch, where, line, how=""):
    monkeypatch.setattr(dialogue, "ask", AsyncMock(return_value=dict(do=where, line=line, how=how, why="")))
    monkeypatch.setattr(dialogue, "speak", AsyncMock(return_value=dict(line=line)))


def test_an_unanswered_message_is_not_chased(scene, monkeypatch):
    r, now = scene
    decide(monkeypatch, "私聊", "别问了", "2")
    asyncio.run(wish.step(r, "夜航"))
    assert r.followups[-1]["channel"] == "dm:夜航"
    assert "2" not in wish.moves(r, "夜航")
    now[0] += wish.OWN + 60
    r.session.apply(None, dict(channel="public", text="那你那边有门吗"))
    assert wish.ignored(r, "夜航")
    r.weighed_at.update({a: now[0] for a in ("小满", "芝士焗饭", "27")})
    assert wish.next_up(r) != "夜航"
    r.session.apply(None, dict(channel="dm:夜航", text="为什么不能问"))
    assert not wish.ignored(r, "夜航")


def test_the_box_shows_the_question_but_not_who_asked(scene, monkeypatch):
    r, _ = scene
    decide(monkeypatch, "提问箱", "小林那晚跟你说了什么")
    asyncio.run(wish.step(r, "27"))
    post = r.followups[-1]
    assert post["posted"] and post["question"] == "小林那晚跟你说了什么" and post["speaker"] == "提问箱"
    assert any("有人匿名问：小林那晚" in text for *_, text in wish.seen(r, "小满"))
    assert not r.did("小满", "dm:小满") and r.did("27", "dm:27")
    assert not r.did("27", "public")  # 公屏上不带出来
    r.save(1)
    r.restore(1)
    assert r.did("27", "dm:27") and list(r.posted.values()) == ["小林那晚跟你说了什么"]


def test_nobody_sees_anothers_private_talk(scene):
    r, _ = scene
    r.session.apply(None, dict(channel="dm:27", text="小林回我了"))
    assert any("小林回我了" in text for *_, text in wish.seen(r, "27"))
    assert not any("小林回我了" in text for *_, text in wish.seen(r, "夜航"))


def test_he_drops_it_when_the_player_comes_to_him_first(scene, monkeypatch):
    r, now = scene

    async def weigh(room, actor):
        room.chatted["dm:" + actor] = now[0]
        return dict(where="dm", how="", line="你今晚打算待到几点")

    monkeypatch.setattr(wish, "weigh", weigh)
    monkeypatch.setattr(dialogue, "speak", AsyncMock(return_value=dict(line="你今晚打算待到几点")))
    before = len(r.followups)
    asyncio.run(wish.step(r, "芝士焗饭"))
    assert len(r.followups) == before and r.stirring is None
