"""Decompose explicit multi-part movements into independent channels."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

LowerBodyMove = Literal[
    "neutral_stand",
    "seated_keep",
    "bounce_groove",
    "wide_funk_step",
    "cross_toprock",
    "deep_dab_lunge",
    "hip_sway_8",
    "demi_pointe_bourree",
    "pirouette_360",
    "tango_corte_lunge",
    "tribhanga_dunhuang_stand",
    "butterfly_cross_tap",
    "zombie_stiff_lurch",
    "dorm_half_squat_bounce",
    "dorm_camera_turn_bounce",
    "dorm_turn_back_squat_hide",
    "takarajima_diamond_step",
    "mengnan_wide_horse_sway",
    "mengnan_tornado_spin_360",
    "fn_floss_hip_swing",
    "fn_orange_knee_twist",
    "fn_take_l_kick_hop",
    "fn_griddy_heel_tap",
    "fn_hype_shoot_hop",
    "fn_best_mates_kick_step",
    "fn_carlton_step_sway",
    "fn_squat_cossack_kick",
    "fn_tpose_rigid_stand",
    "fn_jubilation_tippy_taps",
]

TorsoCoreMove = Literal[
    "neutral_torso",
    "upright_groove",
    "body_wave_s",
    "funk_lock_freeze",
    "waack_twist",
    "dab_lean",
    "dab_lean_R",
    "swan_poise",
    "tango_arch",
    "level_shoulders_iso",
    "dunhuang_s_curve",
    "zombie_hunch",
    "dorm_forward_groove",
    "dorm_coil_dip_surge",
    "dorm_crouch_curl",
    "mengnan_belly_wave_thrust",
    "mengnan_wind_sway_torso",
    "mengnan_qinwang_sweep_twist",
    "fn_floss_counter_torso",
    "fn_orange_torso_pump",
    "fn_griddy_lean_drop",
    "fn_laugh_throw_back",
    "fn_tpose_statue_spine",
]

ArmChannelMove = Literal[
    "relaxed",
    "akimbo",
    "twirl_roll",
    "lock_elbow_up",
    "point_camera",
    "waack_whip_circle",
    "vogue_frame_top",
    "vogue_frame_chin",
    "dab_brow_guard",
    "dab_sky_shoot",
    "body_wave_trace",
    "swan_crown_high",
    "swan_wing_flutter",
    "tango_rose_arch",
    "tango_waist_wrap",
    "xinjiang_wrist_tray",
    "dunhuang_pipa_back",
    "dunhuang_pipa_pluck",
    "laser_rain_pendulum",
    "butterfly_fan_flutter",
    "zombie_thriller_claw",
    "peace_v",
    "flower_spin",
    "dorm_overhead_churn_pump",
    "dorm_chest_speedbag_drop",
    "dorm_sky_double_wave",
    "dorm_face_clap_gather",
    "dorm_laugh_high_pump",
    "dorm_laugh_waist_sweep",
    "dorm_shy_head_cover",
    "takarajima_diag_cheer_high",
    "takarajima_diag_cheer_low",
    "mengnan_belly_pump_elbows",
    "mengnan_row_chest_punch",
    "mengnan_xianren_sky_point",
    "mengnan_baboon_head_scratch",
    "mengnan_qinwang_aoe_sweep",
    "mengnan_tornado_windmill_arm",
    "mengnan_thankyou_heart",
    "fn_default_barrel_roll",
    "fn_default_cross_arms",
    "fn_floss_arm_sweep",
    "fn_orange_alternating_whip",
    "fn_take_l_forehead",
    "fn_griddy_swing_back",
    "fn_griddy_eye_goggles",
    "fn_hype_hammer_pump",
    "fn_best_mates_rainbow",
    "fn_carlton_swing",
    "fn_pony_lasso_whirl",
    "fn_pony_rein_hold",
    "fn_crown_pillow_present",
    "fn_crown_one_finger",
    "fn_laugh_point_mock",
    "fn_laugh_belly_hold",
    "fn_tpose_horizontal_arm",
    "fn_make_rain_stack",
    "fn_make_rain_flick",
    "fn_slow_clap_hand",
    "fn_tactical_salute",
    "fn_waterworks_wipe_tears",
    "fn_jubilation_sky_fists",
]

HeadGazeMove = Literal[
    "neutral_head",
    "spot_camera",
    "joy_groove_nod",
    "fierce_vogue_chin",
    "dab_tuck_look",
    "dab_tuck_look_L",
    "swan_grace_tilt",
    "tango_head_snap",
    "neck_slide_iso",
    "zombie_head_jerk",
    "flare_whip_spot",
    "dorm_focus_side_screen",
    "dorm_snap_camera_big_grin",
    "dorm_break_laugh_duck",
    "mengnan_soul_deadpan_stare",
    "fn_smug_taunt_grin",
    "fn_donkey_laugh_head",
    "fn_fake_cry_sob",
    "fn_sarcastic_half_lid",
]

CIRCLE_NUMS = ("①", "②", "③", "④")


class ParallelChannelAssignment(BaseModel):
    """5 pairwise-disjoint body channels executed simultaneously in a `type: 'parallel'` breakdown node."""

    lower_body: LowerBodyMove = "bounce_groove"
    torso_core: TorsoCoreMove = "upright_groove"
    arm_left: ArmChannelMove = "relaxed"
    arm_right: ArmChannelMove = "relaxed"
    head_gaze: HeadGazeMove = "spot_camera"


class ParallelBreakdownStep(BaseModel):
    """One chronological Breakdown (`中割`) containing its duration and 5 parallel body channel moves."""

    id: str = "B1_prep"
    label: str = "① 起势中割"
    duration: float = Field(default=0.90, ge=0.35, le=2.40)
    channels: ParallelChannelAssignment = Field(
        default_factory=ParallelChannelAssignment
    )


class SmallModelMotionDecomposition(BaseModel):
    """Structured output emitted by a fast small model (`disable_thinking=True`) to decompose novel actions."""

    can_decompose: bool = False
    title: str = ""
    leave_chair: bool = True
    learn_first: bool = True
    learn_topic: str = ""
    stage_target: Literal["stage_center", "stage_runway", "stage_flare"] = (
        "stage_center"
    )
    breakdowns: list[ParallelBreakdownStep] = Field(default_factory=list)

    def normalized_breakdowns(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for idx, b in enumerate(self.breakdowns[:4]):
            num = CIRCLE_NUMS[idx] if idx < len(CIRCLE_NUMS) else f"{idx + 1}."
            raw_lbl = (b.label or b.id or "中割分解").strip()
            if not raw_lbl.startswith(CIRCLE_NUMS):
                raw_lbl = f"{num} {raw_lbl}"
            out.append(
                {
                    "id": b.id or f"B{idx + 1}_step",
                    "label": raw_lbl[:22],
                    "duration": round(max(0.38, min(2.2, float(b.duration))), 2),
                    "channels": {
                        "lower_body": b.channels.lower_body,
                        "torso_core": b.channels.torso_core,
                        "arm_left": b.channels.arm_left,
                        "arm_right": b.channels.arm_right,
                        "head_gaze": b.channels.head_gaze,
                    },
                }
            )
        return out

    def to_decomposed_directive(self, *, variant: str = "normal") -> dict[str, Any]:
        norm_bds = self.normalized_breakdowns()
        clean_title = (self.title or "小模型中割并行分解动作").strip()[:24]
        return {
            "id": "sm_parallel_decomposed_action",
            "title": clean_title,
            "leave_chair": bool(self.leave_chair),
            "learn_first": True,
            "learn_topic": (self.learn_topic or f"{clean_title}中割分解")[:18],
            "stage_target": self.stage_target,
            "variant": variant,
            "parallel_channel_count": 5 if self.leave_chair else 4,
            "breakdown_steps": [b["label"] for b in norm_bds],
            "breakdowns": norm_bds,
        }


_COMPOSABLE_CONNECTOR_RE = re.compile(
    r"(一边.+一边|同时|左手.+右手|右手.+左手|先.+再|接着|然后)"
)

_LOWER_KEYWORDS: tuple[tuple[str, LowerBodyMove], ...] = (
    ("转圈", "pirouette_360"),
    ("转一圈", "pirouette_360"),
    ("旋转", "pirouette_360"),
    ("扭胯", "hip_sway_8"),
    ("摆胯", "hip_sway_8"),
    ("顶胯", "hip_sway_8"),
    ("交叉步", "cross_toprock"),
    ("弓步", "tango_corte_lunge"),
    ("踮脚", "demi_pointe_bourree"),
    ("蝴蝶步", "butterfly_cross_tap"),
    ("阔步", "wide_funk_step"),
    ("律动", "bounce_groove"),
)

_TORSO_KEYWORDS: tuple[tuple[str, TorsoCoreMove], ...] = (
    ("波浪", "body_wave_s"),
    ("顶胸", "body_wave_s"),
    ("耸肩", "funk_lock_freeze"),
    ("反弓", "tango_arch"),
    ("三道弯", "dunhuang_s_curve"),
    ("锁肩", "level_shoulders_iso"),
    ("弓背", "zombie_hunch"),
    ("拧腰", "waack_twist"),
)

_ARM_KEYWORDS: tuple[tuple[str, ArmChannelMove], ...] = (
    ("叉腰", "akimbo"),
    ("比耶", "peace_v"),
    ("剪刀手", "peace_v"),
    ("指镜头", "point_camera"),
    ("指我", "point_camera"),
    ("指人", "point_camera"),
    ("绕腕", "twirl_roll"),
    ("转手腕", "twirl_roll"),
    ("画圈", "waack_whip_circle"),
    ("甩手", "waack_whip_circle"),
    ("画框", "vogue_frame_top"),
    ("兰花指", "flower_spin"),
    ("翻腕", "xinjiang_wrist_tray"),
    ("托盘", "xinjiang_wrist_tray"),
    ("扇手", "butterfly_fan_flutter"),
    ("鬼爪", "zombie_thriller_claw"),
    ("天鹅臂", "swan_crown_high"),
    ("展翅", "swan_wing_flutter"),
)

_HEAD_KEYWORDS: tuple[tuple[str, HeadGazeMove], ...] = (
    ("动脖子", "neck_slide_iso"),
    ("移颈", "neck_slide_iso"),
    ("歪脖子", "neck_slide_iso"),
    ("甩头", "tango_head_snap"),
    ("歪头", "swan_grace_tilt"),
    ("点头", "joy_groove_nod"),
    ("抬下巴", "fierce_vogue_chin"),
)


def _parse_clause_to_channels(
    clause: str,
) -> tuple[ParallelChannelAssignment, list[str]]:
    lower: LowerBodyMove = "bounce_groove"
    torso: TorsoCoreMove = "upright_groove"
    arm_l: ArmChannelMove = "relaxed"
    arm_r: ArmChannelMove = "relaxed"
    head: HeadGazeMove = "spot_camera"
    tags: list[str] = []

    for kw, mv in _LOWER_KEYWORDS:
        if kw in clause:
            lower = mv
            tags.append(kw)
            break
    for kw, mv in _TORSO_KEYWORDS:
        if kw in clause:
            torso = mv
            tags.append(kw)
            break
    for kw, mv in _HEAD_KEYWORDS:
        if kw in clause:
            head = mv
            tags.append(kw)
            break

    # Check explicit left-hand vs right-hand mentions first!
    m_left = re.search(r"左手([^，。；\s]{1,8})", clause)
    m_right = re.search(r"右手([^，。；\s]{1,8})", clause)
    if m_left or m_right:
        if m_left:
            sub_l = m_left.group(1)
            for kw, mv in _ARM_KEYWORDS:
                if kw in sub_l:
                    arm_l = mv
                    tags.append(f"左{kw}")
                    break
        if m_right:
            sub_r = m_right.group(1)
            for kw, mv in _ARM_KEYWORDS:
                if kw in sub_r:
                    arm_r = mv
                    tags.append(f"右{kw}")
                    break
    else:
        for kw, mv in _ARM_KEYWORDS:
            if kw in clause:
                arm_l = mv
                arm_r = (
                    "vogue_frame_chin"
                    if mv == "vogue_frame_top"
                    else ("akimbo" if mv == "point_camera" else mv)
                )
                tags.append(kw)
                break

    return (
        ParallelChannelAssignment(
            lower_body=lower,
            torso_core=torso,
            arm_left=arm_l,
            arm_right=arm_r,
            head_gaze=head,
        ),
        tags,
    )


def decompose_compositional_clauses(
    player_text: str,
) -> SmallModelMotionDecomposition | None:
    """Fast zero-latency rule-assisted breakdown segmenter for explicit multi-channel or multi-step player requests."""
    text = (player_text or "").strip()
    if not text or not _COMPOSABLE_CONNECTOR_RE.search(text):
        return None

    # Split temporal sequence `先 A 再/然后/接着 B` if present
    seq_parts: list[str]
    m_seq = re.search(r"先(.+?)(?:再|然后|接着)(.+)", text)
    if m_seq:
        seq_parts = [m_seq.group(1).strip(), m_seq.group(2).strip()]
    else:
        seq_parts = [text]

    steps: list[ParallelBreakdownStep] = []
    all_tags: list[str] = []
    for idx, part in enumerate(seq_parts[:3]):
        ch, tags = _parse_clause_to_channels(part)
        if not tags:
            continue
        all_tags.extend(tags)
        label_core = "+".join(tags[:3])
        steps.append(
            ParallelBreakdownStep(
                id=f"B{idx + 1}_parallel",
                label=f"{CIRCLE_NUMS[idx]} {label_core}并行中割",
                duration=1.05,
                channels=ch,
            )
        )

    if not steps:
        return None
    if len(steps) == 1:
        # Prepend a crisp preparatory rhythm breakdown (`① 起势蓄力中割`) before the main parallel breakdown (`② ...`)!
        main_step = steps[0]
        main_lbl = re.sub(r"^[①②③④]\s*", "", main_step.label)
        steps = [
            ParallelBreakdownStep(
                id="B1_groove_prep",
                label="① 律动弹膝起势中割",
                duration=0.62,
                channels=ParallelChannelAssignment(
                    lower_body="bounce_groove",
                    torso_core="upright_groove",
                    arm_left="twirl_roll",
                    arm_right="twirl_roll",
                    head_gaze="joy_groove_nod",
                ),
            ),
            ParallelBreakdownStep(
                id="B2_parallel_main",
                label=f"② {main_lbl}",
                duration=1.18,
                channels=main_step.channels,
            ),
        ]

    title = "".join(all_tags[:3]) + "并行组合舞"
    return SmallModelMotionDecomposition(
        can_decompose=True,
        title=title[:20],
        leave_chair=True,
        learn_first=True,
        learn_topic=f"{title[:10]}中割分解",
        stage_target="stage_center",
        breakdowns=steps,
    )
