"""Dual-Protocol Embodied Motion Bridge (`Momo v5 vocab` <-> `Motions v2 Parallel Breakdown DSL`).

Allows Mogents to drive Momo's legacy `vocab.json` fields while simultaneously compiling continuous
`flow` step plans, `triggerSignal` preemptions, all 109 verified `requested_action` plans (`M01`–`M109`),
all physical pen-holder / aloof-cute daily / Act 1–5 horror storyline plans (`A01`–`A08`, `B01`–`B12`, `C01`–`C14`, `D01`–`D10`),
dynamic small-model 5-channel parallel `decomposed_action` plans, and closed-loop proprioceptive `dynamics`,
`skip_monitor_learn`, and `exclude_idle_groups` directives for Motions (`mogents-bridge.js`).
"""
from __future__ import annotations

from typing import Any

from ..schemas import EmbodiedIntent

REACT_TO_MOTIONS_DANMAKU_MOOD: dict[str, str] = {
    "smile": "warm",
    "warm_smile": "warm",
    "shy": "shy",
    "laugh": "amused",
    "giggle": "amused",
    "tilt": "curious",
    "think": "focus",
    "concerned": "concerned",
    "surprised": "startle",
    "nod": "calm",
    "wave": "warm",
    "none": "ignore",
}

GESTURE_TO_CLIP: dict[str, str] = {
    "sip_cup": "sip_cocoa_cup_both_hands",
    "point_monitor": "volume_reach",
    "pen_to_chin": "chin_rest_lip_tap_ponder",
    "wave_small": "welcome_pause_tuck_wave",
    "hair_tuck": "tuck_hair_pearl_pin",
    "rub_eyes": "stifle_yawn_pat_cheeks",
    "nod_double": "danmaku_glance_shy_nod",
    "stretch": "wrist_roll_relief_sigh",
    # Direct physical pen-holder & storyline clip aliases
    "knock_pen_holder": "act1_return_knock_holder_spill",
    "hold_hands_wait_pen": "hold_hands_out_wait_and_catch",
    "pickup_pens_one_by_one": "upright_holder_pick_one_by_one",
    "uncaught_pen_fade": "uncaught_pen_fade_to_blackout",
    "startle_knock_holder": "startle_knock_holder_scramble",
    "tease_tip_holder": "tease_tip_pen_holder",
    "cold_snatch_pen": "reconnect_cold_snatch_insert",
    "provoke_fake_drop_pen": "provoke_fake_drop_pen_refuse",
    "tap_fingers_2tier": "tap_fingers_desk_2tier",
    "rooster_jolt": "rooster_jolt_locked_iris",
    "neck_snap_write": "neck_snap_hand_keeps_writing",
    "push_tablemate_cup": "tablemate_closeup_push_cup2",
    "day1031_freeze_stare": "day1031_hard_freeze_12s_stare",
    # Narrative branch & Ib fourth-wall suite (D01-D10 + D09b)
    "taunt_lonely_chuckle": "taunt_lonely_chuckle",
    "smirk_freeze_iris_lock": "smirk_freeze_iris_lock",
    "patronizing_retrieve_pen": "patronizing_retrieve_pen",
    "qbox_casual_brush_off": "qbox_casual_brush_off",
    "qbox_boundary_lean_bite": "qbox_boundary_lean_bite",
    "vod_dm_intercept_erase": "vod_dm_intercept_erase",
    "soft_call_out_regular": "soft_call_out_regular",
    "tablemate_evasion_3tier": "tablemate_evasion_3tier",
    "ib_blackout_crawl_demand_pen": "ib_blackout_crawl_demand_pen",
    "ib_crawl_lunge_snatch_blackout": "ib_crawl_lunge_snatch_blackout",
    "ib_spot_escape_brace_frame_exit": "ib_spot_escape_brace_frame_exit",
}

MOMO_STANCE_TO_CLIP: dict[str, str] = {
    "clingy_plea": "qbox_casual_brush_off",
    "contract_stillness": "stance_contract_stillness",
    "alien_curiosity": "stance_alien_curiosity_tilt",
    "shell_rejection": "stance_shell_rejection_glitch",
}


