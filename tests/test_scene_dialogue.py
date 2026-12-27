import json

from monet import Session
from mogents.monet_contract import jump_graph, room as current, script
from .conftest import speech
from .test_language_audit import prepare
from .test_turns import BASE, SID, submit


def test_mixed_question_and_no_cross_channel_memory(room):
    client, model = room
    model.chat.return_value = speech("嗯，数学一。", "玩家问过我生日")
    out = submit(client, "你也在备考吗？刚才那声鸡叫听见没", "dm:小满")
    assert out["reply"] == ["嗯，数学一。"] and out["react"] == "none"
    submit(client, "三月十七号", "qbox")
    out = submit(client, "小满你今天学什么")
    assert out["speaker"] == "小满"
    assert "生日" not in model.chat.call_args.kwargs["user_prompt"]
    submit(client, "小林是你室友吗", "dm:27")
    prompt = model.chat.call_args.kwargs
    assert "三月十七" not in prompt["user_prompt"]
    assert "小林是你的室友" in prompt["user_prompt"]


def test_named_viewer_and_no_repeated_reaction(room):
    client, model = room
    out = submit(client, "芝士你外卖点的啥呀")
    assert out["speaker"] == "芝士焗饭" and out["react"] == "none"
    assert submit(client, "下雨了")["react"] == "nod"
    assert submit(client, "下得真大")["react"] == "none"


def test_replay_separate_and_number_not_echoed(room):
    client, model = room
    r = current(SID)
    url = BASE + "story/" + SID + "/replay/868"
    assert client.get(url).status_code == 404
    prepare(r, "empty")
    model.chat.return_value = speech("我不知道")
    submit(client, "你知道314是哪吗", "dm:27")
    prompt = json.loads(model.chat.call_args.kwargs["user_prompt"])
    assert "314" in prompt["新消息"] and "不能确认" in prompt["本轮依据"]["私信"]
    assert submit(client, "人呢")["react"] == "none"


def test_heart_plea_cannot_be_interrupted_by_a_paid_order(room):
    client, model = room
    prepare(current(SID), "heart_plea")
    model.chat.return_value = speech("先等我一下w")
    out = submit(client, "比心", paid=True)
    assert out["decision"] == "early_order" and not out.get("motions_v2_plan")
    assert out["silent"] and not out["reply"]
    assert current(SID).session.state.node == "heart_plea"


def test_paid_drink_receipt_and_missing_pen(room):
    client, model = room
    r = current(SID)
    prepare(r, "request")
    model.chat.return_value = speech("我喝一口", action="照做")
    out = submit(client, "sip", "perk", paid=True)
    assert out["stage"]["active"] == ["action", "paid_action"]
    assert out["motions_v2_plan"]["requested_action"]["code"] == "M59"
    for name in ("paid_action", "drop_pen"):
        client.post(
            BASE + "story/" + SID + "/settle", json=dict(ticket=r.ticket, name=name)
        ).raise_for_status()
    model.chat.return_value = speech("能还给我吗？")
    submit(client, "笔归我了")
    assert "摊" in json.loads(model.chat.call_args.kwargs["user_prompt"])["眼前"]


def test_impossible_request_substitutes_laugh(room):
    client, model = room
    prepare(current(SID), "request")
    out = submit(client, "后空翻", paid=True)
    assert out["stage"]["node"] == "laugh"
    assert out["extra_lines"][0]["speaker"] == "芝士焗饭"
    assert out["motions_v2_plan"]["requested_action"]["code"] == "M65"
    model.chat.assert_called()


def test_critical_replies_use_speaker(room):
    client, model = room
    r = current(SID)
    prepare(r, "knock")
    for word, reply in [
        ("嗯", "还在敲，我要怎么办"),
        ("你先别管门", "可是还在敲..."),
    ]:
        model.chat.return_value = speech(reply)
        out = submit(client, word, "dm:芝士焗饭")
        assert out["reply"] == [reply]
    model.chat.assert_called()


