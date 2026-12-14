"""Verification of extended Pen-Holder (A01-A08), Cute Daily (B01-B12), Horror Storyline (C01-C14), and Narrative Branch & Ib Fourth-Wall (D01-D10 + D09b) actions & PR #20 Blackboard/QBox invariants."""
from __future__ import annotations

import pytest

from mogents.blackboard import Blackboard
from mogents.bridge import MogentsSessionManager
from mogents.linter import ChineseSurfaceLinter
from mogents.schemas import EmbodiedIntent
from mogents.systems.action_requests import (
    ACTION_CATALOG_84,
    BRANCH_AND_IB_ACTION_SPECS,
    CUTE_DAILY_ACTION_SPECS,
    EXTENDED_ACTION_CATALOG,
    HORROR_STORYLINE_ACTION_SPECS,
    PEN_HOLDER_ACTION_SPECS,
    REQUESTED_ACTIONS_BY_ID,
    match_player_action_request,
)
from mogents.systems.divination import FOUR_DIGIT_RE, DivinationCompiler
from mogents.systems.motion_bridge import GESTURE_TO_CLIP, MOMO_STANCE_TO_CLIP, MotionBridge
from tests.test_server_and_bridge import _FakeLLMClient


def test_extended_catalog_counts_codes_and_chinese_linter() -> None:
    assert len(ACTION_CATALOG_84) == 109
    assert [s.code for s in PEN_HOLDER_ACTION_SPECS] == [f"A{i:02d}" for i in range(1, 9)]
    assert [s.code for s in CUTE_DAILY_ACTION_SPECS] == [f"B{i:02d}" for i in range(1, 13)]
    assert [s.code for s in HORROR_STORYLINE_ACTION_SPECS] == [f"C{i:02d}" for i in range(1, 15)]
    assert [s.code for s in BRANCH_AND_IB_ACTION_SPECS] == [
        "D01", "D02", "D03", "D04", "D05", "D06", "D07", "D08", "D09", "D09b", "D10",
    ]
    assert len(EXTENDED_ACTION_CATALOG) == 154

    linter = ChineseSurfaceLinter()
    for spec in PEN_HOLDER_ACTION_SPECS + CUTE_DAILY_ACTION_SPECS + HORROR_STORYLINE_ACTION_SPECS + BRANCH_AND_IB_ACTION_SPECS:
        assert spec.clip_name, f"{spec.code} missing clip_name"
        assert REQUESTED_ACTIONS_BY_ID[spec.code] == spec
        assert REQUESTED_ACTIONS_BY_ID[spec.plan_id] == spec
        assert REQUESTED_ACTIONS_BY_ID[spec.clip_name] == spec
        for txt in (spec.normal_reply, spec.anomaly_reply):
            assert " " not in txt and "。" not in txt and "～" not in txt
            diag = linter.clean_line(txt, actor_name="寞寞")
            assert not diag.hard_rejected, f"{spec.code} rejected by linter: {txt} ({diag.violations})"
            assert diag.cleaned == txt, f"{spec.code} modified by linter: {txt!r} -> {diag.cleaned!r}"


@pytest.mark.parametrize(
    "code",
    [f"A{i:02d}" for i in range(1, 9)]
    + [f"B{i:02d}" for i in range(1, 13)]
    + [f"C{i:02d}" for i in range(1, 15)]
    + ["D01", "D02", "D03", "D04", "D05", "D06", "D07", "D08", "D09", "D09b", "D10"],
)
def test_every_extended_a_b_c_d_action_matches_and_compiles_v2_plan(code: str) -> None:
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

    is_cold = code in ("A07", "A08") or code.startswith("C") or (code.startswith("D") and code not in ("D04", "D07"))
    if is_cold:
        assert req["variant"] == "anomaly"
        assert req["twisted_perfunctory"] is True
        assert v2["eye_state"] == "anomaly"
        assert v2["twisted_perfunctory"] is True
    else:
        assert req["variant"] == "normal"
        assert req["twisted_perfunctory"] is False


def test_motion_bridge_story_clip_momo_stance_and_pr20_qbox_guard() -> None:
    intent_normal = EmbodiedIntent(eye_state="daily", react="wave", face="soft_smile", gesture="hair_tuck")
    plan_normal = MotionBridge.to_motions_v2(intent_normal)
    assert plan_normal["twisted_perfunctory"] is False
    assert f"play_clip({GESTURE_TO_CLIP['hair_tuck']})" in plan_normal["steps"]

    intent_story = EmbodiedIntent(eye_state="anomaly", react="none", face="neutral_focus", uncanny="pen_stop")
    plan_story = MotionBridge.to_motions_v2(
        intent_story,
        story_clip="ib_spot_escape_brace_frame_exit",
        preempt_reason="ib_escape_chase",
    )
    assert plan_story["eye_state"] == "anomaly"
    assert plan_story["twisted_perfunctory"] is True
    assert "play_clip(ib_spot_escape_brace_frame_exit)" in plan_story["steps"]
    assert plan_story["trigger_signal"]["signal"] == "ib_escape_chase"

    for stance, expected_clip in MOMO_STANCE_TO_CLIP.items():
        if stance == "clingy_plea":
            continue
        p_st = MotionBridge.to_motions_v2(intent_story, momo_stance=stance)
        assert f"play_clip({expected_clip})" in p_st["steps"]

    explicit = match_player_action_request("", explicit_id="hold_hands_out_wait_and_catch")
    assert explicit is not None and explicit.spec.code == "A02"

    # PR #20 Blackboard fields & QBox zero-4-digit-PIN-leak invariant (even after visited_underworld!)
    bb = Blackboard(seed=1031)
    assert bb.objective.qbox_solution_not_asked is True
    assert bb.objective.momo_stance == "clingy_plea"
    assert bb.objective.door_1f_first_try is True
    assert bb.objective.non_true_rooms_entered == 0

    bb.record_room_entered("301")
    assert bb.objective.non_true_rooms_entered == 1
    bb.record_room_entered(bb.objective.secrets.target_room)
    assert bb.objective.non_true_rooms_entered == 1

    assert bb.verify_underworld_door("0000") == "locked"
    assert bb.objective.door_1f_first_try is False

    bb.objective.visited_underworld = True
    div = DivinationCompiler(llm=_FakeLLMClient())  # type: ignore[arg-type]
    ans = div.answer("一楼铁门密码到底是多少", "door_cipher", bb)
    assert bb.objective.qbox_solution_not_asked is False
    assert bb.objective.secrets.door_password not in ans.line.text
    assert FOUR_DIGIT_RE.search(ans.line.text) is None