class MotionBridge:
    """Compiles abstract `EmbodiedIntent` into both legacy Momo v5 fields and Motions v2 continuous/parallel DSL."""

    @staticmethod
    def to_momo_legacy(intent: EmbodiedIntent) -> dict[str, Any]:
        """Exact payload shape consumed by `Momo/v5/server/schemas.py` (`Beat` / `Say`)."""
        return {
            "react": intent.react,
            "expression": {
                "name": intent.face,
                "weight": intent.face_weight,
            },
            "gesture": intent.gesture,
            "uncanny": intent.uncanny,
        }

    @staticmethod
    def to_motions_v2(
        intent: EmbodiedIntent,
        *,
        preempt_reason: str | None = None,
        tip_pen_holder: bool = False,
        story_clip: str | None = None,
        curtain_anomaly_level: int = 0,
        requested_action: dict[str, Any] | None = None,
        decomposed_action: dict[str, Any] | None = None,
        momo_stance: str | None = None,
        dynamics: dict[str, Any] | None = None,
        skip_monitor_learn: bool = False,
        exclude_idle_groups: list[str] | None = None,
    ) -> dict[str, Any]:
        """Compiles a Motions `version: 2` plan supporting catalog `requested_action`, `decomposed_action`, and proprioceptive modulation."""
        steps: list[str] = []

        # Micro-desync horror effect: pen freezes while eyes lock onto camera first
        if intent.uncanny in ("pen_stop", "stare") or intent.desync_pause_ms > 0:
            pause_s = round(max(0.25, intent.desync_pause_ms / 1000.0), 2)
            steps.append(f"horror_state(freeze_pen, {pause_s})")

        if curtain_anomaly_level > 0:
            steps.append(f"curtain_anomaly(layer_{min(3, curtain_anomaly_level)})")

        if story_clip:
            resolved_clip = GESTURE_TO_CLIP.get(story_clip, story_clip)
            steps.append(f"play_clip({resolved_clip})")
        elif momo_stance and momo_stance in MOMO_STANCE_TO_CLIP and momo_stance != "clingy_plea":
            steps.append(f"play_clip({MOMO_STANCE_TO_CLIP[momo_stance]})")
        elif tip_pen_holder:
            steps.append("play_clip(tease_tip_pen_holder)")
        elif intent.react != "none":
            mood = REACT_TO_MOTIONS_DANMAKU_MOOD.get(intent.react, "calm")
            steps.append(f"react_danmaku({mood})")

        if not story_clip and intent.gesture and intent.gesture in GESTURE_TO_CLIP:
            steps.append(f"play_clip({GESTURE_TO_CLIP[intent.gesture]})")

        steps.append("resume_activity")
        steps.append("write(0.8)")

        has_special_action = bool(requested_action or decomposed_action)
        leaves_chair = bool(
            (requested_action and requested_action.get("leave_chair"))
            or (decomposed_action and decomposed_action.get("leave_chair", True))
        )
        is_anomaly = bool(
            intent.eye_state == "anomaly"
            or (requested_action and requested_action.get("variant") == "anomaly")
            or (decomposed_action and decomposed_action.get("variant") == "anomaly")
        )
        eff_skip_learn = bool(
            skip_monitor_learn
            or (requested_action and requested_action.get("skip_monitor_learn"))
            or (decomposed_action and decomposed_action.get("skip_monitor_learn"))
        )
        fixture = "study_room" if leaves_chair else "desk_stream"
        plan: dict[str, Any] = {
            "version": 2,
            "fixture": fixture,
            "flow": not has_special_action,
            "overlap": 0.22,
            "eye_state": "anomaly" if is_anomaly else intent.eye_state,
            "face": {"preset": intent.face, "weight": intent.face_weight},
            "desync_pause_ms": intent.desync_pause_ms,
            "twisted_perfunctory": is_anomaly,
            "steps": steps,
        }
        if dynamics:
            plan["dynamics"] = dict(dynamics)
        if eff_skip_learn:
            plan["skip_monitor_learn"] = True
        if exclude_idle_groups:
            plan["exclude_idle_groups"] = list(exclude_idle_groups)

        if requested_action:
            req_copy = dict(requested_action)
            if is_anomaly:
                req_copy.setdefault("twisted_perfunctory", True)
            if eff_skip_learn:
                req_copy["skip_monitor_learn"] = True
                req_copy["learn_first"] = False
            plan["requested_action"] = req_copy
        if decomposed_action:
            dec_copy = dict(decomposed_action)
            if is_anomaly:
                dec_copy.setdefault("twisted_perfunctory", True)
            if eff_skip_learn:
                dec_copy["skip_monitor_learn"] = True
                dec_copy["learn_first"] = False
            plan["decomposed_action"] = dec_copy
        if preempt_reason:
            plan["trigger_signal"] = {
                "signal": preempt_reason,
                "bridge": "c1_quintic_hermite",
            }
        return plan
