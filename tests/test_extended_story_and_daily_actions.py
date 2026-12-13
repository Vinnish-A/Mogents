"""Verification of extended Pen-Holder (A01-A08), Cute Daily (B01-B12), and Horror Storyline (C01-C14) actions & MotionBridge v2 parity."""
from __future__ import annotations

import pytest

from mogents.bridge import MogentsSessionManager
from mogents.linter import ChineseSurfaceLinter
from mogents.schemas import EmbodiedIntent
from mogents.systems.action_requests import (
    ACTION_CATALOG_84,
    CUTE_DAILY_ACTION_SPECS,
    EXTENDED_ACTION_CATALOG,
    HORROR_STORYLINE_ACTION_SPECS,
    PEN_HOLDER_ACTION_SPECS,
    REQUESTED_ACTIONS_BY_ID,
    match_player_action_request,
)
from mogents.systems.motion_bridge import GESTURE_TO_CLIP, MotionBridge
from tests.test_server_and_bridge import _FakeLLMClient


def test_extended_catalog_counts_codes_and_chinese_linter() -> None:
    assert len(ACTION_CATALOG_84) == 108
    assert [s.code for s in PEN_HOLDER_ACTION_SPECS] == [f"A{i:02d}" for i in range(1, 9)]
    assert [s.code for s in CUTE_DAILY_ACTION_SPECS] == [f"B{i:02d}" for i in range(1, 13)]
    assert [s.code for s in HORROR_STORYLINE_ACTION_SPECS] == [f"C{i:02d}" for i in range(1, 15)]
    assert len(EXTENDED_ACTION_CATALOG) == 142

    linter = ChineseSurfaceLinter()
    for spec in PEN_HOLDER_ACTION_SPECS + CUTE_DAILY_ACTION_SPECS + HORROR_STORYLINE_ACTION_SPECS:
        assert spec.clip_name, f"{spec.code} missing clip_name"
        assert REQUESTED_ACTIONS_BY_ID[spec.code] == spec
        assert REQUESTED_ACTIONS_BY_ID[spec.plan_id] == spec
        assert REQUESTED_ACTIONS_BY_ID[spec.clip_name] == spec
        for txt in (spec.normal_reply, spec.anomaly_reply):
            assert "，" not in txt and "。" not in txt and "～" not in txt
            diag = linter.clean_line(txt, actor_name="寞寞")
            assert not diag.hard_rejected, f"{spec.code} rejected by linter: {txt} ({diag.violations})"
            assert diag.cleaned == txt, f"{spec.code} modified by linter: {txt!r} -> {diag.cleaned!r}"


@pytest.mark.parametrize(
    "code",
    [f"A{i:02d}" for i in range(1, 9)]
    + [f"B{i:02d}" for i in range(1, 13)]
    + [f"C{i:02d}" for i in range(1, 15)],
)
def test_every_extended_a_b_c_action_matches_and_compiles_v2_plan(code: str) -> None:
    spec = REQUESTED_ACTIONS_BY_ID[code]
    phrase = spec.strong_phrases[0]

    mgr = MogentsSessionManager(llm=_FakeLLMClient(), enable_live_probe=False)  # type: ignore[arg-type]
    entry = mgr.create_session(seed=1031)
    res = mgr.run_turn(sid=entry.sid, player_text=f"主播{phrase}", stage=1)
    assert res["ok"] is True

    v2 = res["motions_v2_plan"]
    req = v2["requested_action"]
    assert req["code"] == code
    assert req["id"] == spec.plan_id
    assert req["clip_name"] == spec.clip_name

    if spec.skill_id == "play_clip":
        assert req["args"]["clip"] == spec.clip_name

    if code in ("A07", "A08") or code.startswith("C"):
        assert req["variant"] == "anomaly"
        assert req["twisted_perfunctory"] is True
        assert v2["eye_state"] == "anomaly"
        assert v2["twisted_perfunctory"] is True
    else:
        assert req["variant"] == "normal"
        assert req["twisted_perfunctory"] is False


def test_motion_bridge_story_clip_and_twisted_perfunctory_flags() -> None:
    intent_normal = EmbodiedIntent(eye_state="daily", react="wave", face="soft_smile", gesture="hair_tuck")
    plan_normal = MotionBridge.to_motions_v2(intent_normal)
    assert plan_normal["twisted_perfunctory"] is False
    assert f"play_clip({GESTURE_TO_CLIP['hair_tuck']})" in plan_normal["steps"]

    intent_story = EmbodiedIntent(eye_state="anomaly", react="none", face="neutral_focus", uncanny="pen_stop")
    plan_story = MotionBridge.to_motions_v2(
        intent_story,
        story_clip="tap_fingers_2tier",
        preempt_reason="hand_occupying_interrupt",
    )
    assert plan_story["eye_state"] == "anomaly"
    assert plan_story["twisted_perfunctory"] is True
    assert "play_clip(tap_fingers_desk_2tier)" in plan_story["steps"]
    assert plan_story["trigger_signal"]["signal"] == "hand_occupying_interrupt"

    explicit = match_player_action_request("", explicit_id="hold_hands_out_wait_and_catch")
    assert explicit is not None
    assert explicit.spec.code == "A02"
