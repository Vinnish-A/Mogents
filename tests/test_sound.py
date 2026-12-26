"""鸡叫视频最后那一声：公屏上只有芝士叫他去投提问箱，投了她才含糊地答。"""

import time

from mogents import critical
from mogents.monet_contract import Room
from mogents.monet_contract import room as current

from .conftest import speech
from .test_language_audit import prepare
from .test_turns import SID, submit


def choose(monkeypatch, name):
    seen = {}

    async def classify(data, **_):
        seen.update(data)
        return dict(choice=name)

    monkeypatch.setattr(critical, "classify", classify)
    return seen


def test_only_cheese_points_to_the_box(room, monkeypatch):
    client, model = room
    prepare(current(SID), "visitor")
    choose(monkeypatch, "ask_sound")
    out = submit(client, "刚才那是什么声音")
    assert out["reply"] == [] and out["viewers"] == [dict(name="芝士焗饭", text="你去提问箱问问呗")]
    assert not model.chat.called
    model.chat.return_value = speech("都说了投箱子问她")
    assert submit(client, "到底谁在叫啊")["viewers"] == [dict(name="芝士焗饭", text="都说了投箱子问她")]


def test_the_box_gives_way_one_step_at_a_time(room, monkeypatch):
    client, model = room
    # 还在第一幕时可以连续追问。下一幕的提问箱每轮只有三次。
    game = current(SID)
    prepare(game, "rooster")
    game.store.write(game.store.meta, {"started": time.time_ns() - 440 * 10**9})
    choose(monkeypatch, "sound")
    assert submit(client, "刚才那是什么声音", "qbox", heard_scream=True)["reply"] == ["哪一声呀"]
    choose(monkeypatch, "last_sound")
    assert submit(client, "最后那一声", "qbox", heard_scream=True)["reply"] == ["你也听见啦"]
    assert submit(client, "那到底是什么", "qbox", heard_scream=True)["reply"] == ["没事呀，已经没有了"]
    assert not model.chat.called
    model.chat.return_value = speech("别惦记啦")
    assert submit(client, "你说啊", "qbox", heard_scream=True)["reply"] == ["别惦记啦"]


def test_naming_the_scream_skips_the_first_step(room, monkeypatch):
    client, _ = room
    prepare(current(SID), "visitor")
    choose(monkeypatch, "last_sound")
    assert submit(client, "谁在尖叫", "qbox")["reply"] == ["你也听见啦"]


def test_the_question_exists_only_after_the_video(room, monkeypatch):
    client, _ = room
    prepare(current(SID), "request")
    seen = choose(monkeypatch, "none")
    submit(client, "刚才什么声音")
    assert "ask_sound" not in seen["选项"]
    game = Room("rooster")
    prepare(game, "rooster")
    begin = lambda ago: game.store.write(game.store.meta, {"started": time.time_ns() - ago * 10**9})
    begin(0)
    assert not critical.rang(game)
    begin(400)
    assert not critical.rang(game)
    assert critical.rang(game, heard_scream=True)


def test_nobody_picks_up_a_fright(room, monkeypatch):
    client, model = room
    prepare(current(SID), "visitor")
    choose(monkeypatch, "scared")
    out = submit(client, "吓死我了")
    assert out["reply"] == [] and not out.get("viewers") and not model.chat.called


def test_how_far_she_gave_way_is_saved(room):
    game = Room("saved")
    prepare(game, "visitor")
    game.sound["qbox"] = 2
    game.save(1)
    game.sound = dict(public=0, qbox=0)
    game.restore(1)
    assert game.sound == dict(public=0, qbox=2)
