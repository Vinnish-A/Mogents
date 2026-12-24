from mogents.monet_contract import room as current


def test_look_retains_one_receipt_across_welcome_timeout(room):
    client, _ = room
    sid = "switch-tabs"
    url = "/api/mogents/story/" + sid

    def post(path, ticket, **data):
        response = client.post(url + path, json=dict(ticket=ticket, **data))
        assert response.status_code == 200, response.text
        return response.json()

    hello = post("/choose/zaima", client.get(url).json()["ticket"])
    start = post("/settle", hello["ticket"], name="hello")
    first = post("/screen", start["ticket"])
    assert first["active"] == ["insert", "look"]
    ticket = first["ticket"]
    assert post("/screen", ticket)["ticket"] == ticket
    current(sid).since -= 60
    next_beat = post("/timeout", ticket)
    assert next_beat["node"] == "visiting"
    assert next_beat["ticket"] == ticket
    assert next_beat["active"] == first["active"]
    result = post("/settle", ticket, name="look")
    assert result["active"] == ["action", "visiting"]
    assert result["ticket"] != ticket
    assert client.post(url + "/settle", json=dict(ticket=ticket, name="look")).status_code == 409
