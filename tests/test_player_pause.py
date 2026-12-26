"""播放器暂停只扣直播时间，不改第一次进房时刻，不免除被踢惩罚。"""
import time

import pytest

from mogents.monet_contract import Room, room as get_room
from .test_language_audit import prepare


def test_pause_clock(room, monkeypatch):
    api = room[0]
    r = get_room("pause-clock")
    prepare(r, "request")
    path = "/api/mogents/story/pause-clock"
    wall, mono = time.time_ns(), time.monotonic()
    offset = 0
    from mogents import monet_contract

    class Clock:
        time_ns = staticmethod(lambda: wall + offset * 10**9)
        monotonic = staticmethod(lambda: mono + offset)
        time = staticmethod(lambda: wall / 10**9 + offset)

    monkeypatch.setattr(monet_contract, "time", Clock)
    r.store.write(r.store.meta, {"started": wall - 332 * 10**9})
    started = r.store.started
    held = api.post(path + "/pause").json()
    assert held["player_paused"] and held["pomodoro"] == {"mode": "break", "left": 268}
    offset = 450
    for result in (api.get(path), api.post(path + "/pause"), api.post(path + "/timeout")):
        v = result.json()
        assert v["player_paused"] and v["node"] == "request"
        assert v["remaining"] == pytest.approx(held["remaining"])
        assert v["pomodoro"] == held["pomodoro"]
    for _ in range(2):
        resumed = api.post(path + "/resume").json()
        assert not resumed["player_paused"]
        assert resumed["pomodoro"] == held["pomodoro"]
        assert resumed["remaining"] == pytest.approx(held["remaining"])
    offset += 5
    assert r.elapsed() == Room(r.sid).elapsed() == 337
    assert r.store.started == started
    assert r.view()["remaining"] == pytest.approx(held["remaining"] - 5)


def test_player_cannot_pause_removal(room):
    api = room[0]
    r = get_room("pause-removal")
    path = "/api/mogents/story/pause-removal"
    assert "player_paused" not in api.post(path + "/pause").json()
    assert not r.store.meta.exists()
    for _ in range(6):
        if r.session.state.node == "removed":
            break
        r.since -= 120
        api.post(path + "/timeout")
    assert r.session.state.node == "removed"
    api.post(path + "/settle", json=dict(ticket=r.ticket, name="removed")).raise_for_status()
    assert r.outside
    assert "player_paused" not in api.post(path + "/pause").json()
    r.left_at -= 10
    assert api.get(path).json()["kick"]["remaining"] < 21


def test_slot_keeps_break_and_order_time_across_restart(room, monkeypatch):
    from mogents import monet_contract
    from .test_critical import send

    r = get_room("clock-restart")
    prepare(r, "request")
    wall, mono = time.time_ns(), time.monotonic()
    offset = 0

    class Clock:
        time_ns = staticmethod(lambda: wall + offset * 10**9)
        monotonic = staticmethod(lambda: mono + offset)
        time = staticmethod(lambda: wall / 10**9 + offset)

    monkeypatch.setattr(monet_contract, "time", Clock)
    r.store.write(r.store.meta, {"started": wall - 332 * 10**9})
    r.reset_clock()
    offset = 7
    r.hold_player(True)
    offset += 450
    before = r.save(1)
    assert before["pomodoro"] == {"mode": "break", "left": 261}
    assert before["remaining"] == 23
    offset += 900
    restored = Room(r.sid)
    view = restored.restore(1, loading=True)
    offset += 24
    assert view["player_paused"]
    restored.hold_player(False)
    assert restored.view()["pomodoro"] == before["pomodoro"]
    assert restored.view()["remaining"] == before["remaining"]
    assert restored.store.started == wall - 332 * 10**9
    offset += 2
    assert restored.view()["remaining"] == 21
    send(restored, "摇花手", paid=True)
    assert restored.save(2)["paid_move"]["code"] == "M04"
    from mogents.turns import recorded_order
    assert recorded_order(restored.session)["code"] == "M04"
    offset += 500
    again = Room(r.sid)
    pending = again.restore(2)
    assert pending["node"] == "paid_action" and pending["paid_move"]["code"] == "M04"
    assert pending["pomodoro"] == {"mode": "break", "left": 259}
    assert again.restore(1)["remaining"] == 23


def test_live_restart_keeps_unlocked_day_clock_and_ticket(room):
    from mogents import monet_contract
    from .test_critical import send

    client, _ = room
    r = get_room("live-archive")
    prepare(r, "archive")
    path = "/api/mogents/story/live-archive"
    assert send(r, "868 被隐藏了吗", "qbox")["decision"] == "ask_868"
    before = client.post(path + "/pause").json()
    monet_contract.rooms.pop(r.sid)
    after = client.get(path).json()
    assert after["node"] == "archive" and after["player_paused"]
    assert after["ticket"] == before["ticket"]
    assert after["unlocked"] == before["unlocked"] == ["d0868"]
    assert after["pomodoro"] == before["pomodoro"]
    assert after["remaining"] == pytest.approx(before["remaining"])


def test_bad_live_archive_does_not_disable_manual_slot(room):
    from mogents import monet_contract

    api = room[0]
    r = get_room("invalid-live")
    prepare(r, "archive")
    path = "/api/mogents/story/invalid-live"
    api.post(path + "/save/2").raise_for_status()
    monet_contract.rooms.pop(r.sid)
    r.store.write(r.store.root / "live.json", {"story": {}})
    assert api.get(path).status_code == 400
    assert api.post(path + "/restore/1").status_code == 400
    assert api.get(path).status_code == 400
    assert api.post(path + "/restore/2").json()["node"] == "archive"
    monet_contract.rooms.pop(r.sid)
    assert api.get(path).json()["node"] == "archive"