def test_original_quote_not_in_a_private_reply(room):
    client, model = room
    r = current(SID)
    for cmd in r.session.script.summaries["IV"].proofs["all_firm"].commands:
        if r.session.state.node == "visitor":
            break
        r.session.apply(cmd)
    submit(client, "小林是哪天走的？", "qbox")
    quote = r.session.script.tables["vod"]["868:chat"]
    assert quote in client.get(BASE + "story/" + SID + "/replay/868").json()["lines"]
    out = submit(client, "小林你在吗", "replay:868")
    assert out["speaker"] == "小林" and "314" not in str(out["reply"])
    out = submit(client, "在吗", "replay:868")
    assert out["notice"] and not out["reply"]


def test_critical_timeout(room):
    client, model = room
    r = current(SID)
    prepare(r, "compare")
    model.chat.side_effect = TimeoutError()
    result = submit(client, "你刚发的图是什么？", "dm:27")
    assert result["failure"] == "TimeoutError" and model.chat.call_count == 3
    assert result["silent"] and not result["reply"]


def test_returned_pen_is_in_tablemate_context(room):
    from mogents import dialogue
    import asyncio

    client, model = room
    r = current(SID)
    prepare(r, "stay1")
    asyncio.run(dialogue.speak(r, "寞寞", "tablemate"))
    data = json.loads(model.chat.call_args.kwargs["user_prompt"])
    assert "他捡起来递给你" in data["掉笔那会儿"]


def test_personal_cards_and_private_roles(room):
    from mogents.dialogue import speaker_issue

    client, model = room
    model.chat.return_value = speech("在看呢")
    assert submit(client, "在吗", "dm:夜航")["reply"] == ["在看呢"]
    model.chat.assert_called()
    model.chat.return_value = speech("来了四十多天")
    submit(client, "你什么时候来的？", "dm:芝士焗饭")
    args = model.chat.call_args.kwargs
    assert "第1030天" in args["system_prompt"] and "第868天" in args["system_prompt"]
    assert "女主播" in args["system_prompt"]
    assert "玩家" in json.loads(args["user_prompt"])["收信人"]
    assert not speaker_issue("27", "dm:27", "小林是你室友？", "是。你认识他？")
    assert speaker_issue("芝士焗饭", "dm:芝士焗饭", "你先别出门", "你先别出门")
    assert not speaker_issue("芝士焗饭", "dm:芝士焗饭", "那天呢", "第868天我还没来")
    assert speaker_issue("芝士焗饭", "dm:芝士焗饭", "你来多久了", "我从第一天就在")
    assert speaker_issue("寞寞", "public", "小林什么时候走的，哪天？", "不记得了")


def test_pen_given_name_returns_in_the_ledger(room):
    client, _ = room
    line = "名字还是我帮你起的呢"
    for named in (False, True):
        r = current(SID)
        r.session = Session(script(), 7)
        sync = dict(sid=SID, seed=7)
        assert client.post(BASE + "session-state", json=sync).json()["ok"]
        if named:
            client.post(BASE + "session-state", json=dict(sid=SID, pen_named=True))
        for command in jump_graph()["witnesses"]["memory"]:
            r.session.apply(command)
        view = client.get(BASE + "story/" + SID).json()
        assert view["node"] == "memory"
        assert (view["named"] == line) == named
        assert (line in [x["text"] for x in view["lines"]]) == named


