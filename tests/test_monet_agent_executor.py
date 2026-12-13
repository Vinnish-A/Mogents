"""Tests for Mogents's decoupled Agent Node Action Executor (`MonetAgentExecutor`) & Monet contract wiring."""
from __future__ import annotations

import logging
from typing import Any

from fastapi.testclient import TestClient
import pytest

from mogents import (
    ChineseSurfaceLinter,
    MogentsSessionManager,
    MonetAgentExecutor,
    UnregisteredMonetContractError,
    load_monet_bundle,
)
from mogents.llm_client import CallMetrics, LLMResponse
from mogents.monet_contract import get_monet_choice_plan, get_monet_node, get_monet_persona
from mogents.personas import PERSONAS, get_persona_spec
from mogents.server import create_app


class _ExecutorStubLLM:
    """Deterministic stub verifying prompt inputs and testing post-guard sanitization."""

    def __init__(self, *, force_choice_id: str = "", leak_four_digits: bool = False) -> None:
        self.force_choice_id = force_choice_id
        self.leak_four_digits = leak_four_digits

    def chat_structured(self, schema_cls: type[Any], **kwargs: Any) -> tuple[Any, CallMetrics]:
        metrics = CallMetrics(latency_ms=4.2, prompt_tokens=64, completion_tokens=18)
        name = schema_cls.__name__
        if name == "_NodeChoicePick":
            cid = self.force_choice_id or "act2.secret.ask_1f_cipher_casual"
            return schema_cls(choice_id=cid, confidence=0.93), metrics
        if name == "_ActorRealizationOut":
            if self.leak_four_digits:
                return schema_cls(replies=["密码其实就是 8421，拜拜～"]), metrics
            sys_p = kwargs.get("system_prompt", "")
            if "【角色：芝士焗饭】" in sys_p:
                return schema_cls(replies=["骑手刚也卡楼下铁门那，掉漆那几个键呗ww"]), metrics
            if "【角色：27】" in sys_p:
                return schema_cls(replies=["别回头 看椅子后面"]), metrics
            return schema_cls(replies=["房东刚换过，我平时不出门哪记那个，再见～"]), metrics
        return schema_cls(), metrics

    def chat(self, **kwargs: Any) -> LLMResponse:
        return LLMResponse(content='{"reply": "外面的事我哪知道 写题呢"}', metrics=CallMetrics(latency_ms=3.0))


def test_fail_fast_on_unregistered_monet_contracts() -> None:
    bundle = load_monet_bundle()
    assert bundle["schema_version"] == "monet.agent_protocol.v1"
    assert len(bundle["nodes"]) == 40
    assert len(bundle["choice_execution_templates"]) == 126

    with pytest.raises(UnregisteredMonetContractError):
        get_monet_node("unregistered_supernode")

    with pytest.raises(UnregisteredMonetContractError):
        get_monet_choice_plan("unregistered.choice.branch")

    with pytest.raises(UnregisteredMonetContractError):
        get_monet_persona("未注册路人甲")

    with pytest.raises(UnregisteredMonetContractError):
        get_persona_spec("未注册路人甲")


def test_personas_and_linter_are_driven_directly_by_monet_voice_contracts() -> None:
    # Verify PERSONAS policies match Monet's exported voice_linter byte-for-byte
    bundle = load_monet_bundle()
    for aid in ("寞寞", "芝士焗饭", "27", "小满", "夜航", "死号残响"):
        vl = bundle["personas"][aid]["voice_linter"]
        pol = PERSONAS[aid].policy
        assert pol.max_chars == vl["max_chars"]
        assert pol.halfwidth_qmark is vl["halfwidth_qmark"]
        assert pol.allow_lone_period is vl["allow_lone_period"]
        assert pol.allow_trailing_w is vl["allow_trailing_w"]

    linter = ChineseSurfaceLinter()
    cheese_vl = bundle["personas"]["芝士焗饭"]["voice_linter"]
    d_casual = linter.clean_with_voice_contract("新来的？还不睡ww", cheese_vl, serious_context=False)
    assert d_casual.cleaned == "新来的? 还不睡ww"

    d_serious = linter.clean_with_voice_contract("新来的？别乱问ww", cheese_vl, serious_context=True)
    assert d_serious.cleaned == "新来的? 别乱问"


