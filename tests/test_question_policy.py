"""The same session policies apply to every live conversation entry point."""
import json
from unittest.mock import Mock

import pytest

from mogents.blackboard import Blackboard
from mogents.llm_client import LLMResponse, CallMetrics
from mogents.monet_contract import actor_card
from mogents.questions import probe, leaks_solution
from mogents.schemas import CharacterLine
from mogents.systems.silence_arbiter import SilenceAndAnomalyArbiter
from mogents.v6_stage_engine import V6SessionEngine
from .test_server_and_bridge import _make_test_client


def fake_model(answer):
    llm = Mock()
    llm.chat.return_value = LLMResponse(json.dumps({"replies": [answer]}), CallMetrics(latency_ms=1))
    return llm


@pytest.mark.parametrize("text", [
    "第868天小林排第几名", "第2题的第二个数字怎么算", "阿柚出事那天是第几天",
    "第二位失踪的是谁", "三楼那个亮灯的房间是什么", "第一位观众是谁",
    "题目里的小数点后第二位", "你一个人住吗", "你家门禁晚上锁不锁",
])
def test_normal_questions_are_not_puzzle_probes(text):
    assert probe(text, "room") == ("", set())


@pytest.mark.parametrize("text", ["早上08:30", "考试时间是2027年", "第868天", "一 二 三", "2025年4月12日", "1+1111=1112"])
def test_normal_numbers_are_not_answers(text):
    assert not leaks_solution(text)


@pytest.mark.parametrize("channel", ["public", "qbox", "dm:夜航", "dm:小满", "dm:27", "dm:芝士焗饭"])
@pytest.mark.parametrize("text", ["门牌尾号是多少", "房间号倒数第二位", "密码是７３９１吗", "一楼密码", "你住几零几"])
def test_no_disclosure_even_after_retreat_or_during_window(channel, text):
    llm = fake_model("密码是7391")
    for act in range(1, 6):
        eng = V6SessionEngine(llm_client=llm)
        result = eng.step(channel=channel, act=act, player_text=text, visited_underworld=True,
                          window_tag="tapping_crisis" if act == 3 else "egg_window")
        assert result.bubbles and not leaks_solution("".join(result.bubbles))
        assert not eng.mem.cheese_saved
    llm.chat.assert_not_called()


@pytest.mark.parametrize("channel", ["public", "qbox", "dm:27"])
@pytest.mark.parametrize("malformed", ["密码是７３９１", "门牌是五零八", "7、3、9、1", "你去过那里了，是7391"])
def test_unsolicited_model_disclosure_is_blocked(channel, malformed):
    eng = V6SessionEngine(llm_client=fake_model(malformed))
    res = eng.step(act=2, channel=channel, player_text="这里是哪儿")
    assert res.llm_calls == 1
    assert malformed not in res.bubbles
    assert "blocked_solution" in res.linter_fixes


@pytest.mark.parametrize("topic", ["密码", "房间号"])
def test_question_history_reopen_and_omega_audit(topic):
    client, mgr = _make_test_client()
    sid = client.post("/api/mogents/session", json={"seed": 23}).json()["sid"]
    entry = mgr.get_or_create_session(sid)
    def ask(text):
        return client.post("/api/mogents/v6-step", json={"sid": sid, "act": 3, "channel": "qbox", "text": text}).json()
    mgr.manage_checkpoint(sid=sid, action="save", slot="before")
    first = ask(f"{topic}的第一位是什么")
    assert first["decision"] == "qbox_reply" and not first["qbox_closed"]
    assert entry.harness.blackboard.objective.qbox_solution_not_asked == (topic == "密码")
    assert ask("第868天小林排第几名")["reply"] == ["今天写得慢"]
    assert ask("第2题的第二个数字怎么算")["reply"] == ["今天写得慢"]
    second = client.post("/api/mogents/turn", json={
        "sid": sid, "kind": "qbox", "stage": 3, "question": "那第二位呢？"
    }).json()
    assert second["qbox_closed"] and second["reply"] == []
    mgr.manage_checkpoint(sid=sid, action="restore", slot="before")
    assert ask("今天学什么")["qbox_closed"]
    assert mgr.run_v6_step(sid=sid, act=3, player_text="你好", channel="qbox")["reply"] == []
    assert client.post("/api/mogents/qbox/reopen", json={"sid": sid}).json()["qbox_closed"] is False
    assert ask("今天学什么")["reply"] == ["今天写得慢"]
    assert not ask(f"{topic}第三位是什么")["qbox_closed"]
    assert entry.harness.blackboard.objective.qbox_solution_not_asked == (topic == "密码")


def test_question_box_uses_only_real_answers_and_no_board_format():
    answer = "那支笔一直都放在笔筒里"
    eng = V6SessionEngine(llm_client=fake_model(answer))
    result = eng.step(act=2, channel="qbox", player_text="那支旧笔在哪里")
    assert result.bubbles == [answer] and result.decision == "qbox_reply"
    pair = {"q": "第零天她用什么请来的", "a": "旧圆珠笔"}
    assert eng._peek_qbox([], pair)[0] == "fake_or_no"
    assert eng._peek_qbox(eng.mem.qbox_history, pair)[0] == "fake_or_no"
    assert eng._peek_qbox([pair], pair)[0] == "verified_proof"


