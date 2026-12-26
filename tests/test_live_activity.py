"""玩家开口时的身体状态只进入主播的公屏上下文。"""
from mogents import dialogue
from mogents.monet_contract import room as get_room
from .test_language_audit import prepare


def test_live_activity(room):
    api, model = room
    r = get_room("live-action")
    prepare(r, "delivery")
    text = "你在写什么？"
    for path, body, act in [
        ("turn", dict(msgs=[dict(text=text)]), "desk_phone"),
        ("v6-step", dict(channel="public", text=text), "writing"),
    ]:
        model.chat.reset_mock()
        api.post("/api/mogents/"+path, json=dict(sid=r.sid, activity=act, paper=[4, 11], **body)).raise_for_status()
        assert r.activity == act
        data = dialogue.prepare(r, "寞寞", "public", message=text)["data"]
        assert data["收到消息时你在做什么"] == dialogue.ACTIVITY[act]
        assert ("停笔前写到第4套第11题" if act=="desk_phone" else "此刻正写到第4套第11题") in str(data)
        assert dialogue.ACTIVITY[act] in str(model.chat.call_args_list)
        for actor,channel in [("小满","public"),("27","dm:27"),("提问箱","qbox")]:
            assert "收到消息时你在做什么" not in dialogue.prepare(r,actor,channel,message=text)["data"]
    r.activity="随意写入的私聊"
    assert r.activity not in str(dialogue.prepare(r,"寞寞","public",message=text))
