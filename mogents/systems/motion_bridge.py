"""Dual-Protocol Embodied Motion Bridge (`Momo v5 vocab` <-> `Motions v2 Parallel Breakdown DSL`).

Allows Mogents to drive Momo's legacy `vocab.json` fields while simultaneously compiling continuous
`flow` step plans, `triggerSignal` preemptions, all 84 verified `requested_action` plans (`M01`–`M84`),
and dynamic small-model 5-channel parallel `decomposed_action` plans for Motions (`mogents-bridge.js`).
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
    "none": "ignore",
}

GESTURE_TO_CLIP: dict[str, str] = {
    "sip_cup": "sip_cocoa",
    "point_monitor": "volume_reach",
    "pen_to_chin": "write_listen_briefly",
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
        curtain_anomaly_level: int = 0,
        requested_action: dict[str, Any] | None = None,
        decomposed_action: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Compiles a Motions `version: 2` plan supporting catalog `requested_action` & small-model `decomposed_action`."""
        steps: list[str] = []

        # Micro-desync horror effect: pen freezes while eyes lock onto camera first
        if intent.uncanny in ("pen_stop", "stare") or intent.desync_pause_ms > 0:
            pause_s = round(max(0.25, intent.desync_pause_ms / 1000.0), 2)
            steps.append(f"horror_state(freeze_pen, {pause_s})")

        if curtain_anomaly_level > 0:
            steps.append(f"curtain_anomaly(layer_{min(3, curtain_anomaly_level)})")

        if tip_pen_holder:
            steps.append("play_clip(tease_tip_pen_holder)")
        elif intent.react != "none":
            mood = REACT_TO_MOTIONS_DANMAKU_MOOD.get(intent.react, "calm")
            steps.append(f"react_danmaku({mood})")

        if intent.gesture and intent.gesture in GESTURE_TO_CLIP:
            steps.append(f"play_clip({GESTURE_TO_CLIP[intent.gesture]})")

        steps.append("resume_activity")
        steps.append("write(0.8)")

        has_special_action = bool(requested_action or decomposed_action)
        leaves_chair = bool(
            (requested_action and requested_action.get("leave_chair"))
            or (decomposed_action and decomposed_action.get("leave_chair", True))
        )
        fixture = "study_room" if leaves_chair else "desk_stream"
        plan: dict[str, Any] = {
            "version": 2,
            "fixture": fixture,
            "flow": not has_special_action,
            "overlap": 0.22,
            "eye_state": intent.eye_state,
            "face": {"preset": intent.face, "weight": intent.face_weight},
            "desync_pause_ms": intent.desync_pause_ms,
            "steps": steps,
        }
        if requested_action:
            plan["requested_action"] = dict(requested_action)
        if decomposed_action:
            plan["decomposed_action"] = dict(decomposed_action)
        if preempt_reason:
            plan["trigger_signal"] = {
                "signal": preempt_reason,
                "bridge": "c1_quintic_hermite",
            }
        return plan