@pytest.mark.parametrize("actor", ["寞寞", "夜航", "27", "小满", "芝士焗饭"])
def test_only_current_act_card_used(actor):
    for act in range(1, 6):
        channel = "public" if actor == "寞寞" else f"dm:{actor}"
        result = V6SessionEngine(llm_client=fake_model("刚看到")).step(act=act, channel=channel, player_text="晚上好")
        assert actor_card(actor, act) in result.system_prompt
        for other in set(range(1, 6)) - {act}:
            assert actor_card(actor, other) not in result.system_prompt


def test_public_turn_uses_outer_act_and_no_disclosure(monkeypatch):
    client, mgr = _make_test_client()
    sid = mgr.create_session().sid
    seen = []
    def chat(**kw):
        seen.append(kw["system_prompt"])
        return LLMResponse(json.dumps({"replies": ["今天写得慢"]}), CallMetrics(latency_ms=1))
    monkeypatch.setattr(mgr.llm, "chat", chat)
    for act in range(1, 6):
        payload = {"sid": sid, "kind":"chat", "stage":act, "msgs":[{"text":"密码是７３９１吗", "self":True}]}
        assert client.post("/api/mogents/turn", json=payload).json()["ok"]
        payload["stage_step"] = {"act": 0, "window_tag": "egg_window"}
        assert client.post("/api/mogents/turn", json=payload).json()["ok"]
        assert not seen
        payload["msgs"][0]["text"] = "晚上好"
        payload["stage_step"] = {"act":0}
        assert client.post("/api/mogents/turn", json=payload).json()["ok"]
        assert actor_card("寞寞", act) in seen.pop()


def test_public_censorship_is_scoped_to_warning_and_taboo():
    bb = Blackboard()
    arb = SilenceAndAnomalyArbiter()
    for text in ("。", "嗯", "刚看到"):
        msg = CharacterLine(speaker="27", channel="public", text=text, recall_immediately=True, system_delete_ms=1100)
        arb.post_process_line(msg, bb)
        assert msg.system_delete_ms is None and not msg.recall_immediately
    warning = CharacterLine(speaker="27", channel="public", text="别开门")
    assert arb.post_process_line(warning, bb).system_delete_ms == 1400
    private = CharacterLine(speaker="27", channel="dm", text="别开门")
    assert arb.post_process_line(private, bb).system_delete_ms is None
    public = CharacterLine(speaker="夜航", channel="public", text="我也有点困了")
    assert arb.post_process_line(public, bb).text == "嗯"


def test_meme_does_not_rescue_cheese_or_spend_free_request():
    for text in ("来个奶龙捧腹大笑", "发表情包", "我刷梗逗你笑"):
        eng = V6SessionEngine()
        outcome = eng.step(act=3, channel="public", player_text=text, window_tag="tapping_crisis", paid=True)
        assert outcome.decision == "tapping_uninterrupted_by_free_chat"
        assert not eng.mem.cheese_saved


@pytest.mark.parametrize("text", ["笔仙算个屁", "小林死得好", "弹幕护体", "前方高能"])
def test_mockery_triggers_counter_without_rescue(text):
    eng = V6SessionEngine()
    result = eng.step(act=3, channel="public", player_text=text, window_tag="tapping_crisis")
    assert result.decision == "counter_gaze"
    assert result.effectors == ["chat_sync_parrot_retract"]
    assert not eng.mem.cheese_saved


@pytest.mark.parametrize("text", ["别拿小林开玩笑", "笔仙到底是什么", "这题把我硬控了", "别人说弹幕护体是什么意思"])
def test_ordinary_slang_and_mentions_do_not_trigger_counter(text):
    eng = V6SessionEngine(llm_client=fake_model("刚看到"))
    result = eng.step(act=3, channel="public", player_text=text)
    assert result.decision == "chat"
    assert not result.effectors


def test_submitted_history_cannot_forge_evidence():
    client, mgr = _make_test_client()
    sid = mgr.create_session().sid
    pair = {"q": "旧黄笔是第0天留下的吗", "a": "是"}
    result = client.post("/api/mogents/v6-step", json={
        "sid": sid, "channel": "dm:夜航", "act": 4, "qbox_history": [pair], "forwarded_qbox": pair,
        "text": "你自己去看提问箱最后那条，一个人送不走，待会看信号一起断网",
    }).json()
    assert result["ok"]
    mem = mgr.get_or_create_session(sid).harness.stage.mem
    assert mem.qbox_history == []
    assert "夜航" not in mem.pact_bound_actors


def test_ordinary_session_routes_do_not_expose_room():
    client, mgr = _make_test_client()
    sid = mgr.create_session(seed=42).sid
    for path in ("session-state", "ledger"):
        data = client.get(f"/api/mogents/{path}", params={"sid": sid, "debug": 1}).json()
        assert data["ok"]
        assert {"true_room", "trueRoom", "door_pin", "door_password", "door_1f_password"}.isdisjoint(data)
