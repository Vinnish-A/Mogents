import json

from mogents.monet_contract import room as get_room
from .conftest import speech
from .test_language_audit import prepare


def test_pen_is_bound_to_one_window_and_does_not_send(room):
    client, model = room
    r = get_room("testing-pen")
    path = "/api/mogents/ghost-pen"
    req = dict(sid=r.sid, channel="dm:27", recent=[dict(speaker="27", text="没看清")])
    assert not client.post(path, json=req).json()["candidates"]
    prepare(r, "archive")
    before = len(r.session.dialogue)
    model.chat.return_value = speech("也许是我卡了")
    for _ in range(2):
        assert client.post(path, json=req).json()["candidates"] == ["也许是我卡了"]
    assert model.chat.call_count == 1
    model.chat.return_value = speech("那先不问了")
    req.update(channel="qbox", recent=[dict(speaker="匿名", text="回放呢")])
    assert client.post(path, json=req).json()["candidates"] == ["那先不问了"]
    sent = model.chat.call_args.kwargs
    assert "你是那支旧笔" in sent["system_prompt"]
    data = json.loads(sent["user_prompt"])
    assert data["上次写过"] == []
    assert data["最近对话"] == [{"说话人": "匿名", "内容": "回放呢"}]
    assert len(r.session.dialogue) == before
