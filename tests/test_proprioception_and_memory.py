"""Unit tests for closed-loop proprioception, 5-layer session memory, cross-reload déjà-vu, and Monet envelope guardrails."""
from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient
import pytest

from mogents import (
    MogentsSessionManager,
    MonetAgentExecutor,
    ProprioceptiveFrame,
    ProprioceptiveLedger,
    ProprioceptiveModulator,
    UnregisteredMonetContractError,
    get_monet_motion,
    get_monet_visage,
)
from mogents.llm_client import CallMetrics, LLMResponse
from mogents.monet_contract import get_monet_choice_plan
from mogents.server import create_app


class _CapturingStubLLM:
    """Deterministic stub capturing system & user prompts sent to each actor for verification."""

    def __init__(self) -> None:
        self.actor_calls: list[dict[str, str]] = []

    def chat_structured(self, schema_cls: type[Any], **kwargs: Any) -> tuple[Any, CallMetrics]:
        metrics = CallMetrics(latency_ms=3.5, prompt_tokens=70, completion_tokens=20)
        name = schema_cls.__name__
        sys_p = str(kwargs.get("system_prompt", ""))
        usr_p = str(kwargs.get("user_prompt", ""))
        if name == "_NodeChoicePick":
            return schema_cls(
                choice_id="act0.trust.manual_study_chat",
                confidence=0.95,
                detected_player_fact="今晚刷数一真题",
            ), metrics
        if name == "_ActorRealizationOut":
            self.actor_calls.append({"system_prompt": sys_p, "user_prompt": usr_p})
            if "【角色：芝士焗饭】" in sys_p:
                if "敲门声突然彻底停了" in sys_p:
                    return schema_cls(replies=["卧槽 门外真没声了"]), metrics
                return schema_cls(replies=["她一直低头写题呢 别瞎说w"]), metrics
            if "【角色：小满】" in sys_p:
                return schema_cls(replies=["我这边看她正常写字呢 别乱刷？"]), metrics
            if "【角色：27】" in sys_p:
                return schema_cls(replies=["椅子后面那道影子你也看见了。"]), metrics
            if ("跨读档肌肉残响" in sys_p or "隐约记得刚才做过的动作" in sys_p):
                return schema_cls(replies=["咦 这动作没练过怎么手自己会"]), metrics
            if "体感记忆·反向审视" in sys_p:
                return schema_cls(replies=["第三遍了 你一直试我想看什么"]), metrics
            if "体感习惯化记忆" in sys_p:
                return schema_cls(replies=["刚不才给你比过一遍吗 怎么还要看"]), metrics
            if "跨空间叩指打断" in sys_p:
                return schema_cls(replies=["前面刚比过的花手 这会儿拿来叫停我的手呀"]), metrics
            if "反机械记忆" in sys_p:
                return schema_cls(replies=["刚被你说完我就没碰那杯子了 搁边上呢"]), metrics
            if "反机械掩饰" in sys_p:
                return schema_cls(replies=["写题走神顺手端了一下 早凉了放边上吧"]), metrics
            if "中断动作体感" in sys_p:
                return schema_cls(replies=["刚想翻页看你发弹幕就停手了"]), metrics
            if "身心剥离体感" in sys_p:
                return schema_cls(replies=["第17题写太熟手自己记得怎么划 不用低头看"]), metrics
            return schema_cls(replies=["数一今晚刷哪套 我在算第17题"]), metrics
        return schema_cls(), metrics

    def chat(self, **kwargs: Any) -> LLMResponse:
        return LLMResponse(content='{"reply": "数学 第3套"}', metrics=CallMetrics(latency_ms=2.0))


def test_fail_fast_envelope_verification_rejects_unregistered_and_out_of_bounds_drift() -> None:
    with pytest.raises(UnregisteredMonetContractError):
        get_monet_motion("M999_FAKE")

    with pytest.raises(UnregisteredMonetContractError):
        get_monet_visage("fake_visage_id")

    plan = get_monet_choice_plan("act0.trust.manual_study_chat")
    env = plan["embodied_action"]["envelope"]

    # 1. Motion outside branch homotopic_motions fails immediately
    with pytest.raises(UnregisteredMonetContractError):
        ProprioceptiveModulator._verify_in_envelope("C08", "daily_focus", env, is_player_override=False)

    # 2. Pre-gate anomaly visage on max_eye_state='gaze' fails immediately
    custom_env = dict(env)
    custom_env["allowed_visages"] = ["daily_focus", "smile_eye_desync"]
    with pytest.raises(UnregisteredMonetContractError):
        ProprioceptiveModulator._verify_in_envelope("B12", "smile_eye_desync", custom_env, is_player_override=False)

    # 3. Player action override on locked envelope fails immediately
    locked_plan = get_monet_choice_plan("act1.pen.drag_return_to_palms")
    locked_env = locked_plan["embodied_action"]["envelope"]
    with pytest.raises(UnregisteredMonetContractError):
        ProprioceptiveModulator._verify_in_envelope("M04", "warm_welcome", locked_env, is_player_override=True)


