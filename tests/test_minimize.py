"""桌面收进托盘时，播放器、认门、同桌与进楼各自剩下的时间都不走。"""
import time

import pytest

from mogents import monet_contract
from .test_language_audit import prepare


PATH = "/api/mogents/story/tray-test"


@pytest.fixture
def tray(room, monkeypatch):
    wall, tick = time.time_ns(), time.monotonic()

    class Clock:
        offset = 0
        monotonic = staticmethod(lambda: tick + Clock.offset)
        time_ns = staticmethod(lambda: wall + Clock.offset * 10**9)
        time = staticmethod(lambda: Clock.time_ns() / 1e9)

    monkeypatch.setattr(monet_contract, "time", Clock)
    r = monet_contract.room("tray-test")

    def request(op="", **body):
        api = room[0]
        res = api.post(PATH + "/" + op, json=body) if op else api.get(PATH)
        res.raise_for_status()
        return res.json()

    return r, Clock, request


@pytest.mark.parametrize("node", ["request", "archive", "focus", "empty", "negotiate", "stay1"])
def test_minimize_freezes_each_act_without_starting_a_new_beat(tray, node):
    r, clock, call = tray
    prepare(r, node)
    r.store.write(r.store.meta, {"started": clock.time_ns() - 9 * 10**9})
    before = call("minimize")
    assert before["minimized"] and not before.get("player_paused")
    clock.offset = 1200
    for op in ("minimize", "", "timeout", "restore", "restore"):
        v = call(op)
        for key in ("ticket", "node", "active", "remaining", "pomodoro"):
            assert v[key] == before[key]
        assert r.elapsed() == 9
    assert not v["minimized"]
    clock.offset += 3
    assert r.elapsed() == 12
    if node == "empty":
        assert call()["remaining"] == pytest.approx(177)


def test_before_room_and_overlapping_player_pause(tray):
    r, clock, call = tray
    call("minimize")
    clock.offset += 350
    call("restore")
    assert not r.store.meta.exists()
    prepare(r, "request")
    paused = call("pause")
    clock.offset += 4
    call("minimize")
    clock.offset += 140
    restored = call("restore")
    assert restored["player_paused"] and restored["remaining"] == paused["remaining"]
    call("minimize")
    clock.offset += 40
    assert not call("resume")["player_paused"]
    clock.offset += 40
    assert call("restore")["remaining"] == paused["remaining"]
    clock.offset += 1
    assert call()["remaining"] == pytest.approx(paused["remaining"] - 1)


@pytest.mark.parametrize("restart", [False, True])
def test_room_switch_and_real_tray_exit(tray, restart):
    r, clock, call = tray
    prepare(r, "empty")
    call()
    call("leave", reason="switch")
    clock.offset += 12
    assert call("minimize")["room"]["remaining"] == pytest.approx(48)
    clock.offset += 600
    assert call()["room"]["remaining"] == pytest.approx(48)
    if restart:
        monet_contract.rooms.clear()
        v = call()
    else:
        v = call("leave")
    assert not v["minimized"] and v["room"]["remaining"] == pytest.approx(48)
    clock.offset += 49
    assert call()["node"] == "dead"


def test_return_within_deadline_and_leave_again(tray):
    r, clock, call = tray
    prepare(r, "empty")
    call()
    call("leave", reason="switch")
    clock.offset += 20
    call("minimize")
    clock.offset += 500
    assert call("restore")["room"]["remaining"] == pytest.approx(40)
    clock.offset += 1
    v = call("return")
    assert v["node"] == "empty" and v["remaining"] == pytest.approx(159)
    assert call("leave", reason="switch")["room"]["remaining"] == pytest.approx(30)


def test_kicked_player_and_real_exit(tray):
    r, clock, call = tray
    prepare(r, "archive")
    kick = call("controls")
    outside = call("settle", ticket=kick["ticket"], name="kick")
    assert outside["kick"]["cause"]
    held = call("minimize")
    clock.offset += 900
    assert call()["kick"] == held["kick"]
    assert call("restore")["kick"] == held["kick"]
    clock.offset += 4
    assert call()["kick"]["remaining"] == pytest.approx(held["kick"]["remaining"] - 4)
    assert call("return")["node"] == "archive"
    call("minimize")
    clock.offset += 400
    outside = call("leave")
    assert outside["away"] and not outside["minimized"]
    assert outside["room"]["remaining"] == pytest.approx(60)  # 被踢不消耗普通离场的首次宽限


def test_pen_drag_and_apartment_clock(tray):
    r, clock, call = tray
    prepare(r, "stay1")
    r.drag_started = clock.monotonic() - 1
    r.landed = clock.time() - 5
    call("minimize")
    clock.offset += 725
    call("restore")
    assert r.play_now() - r.drag_started == pytest.approx(1)
    assert clock.time() - r.landed == pytest.approx(5)