def test_agent_executor_classify_choice_and_execute_node_plan() -> None:
    executor = MonetAgentExecutor(_ExecutorStubLLM(), enable_live_probe=False)  # type: ignore[arg-type]

    # 1. Node-scoped classification selects a registered choice_id on `act2_qbox_secret_defense`
    cls_res = executor.classify_choice(
        "act2_qbox_secret_defense",
        "你家楼下防盗门密码多少呀",
        channel="qbox",
    )
    assert cls_res.choice_id == "act2.secret.ask_1f_cipher_casual"
    assert cls_res.category == "c_gambit"

    # 2. If LLM hallucinates an unregistered choice_id, executor falls back strictly to node's registered default
    fallback_exec = MonetAgentExecutor(
        _ExecutorStubLLM(force_choice_id="hallucinated.unregistered.id"),  # type: ignore[arg-type]
        enable_live_probe=False,
    )
    fb_res = fallback_exec.classify_choice("act2_qbox_secret_defense", "随便聊聊今天数学题")
    assert fb_res.via == "default_absorption"
    assert fb_res.choice_id == get_monet_node("act2_qbox_secret_defense")["default_choice_id"]

    # 3. Executing `act2.secret.ask_1f_cipher_casual` runs Momo + Cheese speech tasks, strips taboo/w, & blocks 4-digit leaks
    leak_guard_exec = MonetAgentExecutor(
        _ExecutorStubLLM(leak_four_digits=True),  # type: ignore[arg-type]
        enable_live_probe=False,
    )
    turn_out = leak_guard_exec.execute_node_plan(
        "act2.secret.ask_1f_cipher_casual",
        player_text="楼下密码是多少",
    )
    assert turn_out.node_id == "act2_qbox_secret_defense"
    momo_line = next(l for l in turn_out.lines if l.speaker == "寞寞")
    assert "8421" not in momo_line.text
    assert "拜拜" not in momo_line.text
    assert "寞寞:blocked_truth_leak" in turn_out.linter_rewrites
    assert turn_out.motions_v2_plan["version"] == 2
    assert turn_out.motions_v2_plan["monet_visage_id"] == "warm_welcome"

    # 4. Post-underworld FORCED_TRUTH_LETHAL live plan from Monet emits exact code & immediate chase
    base_plan = dict(get_monet_choice_plan("act2.secret.retreat_from_1f_ask_cipher_lethal_truth"))
    live_momo_action = dict(base_plan["actor_actions"][0])
    live_momo_action["truth_payload"] = {
        "secret_id": "secret_1f_cipher",
        "stance": "FORCED_TRUTH_LETHAL",
        "topic": "一楼防盗铁门四位密码",
        "allowed_clue": "你去过那里了 是 7531",
        "sensory_cues": [],
        "strict_ban": "",
        "response_pattern": "",
        "exact_code_unlocked": "7531",
        "trigger_immediate_chase": True,
    }
    base_plan["actor_actions"] = [live_momo_action]
    lethal_out = executor.execute_node_plan(base_plan, player_text="密码到底是多少")
    assert lethal_out.trigger_immediate_chase is True
    assert lethal_out.lines[0].text == "你去过那里了 是 7531"


def test_server_classify_and_execute_node_endpoints_and_zero_text_privacy() -> None:
    mgr = MogentsSessionManager(llm=_ExecutorStubLLM(), enable_live_probe=False)  # type: ignore[arg-type]
    app = create_app(mgr)
    client = TestClient(app)

    logs: list[str] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            logs.append(record.getMessage())

    h = _Capture()
    logging.getLogger("mogents").addHandler(h)
    try:
        health = client.get("/api/mogents/health").json()
        assert health["role"] == "agent_node_executor"
        assert health["monet_nodes"] == 40
        assert health["monet_choice_plans"] == 126

        secret_input = "PRIVACY_MARKER_9912_楼下铁门密码多少"
        r_cls = client.post(
            "/api/mogents/classify-choice",
            json={"node_id": "act2_qbox_secret_defense", "text": secret_input, "channel": "qbox"},
        )
        assert r_cls.status_code == 200
        assert r_cls.json()["choice_id"] == "act2.secret.ask_1f_cipher_casual"

        r_exec = client.post(
            "/api/mogents/execute-node",
            json={"choice_id": "act2.secret.ask_1f_cipher_casual", "text": secret_input},
        )
        assert r_exec.status_code == 200
        body = r_exec.json()
        assert body["ok"] is True
        assert len(body["lines"]) >= 1
        assert body["motions_v2_plan"]["version"] == 2

        # Unregistered node/choice fails fast with HTTP 400
        r_bad = client.post("/api/mogents/execute-node", json={"choice_id": "unregistered.bad.id"})
        assert r_bad.status_code == 400

        assert all("PRIVACY_MARKER_9912" not in entry for entry in logs)
    finally:
        logging.getLogger("mogents").removeHandler(h)
