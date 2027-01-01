"""能猫换房只算一次普通离场。桌面客户端不决定宽限和生死。"""
import time
from types import SimpleNamespace

import pytest

from mogents import monet_contract
from .test_language_audit import prepare


STORY = "/api/mogents/story/desktop"
SWITCH = {"reason": "switch"}


def test_browsing_before_greeting_is_free(room):
    api, _ = room
    r = monet_contract.room("desktop")
    for node in monet_contract.timing.GREETING:
        initial = api.get(STORY).json()
        assert initial["node"] == node
        assert initial["room"] == dict(joined=False, can_leave=True, remaining=None, moli=None)
        for body in (SWITCH, None):
            back = api.post(STORY + "/leave", json=body).json()
            assert back["ticket"] == initial["ticket"] and not back["away"]
            assert r.left_at is None and "reconnected" not in r.session.state.counts
        r.since -= 61
        api.post(STORY + "/timeout").raise_for_status()
    assert api.post(STORY + "/leave", json=SWITCH).status_code == 409
    removed = api.post(STORY + "/leave").json()
    assert removed["away"] and removed["kick"]["cause"] == "zaima"
    assert removed["room"]["moli"] is None
    assert not removed["room"]["can_leave"] and removed["room"]["remaining"] is None


def test_switching_tracks_one_deadline_and_one_return(room):
    api, _ = room
    hello = api.post(STORY + "/choose/zaima").json()
    badge = hello["room"]["moli"]
    assert badge["level"] == 1 and badge["trigger"] == "speak"
    assert hello["room"] == dict(joined=True, can_leave=True, remaining=None, moli=badge)
    r = monet_contract.room("desktop")
    first = api.post(STORY + "/leave", json={**SWITCH, "ticket": hello["ticket"]}).json()
    assert first["away"] and not first["room"]["can_leave"]
    assert first["room"]["moli"] == badge
    assert 59 < first["room"]["remaining"] <= 60
    assert not first["kick"]["cause"] and first["kick"]["times"] == 0
    r.left_at -= 19
    for body in (SWITCH, None, {**SWITCH, "ticket": hello["ticket"]}):
        duplicate = api.post(STORY + "/leave", json=body).json()
        assert duplicate["ticket"] == first["ticket"]
        assert 40 < duplicate["room"]["remaining"] <= 41
    back = api.post(STORY + "/return", json={"ticket": first["ticket"]}).json()
    assert not back["away"] and back["active"] == ["action", "hello"]
    assert back["room"]["moli"] == badge
    assert r.session.state.counts["reconnected"] == 1
    assert api.post(STORY + "/return").status_code == 409
    assert api.post(STORY + "/leave", json={**SWITCH, "ticket": hello["ticket"]}).status_code == 409
    api.post(STORY + "/settle", json=dict(ticket=back["ticket"], name="hello")).raise_for_status()
    second = api.post(STORY + "/leave", json=SWITCH).json()
    assert 29 < second["room"]["remaining"] <= 30
    r.left_at -= 30.1
    dead = api.post(STORY + "/return", json={"ticket": second["ticket"]}).json()
    assert dead["node"] == "dead" and dead["ending"] and not dead["away"]
    assert dead["room"]["remaining"] is None and dead["kick"]["times"] == 0
    assert dead["room"]["moli"] is None
    assert api.get(STORY).json()["revision"] == dead["revision"]


def test_restart_during_switch_or_close_still_costs_wall_time(room, monkeypatch):
    api, _ = room
    prepare(monet_contract.room("desktop"), "archive")
    api.post(STORY + "/leave", json=SWITCH).raise_for_status()
    now = time.time()
    clock = SimpleNamespace(time=lambda: now, monotonic=time.monotonic, time_ns=time.time_ns)
    monkeypatch.setattr(monet_contract, "time", clock)
    now += 37
    monet_contract.rooms.clear()
    away = api.get(STORY).json()
    assert away["away"] and 22 < away["room"]["remaining"] <= 23
    assert away["room"]["moli"]["trigger"] == "linger"
    api.post(STORY + "/leave").raise_for_status()
    now += 24
    monet_contract.rooms.clear()
    dead = api.get(STORY).json()
    assert dead["node"] == "dead" and dead["ending"] and not dead["kick"]["times"]
    assert api.post(STORY + "/return").json()["ticket"] == dead["ticket"]


def test_expiry_during_hello_drains_the_old_action_once(room):
    api, _ = room
    hello = api.post(STORY + "/choose/zaima").json()
    api.post(STORY + "/leave", json=SWITCH).raise_for_status()
    r = monet_contract.room("desktop")
    r.left_at -= 60.1
    dead = api.get(STORY).json()
    assert dead["node"] == "dead" and dead["active"] is None and not dead["away"]
    assert api.post(STORY + "/settle", json=dict(ticket=hello["ticket"], name="hello")).status_code == 409
    assert r.session.records[-1]["command"] == dict(op="finish", name="hello")
    monet_contract.rooms.clear()
    restored = api.get(STORY).json()
    assert restored["node"] == "dead" and restored["active"] is None
    assert restored["revision"] == dead["revision"]


@pytest.mark.parametrize("node", ["desync", "returned", "stay1"])
def test_special_beats_do_not_become_room_switches(room, node):
    api, _ = room
    r = monet_contract.room("desktop")
    prepare(r, node)
    view = api.get(STORY).json()
    assert view["room"]["joined"] and not view["room"]["can_leave"]
    if node == "stay1":
        assert view["room"]["moli"] is None
    assert api.post(STORY + "/leave", json=SWITCH).status_code == 409
    assert r.left_at is None and r.ticket == view["ticket"]


def test_switch_cannot_reclassify_a_kick(room):
    api, _ = room
    r = monet_contract.room("desktop")
    prepare(r, "archive")
    active = api.post(STORY + "/controls").json()
    assert not active["room"]["can_leave"]
    assert active["room"]["moli"] is None
    assert api.post(STORY + "/leave", json=SWITCH).status_code == 409
    outside = api.post(STORY + "/settle", json=dict(ticket=active["ticket"], name="kick")).json()
    r.left_at -= 12
    after = api.post(STORY + "/leave", json=SWITCH).json()
    assert after["ticket"] == outside["ticket"] and after["room"]["remaining"] is None
    assert after["room"]["moli"] is None
    assert 17 < after["kick"]["remaining"] <= 18
    back = api.post(STORY + "/return").json()
    assert back["kick"]["times"] == 1
    assert back["room"]["moli"]["trigger"] == "linger"
    assert "reconnected" not in r.session.state.counts