def test_habituation_ladder_and_pre_gate_eye_ceiling_on_repeated_dance() -> None:
    stub = _CapturingStubLLM()
    executor = MonetAgentExecutor(stub, enable_live_probe=False)  # type: ignore[arg-type]
    ledger = ProprioceptiveLedger()

    # Turn 1: 1st request for M04 (`摇花手`) in Act 1 -> learns from monitor first
    t1 = executor.execute_node_plan(
        "act1.action.complex_dance_monitor_learn",
        player_text="快给我摇个花手",
        ledger=ledger,
    )
    assert t1.motion_code == "M04"
    assert t1.motions_v2_plan["requested_action"]["learn_first"] is True
    assert not t1.motions_v2_plan.get("skip_monitor_learn")
    assert t1.motions_v2_plan["eye_state"] in ("daily", "gaze")

    # Turn 2: 2nd request for M04 -> skips monitor learn, faster dynamics
    t2 = executor.execute_node_plan(
        "act1.action.complex_dance_monitor_learn",
        player_text="再摇一次花手看看",
        ledger=ledger,
    )
    assert t2.adaptation_tag == "habituation_skip_learn"
    assert t2.motions_v2_plan["skip_monitor_learn"] is True
    assert t2.motions_v2_plan["requested_action"]["learn_first"] is False
    assert t2.motions_v2_plan["dynamics"]["speed"] > 1.1
    assert "刚不才给你比过一遍吗" in t2.lines[0].text

    # Turn 3: 3rd request for M04 in Act 1 -> half-amplitude counter-gaze, STILL strictly <= 'gaze' (never pre-gate anomaly!)
    t3 = executor.execute_node_plan(
        "act1.action.complex_dance_monitor_learn",
        player_text="继续摇花手别停",
        ledger=ledger,
    )
    assert t3.adaptation_tag == "habituation_counter_gaze"
    assert t3.motions_v2_plan["dynamics"]["intensity"] <= 0.6
    assert t3.motions_v2_plan["dynamics"]["elbowBias"] == "tucked"
    assert t3.motions_v2_plan["eye_state"] == "gaze"


def test_caught_cold_cocoa_memory_and_interrupted_clip_awareness() -> None:
    stub = _CapturingStubLLM()
    executor = MonetAgentExecutor(stub, enable_live_probe=False)  # type: ignore[arg-type]
    ledger = ProprioceptiveLedger()

    # 1st cold cocoa callout -> masks with homotopic desk tidy, suppresses 'drink' idle group, stops steam
    c1 = executor.execute_node_plan(
        "act0.trust.manual_study_chat",
        player_text="那杯可可早凉了吧你怎么每过十秒还端起来吹气",
        proprioception=ProprioceptiveFrame(cocoa_cold=True, recent_idle_clips=["sip_cocoa_cup_both_hands"]),
        ledger=ledger,
    )
    assert c1.adaptation_tag == "masking_drink_loop"
    assert "drink" in c1.motions_v2_plan["exclude_idle_groups"]
    assert any(e["effector_id"] == "cocoa_steam_stop" for e in c1.scheduled_effectors)
    assert "早凉了" in c1.lines[0].text

    # 2nd cold cocoa callout -> remembers she ALREADY put the cup aside!
    c2 = executor.execute_node_plan(
        "act0.trust.manual_study_chat",
        player_text="你是不是又要端那个凉杯子喝水",
        proprioception=ProprioceptiveFrame(cocoa_cold=True),
        ledger=ledger,
    )
    assert c2.adaptation_tag == "masking_drink_loop_repeat"
    assert "没碰那杯子了" in c2.lines[0].text
    assert "drink" in c2.motions_v2_plan["exclude_idle_groups"]

    # Interrupted clip awareness -> never parrots unrelated weather seed_line
    c3 = executor.execute_node_plan(
        "act0.trust.manual_study_chat",
        player_text="你刚翻页的手怎么翻到一半缩回去了",
        proprioception=ProprioceptiveFrame(interrupted_clip="page_turn", interrupted_at_u=0.45),
        ledger=ledger,
    )
    assert c3.adaptation_tag == "masking_interrupted_clip"
    assert "翻页" in c3.lines[0].text


