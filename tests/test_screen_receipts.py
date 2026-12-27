from mogents.monet_contract import room as current


def test_first_act_tab_switch_leaves_welcome_and_its_timeout_alone(room):
    client, _ = room
    sid = "switch-tabs"
    url = "/api/mogents/story/" + sid

    def post(path, ticket, **data):
        response = client.post(url + path, json=dict(ticket=ticket, **data))
        assert response.status_code == 200, response.text
        return response.json()

    hello = post("/choose/zaima", client.get(url).json()["ticket"])
    start = post("/settle", hello["ticket"], name="hello")
    ticket = start["ticket"]
    count = len(current(sid).session.records)
    assert not start["screen_available"] and not start["controls_available"]
    for path in ("/screen", "/screen", "/controls", "/shots"):
        result = post(path, ticket)
        assert result["ticket"] == ticket and not result["active"]
    assert len(current(sid).session.records) == count
    current(sid).since -= 60
    next_beat = post("/timeout", ticket)
    assert next_beat["node"] == "visiting"
    assert next_beat["active"] == ["action", "visiting"]
    assert next_beat["ticket"] != ticket
    assert client.post(url + "/settle", json=dict(ticket=ticket, name="look")).status_code == 409


def test_controls_kick_starts_clock_at_receipt_and_resumes(room):
    from .test_language_audit import prepare

    client, _ = room
    sid = "controls"
    path = "/api/mogents/story/" + sid
    r = current(sid)
    for node in ("arrival", "stay1"):
        if node == "stay1":
            prepare(r, node)
        response = client.post(path + "/controls", json=dict(ticket=r.ticket))
        assert response.is_success
        view = response.json()
        assert not view["controls_available"] and "control_lines" not in view
        assert not view["kick"]["cause"]

    sid = "controls-archive"
    path = "/api/mogents/story/" + sid
    r = current(sid)
    prepare(r, "archive")
    view = r.view()
    assert view["controls_available"] and view["screen_available"]
    assert view["control_reactions"] == {
        "3": {"away": "stare", "mute": "ear", "pause": "look"},
        "5": {"away": "call", "mute": "whisper", "pause": "glass"},
        "7": "warn", "8": "freeze",
    }
    assert view["control_lines"]["whisper"] == "装聋啊？我贴着你耳朵说。"
    response = client.post(path + "/controls", json=dict(ticket=view["ticket"]))
    assert response.is_success
    kick = response.json()
    assert kick["active"] == ["insert", "kick"] and not kick["controls_available"]
    assert kick["kick"] == dict(cause="controls", counts={}, times=0)
    assert not kick["away"] and r.left_at is None
    assert client.post(path + "/controls", json=dict(ticket=view["ticket"])).status_code == 409
    response = client.post(path + "/settle", json=dict(ticket=kick["ticket"], name="kick"))
    assert response.is_success
    outside = response.json()
    assert outside["away"] and 29 < outside["kick"]["remaining"] <= 30
    assert outside["kick"]["counts"] == {"controls": 1}
    response = client.post(path + "/return", json=dict(ticket=outside["ticket"]))
    assert response.is_success
    resumed = response.json()
    assert resumed["node"] == "archive" and resumed["controls_available"]
    assert resumed["kick"] == dict(cause=None, counts={"controls": 1}, times=1)