def test_anonymous_forward_then_authorship_question(room):
    from mogents import dialogue

    client, model = room
    prepare(current(SID), "request")
    qa = {"q": "是芝士焗饭问的吗", "a": "不知道哦，提问箱真的匿名，我也看不出是不是他问的"}
    channel = "dm:芝士焗饭"
    card = f"【转发提问箱记录】问「{qa['q']}」→ 答「{qa['a']}」"
    first = "你还真拿去问她了啊w"
    model.chat.return_value = speech(first)
    out = submit(client, card, channel, forwarded_qbox=qa, forwarded_post=True)
    assert out["reply"] == [first]
    assert "寞寞那句回答" in json.loads(model.chat.call_args.kwargs["user_prompt"])["此刻"]
    model.chat.return_value = speech("真不是我，怎么就怀疑上我了")
    answer = submit(client, "是你问的吗", channel)
    assert answer["reply"] == ["真不是我，怎么就怀疑上我了"]
    prompt = model.chat.call_args.kwargs
    rows = json.loads(prompt["user_prompt"])["对话"]
    dm = [(row["发言人"], row["内容"]) for row in rows if row["频道"] == channel]
    assert ("玩家", card) in dm and ("芝士焗饭", first) in dm
    assert "你不肯认" not in prompt["system_prompt"]

    public = dialogue.prepare(current(SID), "芝士焗饭", "public", message="芝士你拿到外卖了吗")
    assert first not in str(public["data"]) and qa["q"] not in str(public["data"])


def test_switch_topics_during_comparison(room):
    client, model = room
    r = current(SID)
    prepare(r, "screenshot")
    posts = [{"q": "刚才那个人死了吗", "a": "没有呀，他留下来了"}]
    feed = [{"user": "晚风吹过", "text": "那刚才外面敲门的是谁"}]
    feed += [{"user": "路人", "text": "晚安"}] * 15
    for text, reply in [
        ("我没留意", "嗯，我也拿不准"),
        ("刚才那个人呢", "他后来又说自己看岔了"),
        ("你吃夜宵吗", "偶尔吃"),
    ]:
        model.chat.return_value = speech(reply)
        out = submit(client, text, "dm:27", recent=feed, public_posts=posts, visitor="晚风吹过")
        assert out["reply"] and out["decision"] == "chat"
        calls = [json.loads(c.kwargs["user_prompt"]) for c in model.chat.call_args_list]
        data = next(d for d in reversed(calls) if d.get("新消息") == text)
        assert "要表达的意思" not in data
        assert data["公屏最近"][0] == {"发言人": "晚风吹过", "内容": feed[0]["text"]}
        assert data["公开匿名问答"] == [{"匿名提问": posts[0]["q"], "寞寞回复": posts[0]["a"]}]
        assert "证据原文" not in data
        assert r.session.state.node == "screenshot"
    assert any(x["内容"] == "刚才那个人呢" for x in data["对话"])


def test_recent_updates_are_shared_but_personal_state_is_not(room, monkeypatch):
    from unittest.mock import AsyncMock
    from mogents import critical, dialogue

    reader = AsyncMock(wraps=critical.classify)
    monkeypatch.setattr(critical, "classify", reader)

    client, model = room
    r = current(SID)
    prepare(r, "archive")
    feed = [{"user": "小满", "text": "笔漏墨了"}, {"user": "小满", "text": "换了蓝的"}]
    post = {"q": "今天用什么笔呀", "a": "黑色中性笔"}
    model.chat.return_value = speech("蓝的")
    response = client.post(BASE + "turn", json={
        "sid": SID, "msgs": [{"text": "她换了哪种颜色的"}], "to": "夜航",
        "recent": feed, "public_posts": [post], "activity": "phone", "study": "第四套刚开始",
        "completed": ["sip"], "games": ["刚赢了找不同"], "timer": "还剩八分钟",
    })
    assert response.status_code == 200
    calls = [json.loads(c.kwargs["user_prompt"]) for c in model.chat.call_args_list]
    public = next(d for d in calls if "新消息" in d)
    model.chat.reset_mock()
    submit(client, "她换了哪种颜色的", "dm:夜航", recent=feed, public_posts=[post],
           activity="phone", study="第四套刚开始", completed=["sip"], games=["刚赢了找不同"], timer="还剩八分钟")
    calls = [json.loads(c.kwargs["user_prompt"]) for c in model.chat.call_args_list]
    for data in [public, reader.call_args.args[0], next(d for d in calls if "新消息" in d)]:
        assert data["公屏最近"][-1] == {"发言人": "小满", "内容": "换了蓝的"}
        assert data["公开匿名问答"][0]["寞寞回复"] == post["a"]
        assert data["直播计时"] == "还剩八分钟"
        assert not {"你自己的自习进度", "收到消息时你在做什么", "刚才做过的动作", "刚才和玩家玩的游戏"} & data.keys()
    assert dialogue.visible_now(r, "小满", "dm:小满")["你自己的自习进度"] == "第四套刚开始"
    her = dialogue.visible_now(r, "寞寞", "public")
    assert her["刚才做过的动作"] == ["喝可可"] and her["刚才和玩家玩的游戏"] == ["刚赢了找不同"]
    assert "你自己的自习进度" not in her
    submit(client, "在干嘛", activity="writing", recent=[], public_posts=[])
    now = dialogue.visible_now(r, "寞寞", "public")
    assert now["最近动作变化"]["刚才"] == "拿着手机在看"
    assert now["最近动作变化"]["现在"] == "正在动笔写题"
    assert not {"公屏最近", "公开匿名问答", "刚才做过的动作", "刚才和玩家玩的游戏"} & now.keys()