def test_act3_tapping_rescue_body_speech_and_cheese_dm_causal_alignment() -> None:
    stub = _CapturingStubLLM()
    executor = MonetAgentExecutor(stub, enable_live_probe=False)  # type: ignore[arg-type]
    ledger = ProprioceptiveLedger()

    # Teach M04 in Act 1 first
    executor.execute_node_plan("act1.action.complex_dance_monitor_learn", player_text="摇个花手", ledger=ledger)

    # In Act 3, player rescues Cheese by ordering `摇花手` on `act3_tapping_rescue`!
    rescue = executor.execute_node_plan(
        "act3.tap.public_hand_action_rescue",
        player_text="寞寞快给我摇个花手！",
        proprioception=ProprioceptiveFrame(active_clip="tap_fingers_desk_2tier", tapping_linked_target="芝士焗饭"),
        ledger=ledger,
    )
    assert rescue.adaptation_tag == "tapping_rescue_hand_diverted"
    assert rescue.motion_code == "M04"
    assert rescue.motions_v2_plan["skip_monitor_learn"] is True

    momo_ln = next(l for l in rescue.lines if l.speaker == "寞寞")
    cheese_ln = next(l for l in rescue.lines if l.speaker == "芝士焗饭")
    assert "花手" in momo_ln.text
    assert cheese_ln.channel == "dm"
    assert "门外真没声了" in cheese_ln.text


def test_five_layer_session_memory_channel_isolation_and_cross_reload_deja_vu() -> None:
    stub = _CapturingStubLLM()
    mgr = MogentsSessionManager(llm=stub, enable_live_probe=False)  # type: ignore[arg-type]
    client = TestClient(create_app(mgr))

    sid = client.post("/api/mogents/session", json={"seed": 1030}).json()["sid"]

    # Save checkpoint at start of Act 1
    client.post("/api/mogents/checkpoint", json={"sid": sid, "action": "save", "slot": "act1_start"})

    # Share personal fact & teach M04 (`摇花手`), plus exchange private DM with 27
    cls_r = client.post(
        "/api/mogents/classify-choice",
        json={"sid": sid, "node_id": "act0_four_trusts", "text": "我今晚刷数一真题陪你写吧"},
    ).json()
    assert cls_r["detected_player_fact"] == "今晚刷数一真题"

    client.post(
        "/api/mogents/execute-node",
        json={"sid": sid, "choice_id": "act1.action.complex_dance_monitor_learn", "text": "摇个花手"},
    )
    client.post(
        "/api/mogents/execute-node",
        json={"sid": sid, "choice_id": "act2.vod868.pause_catch_shadow_and_tell_27", "text": "27你刚看到的椅子后面是什么"},
    )

    entry = mgr.get_or_create_session(sid)
    # Verify channel-isolated dialogue memory: Cheese NEVER sees 27's DM!
    cheese_mem = entry.proprio_ledger.epistemic_dialogue_for("芝士焗饭")
    mem_27 = entry.proprio_ledger.epistemic_dialogue_for("27")
    assert any("[私聊]" in x for x in mem_27)
    assert not any("椅子后面" in x for x in cheese_mem)
    assert "今晚刷数一真题" in entry.proprio_ledger.player_facts

    # Reload checkpoint `act1_start`!
    rest = client.post("/api/mogents/checkpoint", json={"sid": sid, "action": "restore", "slot": "act1_start"}).json()
    assert rest["reload_count"] == 1
    assert "M04" in rest["deja_vu_actions"]
    assert entry.proprio_ledger.performed_actions_count.get("M04", 0) == 0
    assert "今晚刷数一真题" in entry.proprio_ledger.deja_vu_facts

    # Now re-request `摇花手` after reload -> triggers cross-reload uncanny motor residue!
    after_reload = client.post(
        "/api/mogents/execute-node",
        json={"sid": sid, "choice_id": "act1.action.complex_dance_monitor_learn", "text": "摇个花手"},
    ).json()
    assert after_reload["adaptation_tag"] == "deja_vu_motor_residue"
    assert after_reload["motions_v2_plan"]["skip_monitor_learn"] is True
    assert "没练过怎么手自己会" in after_reload["lines"][0]["text"]


def test_locked_story_beat_cannot_be_overridden_by_player_action_demand() -> None:
    stub = _CapturingStubLLM()
    executor = MonetAgentExecutor(stub, enable_live_probe=False)  # type: ignore[arg-type]

    # On locked `act1.pen.drag_return_to_palms` (mandatory A02), demanding `摇花手` must NOT override A02 with M04!
    locked_turn = executor.execute_node_plan(
        "act1.pen.drag_return_to_palms",
        player_text="别管笔了快站起来给我摇个花手",
    )
    assert locked_turn.motion_code == "A02"
    assert locked_turn.motions_v2_plan["requested_action"]["code"] == "A02"
