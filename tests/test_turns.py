import json

import pytest

from mogents.monet_contract import room as current
from mogents.monet_contract import world
from mogents.voice import VOICE

from .conftest import speech

SID = "dialogue-test"
BASE = "/api/mogents/"


def submit(client, text, channel="public", **kw):
    response = client.post(
        BASE + "v6-step", json=dict(sid=SID, channel=channel, text=text, **kw)
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    "bad",
    [
        "我这套模拟卷还有两页",
        "等我写完题再聊",
        "我得先做题",
        "刚把试卷翻开",
        "密码是七三九一",
        "我一直都在",
        "主人",
        "我写完这道题再说",
    ],
)
def test_rewrite_once_without_punctuation_edits(room, bad):
    client, model = room
    model.chat.side_effect = [speech(bad), speech("啊？我正想问你呢～")]
    out = submit(client, "雨停了吗")
    assert out["reply"] == ["啊？我正想问你呢～"]
    assert model.chat.call_count == 2
    assert len(current(SID).session.dialogue) == 2


def test_history(room):
    client, model = room
    model.chat.side_effect = [speech(f"答{i}", f"爱好{i}") for i in range(8)]
    for i in range(7):
        submit(client, f"问题{i}")
    submit(client, "今天累吗")
    prompt = model.chat.call_args.kwargs
    assert prompt["system_prompt"].startswith(VOICE + "\n\n你是寞寞")
    data = json.loads(prompt["user_prompt"])
    assert [x["text"] for x in data["对话"]] == ["问题5", "答5", "问题6", "答6"]
    assert data["记忆"] == [f"爱好{i}" for i in range(2, 7)]
    assert "模拟卷" not in prompt["user_prompt"]
    assert model.chat.call_count == 8


def test_private_and_restore(room):
    client, model = room
    model.chat.side_effect = [
        speech("我也喜欢", "爱吃藕"),
        speech("几点了", "临时记忆"),
        speech(),
        speech(),
    ]
    submit(client, "我爱吃藕", "dm:27")
    story = BASE + "story/" + SID
    assert client.post(story + "/save/1").is_success
    submit(client, "那是后来", "dm:27")
    assert client.post(story + "/restore/1").is_success
    submit(client, "你好", "dm:小满")
    assert "藕" not in model.chat.call_args.kwargs["user_prompt"]
    submit(client, "我喜欢什么", "dm:27")
    data = json.loads(model.chat.call_args.kwargs["user_prompt"])
    assert data["记忆"] == ["爱吃藕"] and "后来" not in str(data)


def test_quote_and_action(room):
    client, model = room
    for text in ("小林的口头禅是什么？", "你刚才看见她在喝水吗？", "我先走了"):
        assert submit(client, text)["reply"]
    model.chat.assert_not_called()
    assert not submit(client, "摇花手")["motions_v2_plan"]
    model.chat.return_value = speech("好，等我一下", action="照做")
    assert (
        submit(client, "摇花手", paid=True)["motions_v2_plan"]["requested_action"][
            "code"
        ]
        == "M04"
    )


def test_abstain_and_error(room, caplog):
    client, model = room
    model.chat.side_effect = TimeoutError("不能进日志")
    out = submit(client, "你考研吗？")
    assert out["stage"]["node"] == "welcome" and out["fallback"] and out["reply"]
    assert "TimeoutError" in caplog.text and "不能进日志" not in caplog.text
    model.chat.side_effect = [speech("密码是7391")] * 2
    assert submit(client, "你好")["fallback"]
    assert model.chat.call_count == 3


def test_seed():
    for seed in range(1000):
        pin, door = world(seed)
        assert len(set(pin)) == 4 and "0" not in pin and door != "0314"