def test_danger_remains_when_the_player_changes_topic(room):
    client, model = room
    r = current(SID)
    prepare(r, "returned")
    model.chat.return_value = speech("你听我说，外面还在敲")
    out = submit(client, "要不聊点别的，你喜欢猫还是狗", "dm:芝士焗饭")
    assert out["reply"] and r.session.state.node == "returned"
    calls = [json.loads(c.kwargs["user_prompt"]) for c in model.chat.call_args_list]
    data = next(d for d in calls if "新消息" in d)
    assert "要表达的意思" not in data
    assert "敲" in data["今晚的事"] and "遇险" in data["此刻"]


def test_reply_link_uses_only_an_existing_message_from_this_thread(room, monkeypatch):
    from unittest.mock import AsyncMock
    from mogents import critical

    client, model = room
    r = current(SID)
    prepare(r, "archive")
    reader = AsyncMock(return_value=dict(choice="none", relation="new", reply_to=0))
    monkeypatch.setattr(critical, "classify", reader)
    model.chat.return_value = speech("我今天写了两页")
    submit(client, "你今天写了多少", "dm:小满")
    submit(client, "我私下问夜航的事", "dm:夜航")
    reader.return_value = dict(choice="none", relation="follow", reply_to=2)
    model.chat.return_value = speech("数学")
    submit(client, "哪一科", "dm:小满")
    data = json.loads(model.chat.call_args.kwargs["user_prompt"])
    assert data["玩家这句是什么"]["这句接的是"] == {"谁": "小满", "原话": "我今天写了两页"}
    assert "我私下问夜航的事" not in str(data)
    reader.return_value = dict(choice="none", relation="follow", reply_to=1000)
    model.chat.return_value = speech("我不太确定")
    submit(client, "还记得吗", "dm:小满")
    assert "这句接的是" not in model.chat.call_args.kwargs["user_prompt"]


def test_settled_comparison_is_not_a_new_request_on_every_turn(room, monkeypatch):
    from unittest.mock import AsyncMock
    from mogents import critical

    client, model = room
    r = current(SID)
    prepare(r, "screenshot")
    reader = AsyncMock(return_value=dict(choice="honest", confidence="high"))
    monkeypatch.setattr(critical, "classify", reader)
    model.chat.return_value = speech("咱俩对不上，我找不到第868天的回放，你那边还有吗")
    submit(client, "我这边她没喝", "dm:27")
    assert r.session.state.values["truth"]
    assert "honest" in reader.call_args.args[0]["选项"]
    data = json.loads(model.chat.call_args.kwargs["user_prompt"])
    assert any("868" in part for part in data["本轮要传达"])
    reader.return_value = dict(choice="none", relation="new")
    model.chat.return_value = speech("他最后说自己看岔了")
    submit(client, "那个游客后来怎么说", "dm:27")
    reading = reader.call_args.args[0]
    assert "honest" not in reading["选项"] and "核对背景" not in reading
    data = json.loads(model.chat.call_args.kwargs["user_prompt"])
    assert "本轮要传达" not in data and "要表达的意思" not in data
