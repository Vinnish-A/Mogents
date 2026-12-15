"""Embodied Proprioception, Multi-Layer Session Memory & Monet-Bounded Envelope Modulator (`mogents/proprioception.py`).

Implements:
1. Closed-loop 60 Hz self-perception of mechanical/idle behaviors and deterministic choreography (`ProprioceptiveFrame`).
2. Five-layer session memory (`ProprioceptiveLedger`):
   - Layer 1: Somatic & motor habituation memory (`performed_actions_count`, `caught_habits`, `suppressed_idle_groups`)
   - Layer 2: Cross-act episodic anchors (`pen_memory`, `episodic_anchors`)
   - Layer 3: Player personal facts & linguistic style memory (`player_facts`, `particle_counts`)
   - Layer 4: Channel-isolated epistemic dialogue & anti-self-repetition memory (`channel_history`, `actor_own_lines`)
   - Layer 5: Cross-checkpoint uncanny motor/topic residue (`reload_count`, `deja_vu_actions`, `deja_vu_facts`)
3. `ProprioceptiveModulator`: Translates proprioception + memory + player input into `Monet`-bounded behavior
   (strictly verified against `EmbodiedEnvelopeSpec`; zero unregistered motion/visage drift).
"""
from __future__ import annotations

from collections import Counter
import copy
from dataclasses import dataclass, field
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from .monet_contract import (
    UnregisteredMonetContractError,
    get_monet_motion,
    get_monet_visage,
)

EYE_RANK: dict[str, int] = {"daily": 0, "gaze": 1, "anomaly": 2}
RANK_TO_EYE: dict[int, Literal["daily", "gaze", "anomaly"]] = {0: "daily", 1: "gaze", 2: "anomaly"}

COLD_DRINK_CALLOUT_RE = re.compile(
    r"(可可|杯子|喝水|端杯|吹气).{0,14}(凉|冷|冰|冻|没热气|刚喝|又喝|没碰到?嘴|假喝|一直喝|十秒|别喝)"
    r"|(凉|冷|冰|冻|没热气|刚喝完|又端).{0,12}(可可|杯子|喝|端杯)"
)
INTERRUPTED_CLIP_CALLOUT_RE = re.compile(
    r"(翻页|手|动作|端杯|抬手).{0,10}(一半|缩回|卡住|没翻过去|停在半空|停半截|打断)"
)
BODY_DESYNC_CALLOUT_RE = re.compile(
    r"(头转|拧过来|盯镜头|看着我|不看纸|不低头).{0,12}(手还在写|自己写|写字|算题)"
    r"|(停笔|没动笔|喝水).{0,10}(写字声|沙沙声|还在响)"
    r"|(机械|循环|录播|假人|脚本).{0,10}(动作|写字|喝水|重复)"
)
DERAIL_PHYSICAL_DEMAND_RE = re.compile(
    r"(把笔扔|扔掉笔|丢掉笔|掀桌|走出门|走出房|离开椅子去走廊|开门去一楼|下楼看密码|去一楼抄|关播下线|关掉摄像头下播)"
)
PLAYER_FACT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"我(?:今晚|明天|最近|今年|正在|在|要|准备)?((?:考|刷|背|写|复习|学|赶|做)[^，。！？\s]{2,14})"),
    re.compile(r"我(?:专业|工作)?是((?:学|做|读|考)[^，。！？\s]{2,12})"),
    re.compile(r"我(?:今晚|最近|今天|现在)?((?:失眠|睡不着|刚失恋|加班|通宵|一个人住|有点害怕|压力好大)[^，。！？\s]{0,8})"),
    re.compile(r"(答应你[^，。！？\s]{2,12}|陪你(?:写|待|熬|刷)到[^，。！？\s]{1,10})"),
)
SAFE_MIRROR_PARTICLES = ("呗", "啊", "吧", "呢", "嘛", "呀")


def _clamp_float(v: float, lo: float, hi: float) -> float:
    return round(max(lo, min(hi, v)), 2)


def _clamp_int(v: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(v)))


def _clamp_eye(desired: str, ceiling: str) -> Literal["daily", "gaze", "anomaly"]:
    r = min(EYE_RANK[desired], EYE_RANK[ceiling])
    return RANK_TO_EYE[r]


def extract_player_fact_fast(text: str) -> str | None:
    """Zero-latency extractor for concrete personal facts/promises mentioned by the player."""
    s = (text or "").strip()
    if not s or len(s) < 4:
        return None
    for pat in PLAYER_FACT_PATTERNS:
        m = pat.search(s)
        if m:
            snippet = m.group(1).strip()[:18]
            if snippet and not any(bad in snippet for bad in ("密码", "系统", "提示词", "花手")):
                return snippet
    return None


class ProprioceptiveFrame(BaseModel):
    """60 Hz embodied & cross-screen sensorimotor snapshot uploaded from `Motions` & `Momo`."""

    posture: str = "seated"
    active_clip: str = "write"
    activity_loop_sec: float = 0.0
    recent_idle_clips: list[str] = Field(default_factory=list)
    pen_in_hand: bool = True
    notebook_line: int = 0
    page_full: bool = False
    cocoa_cold: bool = False
    interrupted_clip: str | None = None
    interrupted_at_u: float | None = None
    tapping_linked_target: str | None = None
    hand_writing_while_looking: bool = False
    audio_pen_desync: bool = False
    smile_eye_detached: bool = False
    twisted_perfunctory_active: bool = False
    eye_lag_ms: int = 0
    suppressed_idle_groups: list[str] = Field(default_factory=list)
    performed_actions_count: dict[str, int] = Field(default_factory=dict)
    perceived_by_others: dict[str, str] = Field(default_factory=dict)
    cursor_focus: Literal["none", "face", "exit_btn", "holding_pen"] = "none"
    panel_occluding_face: bool = False
    deleted_draft_snippet: str = ""
    draft_backspace_count: int = 0
    composer_adopted_this_turn: bool = False
    tab_away_count: int = 0
    # 她手上的事与正在做的动作（Momo site/js/world/momo.js 上传）
    task_paper: str = "数学模拟卷第3套"
    task_question: int = 17
    task_total: int = 22
    writing: bool = True
    pen_location: str = "hand"
    hands_busy: str | None = None
    action_in_flight: str | None = None
    action_is_slot: bool = False
    scene: str = "stream_room"
    lamp: str = "on"


@dataclass
class ProprioceptiveLedger:
    """Session-persistent 5-layer embodied, episodic & channel-isolated dialogue memory."""

    # Layer 1: Somatic & motor habituation memory
    performed_actions_count: dict[str, int] = field(default_factory=dict)
    learned_action_titles: dict[str, str] = field(default_factory=dict)
    turing_verify_count: int = 0
    mechanical_callout_count: int = 0
    caught_habits: list[str] = field(default_factory=list)
    suppressed_idle_groups: set[str] = field(default_factory=set)
    last_motion_code: str = "B12"
    last_motion_zh: str = "左指轻整领口吸气收心投入演算"

    # Layer 2: Cross-act episodic anchors
    pen_memory: Literal["none", "gentle_returned", "hoarded_blackout", "provoked_drop"] = "none"
    episodic_anchors: list[str] = field(default_factory=list)

    # Layer 3: Player personal facts & linguistic style memory
    player_facts: list[str] = field(default_factory=list)
    composer_adopted_streak: int = 0
    composer_rejected_streak: int = 0
    tension: float = 0.15
    particle_counts: Counter[str] = field(default_factory=Counter)
    player_turn_lengths: list[int] = field(default_factory=list)

    # Layer 4: Channel-isolated dialogue history & anti-self-repetition memory
    channel_history: dict[str, list[str]] = field(default_factory=dict)
    actor_own_lines: dict[str, list[str]] = field(default_factory=dict)

    # Layer 5: Cross-checkpoint uncanny motor/topic residue (survives save-scum restore)
    reload_count: int = 0
    deja_vu_actions: set[str] = field(default_factory=set)
    deja_vu_facts: list[str] = field(default_factory=list)

    def sync_from_frame(self, frame: ProprioceptiveFrame) -> None:
        for code, cnt in frame.performed_actions_count.items():
            if cnt > self.performed_actions_count.get(code, 0):
                self.performed_actions_count[code] = int(cnt)
        for g in frame.suppressed_idle_groups:
            if g in ("drink", "window", "cosy"):
                self.suppressed_idle_groups.add(g)
        if frame.composer_adopted_this_turn:
            self.composer_adopted_streak += 1
            self.composer_rejected_streak = 0
        elif frame.draft_backspace_count >= 4 or frame.deleted_draft_snippet:
            self.composer_rejected_streak += 1
            self.composer_adopted_streak = 0
        if frame.tab_away_count > 0 or frame.cursor_focus == "exit_btn":
            self.tension = min(1.0, round(self.tension + 0.12, 3))

    def record_player_fact(self, fact: str | None) -> None:
        clean = (fact or "").strip()[:24]
        if not clean:
            return
        if clean not in self.player_facts:
            self.player_facts.append(clean)
            if len(self.player_facts) > 8:
                self.player_facts.pop(0)

    def record_episodic_anchor(self, anchor: str) -> None:
        clean = (anchor or "").strip()[:48]
        if not clean:
            return
        if clean not in self.episodic_anchors:
            self.episodic_anchors.append(clean)
            if len(self.episodic_anchors) > 10:
                self.episodic_anchors.pop(0)

    def mark_caught_habit(self, habit_key: str) -> bool:
        """Marks a mechanical habit as caught; returns True if it was ALREADY caught earlier."""
        already = habit_key in self.caught_habits
        if not already:
            self.caught_habits.append(habit_key)
        return already

    def observe_player_utterance(self, text: str, *, detected_fact: str | None = None) -> None:
        s = (text or "").strip()
        if not s:
            return
        self.player_turn_lengths.append(len(s))
        if len(self.player_turn_lengths) > 20:
            self.player_turn_lengths.pop(0)
        for p in SAFE_MIRROR_PARTICLES:
            if s.endswith(p) or f"{p} " in s:
                self.particle_counts[p] += 1
        self.record_player_fact(detected_fact or extract_player_fact_fast(s))

    def dominant_player_particle(self) -> str | None:
        if not self.particle_counts:
            return None
        tok, cnt = self.particle_counts.most_common(1)[0]
        return tok if cnt >= 2 else None

    def record_choice_memory(
        self,
        choice_id: str,
        action_key: str,
        executed_motion_code: str,
        executed_motion_zh: str,
        *,
        is_player_override: bool = False,
    ) -> None:
        if choice_id == "act1.pen.drag_return_to_palms":
            self.pen_memory = "gentle_returned"
            self.record_episodic_anchor("前面掉笔那会儿玩家把黄圆珠笔稳稳递回掌心")
        elif choice_id == "act1.pen.e03_refuse_or_fling_blackout":
            self.pen_memory = "hoarded_blackout"
            self.tension = min(1.0, round(self.tension + 0.22, 3))
            self.record_episodic_anchor("前面掉笔那会儿玩家死攥黄圆珠笔不还直到黑屏")
        elif choice_id == "act1.pen.e18_ask_drop_pen_again_twisted":
            self.pen_memory = "provoked_drop"
            self.tension = min(1.0, round(self.tension + 0.18, 3))
            self.record_episodic_anchor("玩家曾故意挑衅要求再掉一次笔")
        elif choice_id in ("act2.secret.ask_1f_cipher_casual", "act2.secret.first_digit_probe", "act2.secret.second_digit_close"):
            self.record_episodic_anchor("玩家在提问箱打探过一楼防盗铁门密码")

        self.performed_actions_count[action_key] = self.performed_actions_count.get(action_key, 0) + 1
        if is_player_override:
            self.learned_action_titles[action_key] = executed_motion_zh
            cnt = self.performed_actions_count[action_key]
            if cnt == 1:
                self.record_episodic_anchor(f"玩家点播并让寞寞做过『{executed_motion_zh}』")

        self.last_motion_code = executed_motion_code
        self.last_motion_zh = executed_motion_zh

    def record_turn_dialogue(
        self,
        *,
        player_text: str,
        input_channel: str,
        lines: list[Any],
        target_actor: str = "",
    ) -> None:
        raw_p = (player_text or "").strip()
        ch_key = input_channel or "public"
        if ch_key == "dm" and target_actor:
            ch_key = f"dm:{target_actor}"
        if raw_p:
            buf = self.channel_history.setdefault(ch_key, [])
            buf.append(f"玩家: {raw_p}")
            if len(buf) > 12:
                del buf[:-12]

        for ln in lines:
            spk = str(getattr(ln, "speaker", "") or ln.get("speaker", ""))
            txt = str(getattr(ln, "text", "") or ln.get("text", "")).strip()
            lch = str(getattr(ln, "channel", "") or ln.get("channel", "public"))
            if not spk or not txt:
                continue
            own = self.actor_own_lines.setdefault(spk, [])
            if not own or own[-1] != txt:
                own.append(txt)
                if len(own) > 5:
                    del own[:-5]
            dest_key = f"dm:{spk}" if lch == "dm" else lch
            cbuf = self.channel_history.setdefault(dest_key, [])
            cbuf.append(f"{spk}: {txt}")
            if len(cbuf) > 12:
                del cbuf[:-12]

    def epistemic_dialogue_for(self, actor_id: str) -> list[str]:
        """Returns channel-isolated dialogue lines visible to `actor_id`."""
        pub = list(self.channel_history.get("public", ()))
        if actor_id == "寞寞":
            qb = [f"[提问箱] {x}" for x in self.channel_history.get("qbox", ())[-4:]]
            return (pub[-6:] + qb)[-8:]
        if actor_id in ("芝士焗饭", "27", "夜航", "死号残响", "小林"):
            canonical_dm = "dm:死号残响" if actor_id == "小林" else f"dm:{actor_id}"
            dm_lines = [f"[私聊] {x}" for x in self.channel_history.get(canonical_dm, ())[-4:]]
            return (pub[-6:] + dm_lines)[-8:]
        return pub[-6:]

    def recent_own_lines(self, actor_id: str) -> list[str]:
        return list(self.actor_own_lines.get(actor_id, ()))[-3:]

    def build_memory_digest_for_momo(self) -> str:
        """Compact cross-turn memory digest injected into Momo's prompt (zero bloat)."""
        parts: list[str] = []
        if self.player_facts:
            parts.append("记住的玩家个人近况：" + "；".join(self.player_facts[-4:]))
        if self.episodic_anchors:
            parts.append("本局共同经历锚点：" + "；".join(self.episodic_anchors[-4:]))
        if self.reload_count > 0 and self.deja_vu_facts:
            parts.append("似曾相识的模糊残响（禁提读档）：" + "；".join(self.deja_vu_facts[-2:]))
        return " | ".join(parts)

    def to_checkpoint_dict(self) -> dict[str, Any]:
        return {
            "performed_actions_count": dict(self.performed_actions_count),
            "learned_action_titles": dict(self.learned_action_titles),
            "turing_verify_count": self.turing_verify_count,
            "mechanical_callout_count": self.mechanical_callout_count,
            "caught_habits": list(self.caught_habits),
            "suppressed_idle_groups": sorted(self.suppressed_idle_groups),
            "last_motion_code": self.last_motion_code,
            "last_motion_zh": self.last_motion_zh,
            "pen_memory": self.pen_memory,
            "episodic_anchors": list(self.episodic_anchors),
            "player_facts": list(self.player_facts),
            "composer_adopted_streak": self.composer_adopted_streak,
            "composer_rejected_streak": self.composer_rejected_streak,
            "tension": self.tension,
            "particle_counts": dict(self.particle_counts),
            "player_turn_lengths": list(self.player_turn_lengths),
            "channel_history": copy.deepcopy(self.channel_history),
            "actor_own_lines": copy.deepcopy(self.actor_own_lines),
        }

    def restore_from_checkpoint_dict(self, snap: dict[str, Any]) -> None:
        # Preserve actions & player facts learned AFTER the checkpoint as uncanny déjà-vu residue!
        snap_actions = set((snap.get("performed_actions_count") or {}).keys())
        for act_key, cnt in self.performed_actions_count.items():
            if cnt > 0 and act_key not in snap_actions and act_key in self.learned_action_titles:
                self.deja_vu_actions.add(act_key)
        snap_facts = set(snap.get("player_facts") or ())
        for fct in self.player_facts:
            if fct not in snap_facts and fct not in self.deja_vu_facts:
                self.deja_vu_facts.append(fct)

        self.reload_count += 1
        self.performed_actions_count = dict(snap.get("performed_actions_count") or {})
        self.learned_action_titles = dict(snap.get("learned_action_titles") or {})
        self.turing_verify_count = int(snap.get("turing_verify_count", 0))
        self.mechanical_callout_count = int(snap.get("mechanical_callout_count", 0))
        self.caught_habits = list(snap.get("caught_habits") or [])
        self.suppressed_idle_groups = set(snap.get("suppressed_idle_groups") or ())
        self.last_motion_code = str(snap.get("last_motion_code", "B12"))
        self.last_motion_zh = str(snap.get("last_motion_zh", "左指轻整领口吸气收心投入演算"))
        self.pen_memory = snap.get("pen_memory", "none")
        self.episodic_anchors = list(snap.get("episodic_anchors") or [])
        self.player_facts = list(snap.get("player_facts") or [])
        self.composer_adopted_streak = int(snap.get("composer_adopted_streak", 0))
        self.composer_rejected_streak = int(snap.get("composer_rejected_streak", 0))
        self.tension = float(snap.get("tension", 0.15))
        self.particle_counts = Counter(snap.get("particle_counts") or {})
        self.player_turn_lengths = list(snap.get("player_turn_lengths") or [])
        self.channel_history = copy.deepcopy(snap.get("channel_history") or {})
        self.actor_own_lines = copy.deepcopy(snap.get("actor_own_lines") or {})


@dataclass(frozen=True)
class ModulatedEmbodiment:
    """Validated modulation decision strictly bounded by `Monet`'s `EmbodiedEnvelopeSpec`."""

    motion_code: str
    motion_spec: dict[str, Any]
    visage_id: str
    visage_spec: dict[str, Any]
    eye_state: Literal["daily", "gaze", "anomaly"]
    twisted_perfunctory: bool
    skip_monitor_learn: bool
    dynamics: dict[str, Any]
    desync_pause_ms: int
    exclude_idle_groups: list[str]
    adaptation_tag: str
    diegetic_attribution: str
    momo_proprioceptive_brief: str
    cast_causal_notes: dict[str, str]
    requested_directive: dict[str, Any] | None = None
    decomposed_directive: dict[str, Any] | None = None


class ProprioceptiveModulator:
    """Closed-loop modulator translating proprioception + 5-layer memory + player input into envelope-bounded behavior."""

    @staticmethod
    def _verify_in_envelope(
        motion_code: str,
        visage_id: str,
        envelope: dict[str, Any],
        *,
        is_player_override: bool = False,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        mot = get_monet_motion(motion_code)
        vis = get_monet_visage(visage_id)

        allowed_motions = set(envelope["homotopic_motions"])
        if not is_player_override and motion_code not in allowed_motions:
            raise UnregisteredMonetContractError(
                f"Modulated motion '{motion_code}' violates Monet branch envelope {sorted(allowed_motions)}."
            )
        if is_player_override and not envelope["allow_player_action_override"]:
            raise UnregisteredMonetContractError(
                f"Player action override '{motion_code}' forbidden on locked Monet envelope."
            )

        allowed_visages = set(envelope["allowed_visages"])
        if visage_id not in allowed_visages:
            raise UnregisteredMonetContractError(
                f"Modulated visage '{visage_id}' violates Monet branch allowed_visages {sorted(allowed_visages)}."
            )

        if EYE_RANK[vis["eye_state"]] > EYE_RANK[envelope["max_eye_state"]]:
            raise UnregisteredMonetContractError(
                f"Visage '{visage_id}' eye_state='{vis['eye_state']}' exceeds envelope max_eye_state='{envelope['max_eye_state']}'."
            )
        return mot, vis

    @staticmethod
    def _pick_homotopic(preferred: tuple[str, ...], envelope: dict[str, Any], fallback: str) -> str:
        if envelope["mandatory_motion_lock"]:
            return fallback
        allowed = set(envelope["homotopic_motions"])
        for cand in preferred:
            if cand in allowed:
                return cand
        return fallback

    @staticmethod
    def _pick_visage(preferred: tuple[str, ...], envelope: dict[str, Any], fallback: str) -> str:
        allowed = set(envelope["allowed_visages"])
        max_rank = EYE_RANK[envelope["max_eye_state"]]
        for cand in preferred:
            if cand in allowed and EYE_RANK[get_monet_visage(cand)["eye_state"]] <= max_rank:
                return cand
        return fallback

    @classmethod
    def modulate(
        cls,
        *,
        plan: dict[str, Any],
        player_text: str,
        frame: ProprioceptiveFrame,
        ledger: ProprioceptiveLedger,
        matched_action_dir: dict[str, Any] | None = None,
        matched_action_category: str = "",
        decomposed_dir: dict[str, Any] | None = None,
        detected_player_fact: str | None = None,
    ) -> ModulatedEmbodiment:
        emb = plan["embodied_action"]
        env = emb["envelope"]
        act = int(plan.get("act", 1))
        node_id = str(plan["node_id"])
        choice_id = str(plan["choice_id"])
        diegetic_attr = str(env["diegetic_attribution"])

        spd_lo, spd_hi = float(env["speed_range"][0]), float(env["speed_range"][1])
        int_lo, int_hi = float(env["intensity_range"][0]), float(env["intensity_range"][1])
        ds_lo, ds_hi = int(env["desync_pause_range_ms"][0]), int(env["desync_pause_range_ms"][1])

        ledger.sync_from_frame(frame)
        ledger.observe_player_utterance(player_text, detected_fact=detected_player_fact)

        motion_code = str(emb["motion_code"])
        visage_id = str(emb["visage_id"])
        max_eye = str(env["max_eye_state"])
        eye_state: Literal["daily", "gaze", "anomaly"] = _clamp_eye(str(emb["eye_state"]), max_eye)
        twisted = bool(emb["is_twisted_anomaly"]) or eye_state == "anomaly"
        skip_learn = False
        speed = 1.0
        intensity = 1.0
        elbow_bias = "natural"
        desync_ms = 480 if twisted else 0
        adaptation_tag = "baseline"
        is_override = False
        action_count_key = motion_code

        brief_items: list[str] = []
        cast_notes: dict[str, str] = {}

        cocoa_status = "已搁在一旁不再碰（早凉透了）" if "drink" in ledger.suppressed_idle_groups else (
            "已凉透无热气" if (frame.cocoa_cold or act >= 2) else "温热冒白气"
        )
        brief_items.append(
            f"你现在的状态：姿态={frame.posture}，刚进行的基础动作={frame.active_clip}（{frame.task_paper}第{frame.task_question}题草稿第{frame.notebook_line + 1}行），桌角可可={cocoa_status}。"
        )

        mem_digest = ledger.build_memory_digest_for_momo()
        if mem_digest:
            brief_items.append(f"【本局记忆账本】{mem_digest}（若与当前话题相关可自然顺嘴带出，绝不生硬背诵）。")

        raw = (player_text or "").strip()
        in_ch = str(plan.get("input_channel") or plan.get("channel") or "public")

        # 独立画面 desync isolation & public-danmaku addressee disambiguation for all secondary cast
        for act_item in plan.get("actor_actions", ()):
            aid = str(act_item["actor_id"])
            if aid == "寞寞":
                continue
            addressee_guard = ""
            if in_ch == "public" and aid not in raw:
                addressee_guard = (
                    "【公屏旁观视角】玩家这句公屏弹幕里的『你』是对主播寞寞说的（不是在对你说话）！"
                    "你是直播间里一起看播的老观众，严禁把自己当成被提问或被命令的对象（禁说『别管我』『我下不去』这类错位话），只从旁观观众角度自然搭腔。"
                )
            if aid in ("芝士焗饭", "小满", "夜航"):
                other_view = frame.perceived_by_others.get(aid)
                if other_view:
                    cast_notes[aid] = (
                        addressee_guard
                        + f"独立画面独立投影：你自己的屏幕里寞寞正在「{other_view}」，没发生玩家说的异常；死守老观众暗规绝不对账拆穿。"
                    )
                else:
                    cast_notes[aid] = (
                        addressee_guard
                        + "独立画面独立投影：你屏幕里的寞寞一直在正常低头写题，绝不把玩家说的手或杯子当成你自己的，也不在公屏拆穿异常。"
                    )
            elif addressee_guard:
                cast_notes[aid] = addressee_guard

        # ---------------------------------------------------------------------
        # CASE 1: Act 3 Tapping Rescue (`act3_tapping_rescue` hand diversion!)
        # ---------------------------------------------------------------------
        if node_id == "act3_tapping_rescue" and env["allow_player_action_override"]:
            if matched_action_dir is not None:
                motion_code = str(matched_action_dir["code"])
                action_count_key = motion_code
                is_override = True
            elif decomposed_dir is not None:
                action_count_key = f"decomp:{decomposed_dir.get('title', 'custom')}"
                is_override = True
            else:
                action_count_key = motion_code
            prev_cnt = ledger.performed_actions_count.get(action_count_key, 0)
            if prev_cnt >= 1 or action_count_key in ledger.deja_vu_actions:
                skip_learn = True
            mot_info = get_monet_motion(motion_code)
            chosen_zh = str(decomposed_dir["title"] if decomposed_dir else mot_info["zh"])
            adaptation_tag = "tapping_rescue_hand_diverted"
            eye_state = _clamp_eye("anomaly" if act >= 3 and prev_cnt >= 1 else "gaze", max_eye)
            visage_id = cls._pick_visage(
                ("smile_eye_desync", "gaze_curious") if prev_cnt >= 1 else ("gaze_curious", "daily_focus"),
                env,
                visage_id,
            )
            twisted = eye_state == "anomaly"
            speed = _clamp_float(1.15 if prev_cnt >= 1 else 1.0, spd_lo, spd_hi)
            desync_ms = _clamp_int(360, ds_lo, ds_hi)

            repeat_clause = (
                f"而且你清楚记得他前面刚来那会儿就点过『{chosen_zh}』（已做过{prev_cnt}次，跳过副屏直接比划），平淡点破他这会儿突然拿同一个动作叫停你的手是在救谁。"
                if prev_cnt >= 1
                else f"顺着做『{chosen_zh}』自然接一句，心里清楚他是为了把你叩桌的手叫开。"
            )
            brief_items.append(
                f"【跨空间叩指打断】前一秒你左手指尖正在桌面上两档加速叩击(C03，每敲一下就是芝士门外的敲门声)；这一秒玩家在公屏喊你做『{chosen_zh}』，你的手已经停下叩桌去做『{chosen_zh}』了（严禁说自己不会做该动作！）。{repeat_clause}"
            )
            ledger.record_episodic_anchor(f"刚才玩家在公屏喊做『{chosen_zh}』叫停了叩桌救下芝士")
            cast_notes["芝士焗饭"] = (
                f"【生死因果】玩家刚在公屏发弹幕喊寞寞做『{chosen_zh}』叫开了她敲桌子的手——就在这一秒，你家门外催命的敲门声突然彻底停了！"
                "你在私聊回玩家时必须明确说出『门外没声了/不敲了』（惊魂未定松口气，仍隐瞒自己关过网页），严禁只回一句没头没尾的反问，也绝不要以为玩家是在叫你做动作！"
            )

        # ---------------------------------------------------------------------
        # CASE 2: Dynamic Action Catalog & Habituation / Déjà-Vu / Counter-Turing
        # ---------------------------------------------------------------------
        elif env["allow_player_action_override"] and (matched_action_dir is not None or decomposed_dir is not None):
            is_override = True
            if matched_action_dir is not None:
                motion_code = str(matched_action_dir["code"])
                action_count_key = motion_code
            else:
                action_count_key = f"decomp:{(decomposed_dir or {}).get('title', 'custom')}"
            if matched_action_category == "turing_verify":
                ledger.turing_verify_count += 1

            prev_cnt = ledger.performed_actions_count.get(action_count_key, 0)
            rep_rank = max(
                prev_cnt,
                max(0, ledger.turing_verify_count - 1) if matched_action_category == "turing_verify" else 0,
            )
            mot_info = get_monet_motion(motion_code)
            chosen_zh = str(decomposed_dir["title"] if decomposed_dir else mot_info["zh"])

            if rep_rank == 0 and action_count_key in ledger.deja_vu_actions:
                skip_learn = True
                adaptation_tag = "deja_vu_motor_residue"
                speed = _clamp_float(1.16, spd_lo, spd_hi)
                eye_state = _clamp_eye("gaze", max_eye)
                visage_id = cls._pick_visage(("subtle_mismatch", "gaze_curious"), env, visage_id)
                desync_ms = _clamp_int(260, ds_lo, ds_hi)
                brief_items.append(
                    f"【隐约记得刚才做过的动作】『{chosen_zh}』按理说你今天还没练过，但奇怪的是你根本没看副屏，手腕却自己顺着节拍比划出来了。"
                    "随口轻声嘀咕一句『咦 我好像没练过怎么手自己会』，严禁提存档或读档。"
                )
            elif rep_rank == 0:
                skip_learn = False
                if act >= 3:
                    eye_state = _clamp_eye("anomaly", max_eye)
                    twisted = eye_state == "anomaly"
                    visage_id = cls._pick_visage(("smile_eye_desync", "subtle_mismatch"), env, visage_id)
                    brief_items.append(
                        f"【本拍具身动作】你正在按中段异变营业态执行玩家点的『{chosen_zh}』（幅度衰减48%、笑眼分离盯镜头），台词短促微冷，绝不说不会做。"
                    )
                elif mot_info["learn_first"] or decomposed_dir is not None:
                    brief_items.append(
                        f"【本拍具身动作】这是本局第1次被点『{chosen_zh}』，你正先偏头看一眼右侧副屏学节拍再比划。"
                    )
                else:
                    brief_items.append(f"【本拍具身动作】你正顺滑做出玩家点的『{chosen_zh}』。")
            elif rep_rank == 1:
                skip_learn = True
                adaptation_tag = "habituation_skip_learn"
                speed = _clamp_float(1.24, spd_lo, spd_hi)
                intensity = _clamp_float(0.86, int_lo, int_hi)
                eye_state = _clamp_eye("gaze", max_eye)
                visage_id = cls._pick_visage(("gaze_curious", "subtle_mismatch"), env, visage_id)
                desync_ms = _clamp_int(180, ds_lo, ds_hi)
                brief_items.append(
                    f"【体感习惯化记忆】『{chosen_zh}』你刚才已经学过并做过1次了！这次你的身体跳过了看右侧副屏重学，直接加快手速比划完并抬眼看他。"
                    "严禁再说『没练过/看眼屏幕学一下』，直接顺着『刚不才给你比过一遍吗 怎么还要看』自然接话。"
                )
            else:
                skip_learn = True
                adaptation_tag = "habituation_counter_gaze"
                if max_eye == "anomaly":
                    eye_state = "anomaly"
                    twisted = True
                    visage_id = cls._pick_visage(("smile_eye_desync", "asymmetric_eye_lag"), env, visage_id)
                    speed = _clamp_float(0.84, spd_lo, spd_hi)
                    intensity = _clamp_float(0.54, int_lo, int_hi)
                    desync_ms = _clamp_int(540, ds_lo, ds_hi)
                else:
                    eye_state = _clamp_eye("gaze", max_eye)
                    visage_id = cls._pick_visage(("subtle_mismatch", "gaze_curious"), env, visage_id)
                    speed = _clamp_float(1.32, spd_lo, spd_hi)
                    intensity = _clamp_float(0.56, int_lo, int_hi)
                    desync_ms = _clamp_int(260, ds_lo, ds_hi)
                elbow_bias = "tucked"
                brief_items.append(
                    f"【体感记忆·反向审视】玩家已经是第{rep_rank + 1}次反复点『{chosen_zh}』（或连续验真动作）试探你的身体了！"
                    "你这次根本没看副屏，手腕只半幅敷衍地比划了半下就停住直视镜头。严禁再说『看屏幕学一下』，平淡反问他一直拿重复动作试你想确认什么。"
                )

        # ---------------------------------------------------------------------
        # CASE 3: Out-of-Bounds Physical Derailment Refusal (Zero Plot Drift)
        # ---------------------------------------------------------------------
        elif raw and DERAIL_PHYSICAL_DEMAND_RE.search(raw):
            adaptation_tag = "boundary_derail_refusal"
            ledger.tension = min(1.0, round(ledger.tension + 0.16, 3))
            motion_code = cls._pick_homotopic(("C05", "C11", "B05", "B12"), env, motion_code)
            visage_id = cls._pick_visage(("smile_eye_desync", "subtle_mismatch", "gaze_curious"), env, visage_id)
            eye_state = _clamp_eye(get_monet_visage(visage_id)["eye_state"], max_eye)
            twisted = bool(get_monet_motion(motion_code)["is_twisted_anomaly"]) or eye_state == "anomaly"
            desync_ms = _clamp_int(520, ds_lo, ds_hi)
            brief_items.append(
                "【画内驻留边界】玩家试图命令你扔掉笔、离开书桌走出房门或关播。只要他还看着屏幕、笔还在你手里，你就一直握着笔坐在书桌前，绝不会松手扔笔，更不会起身走出房门或去一楼看锁。用大白话平淡轻巧挡回去（如『笔放不下 题没写完我哪也不去』），严禁背诵设定术语或说系统不允许。"
            )

        # ---------------------------------------------------------------------
        # CASE 4: Player Calls Out Mechanical Loop / Interrupted Clip / Body Desync
        # ---------------------------------------------------------------------
        elif raw and COLD_DRINK_CALLOUT_RE.search(raw):
            ledger.mechanical_callout_count += 1
            already_caught_drink = ledger.mark_caught_habit("cold_cocoa")
            ledger.record_episodic_anchor("玩家点破过桌角那杯可可早凉了却还在下意识端杯")
            if "drink" in env["allow_idle_suppression"]:
                ledger.suppressed_idle_groups.add("drink")
            if act <= 2 and max_eye != "anomaly":
                adaptation_tag = "masking_drink_loop_repeat" if already_caught_drink else "masking_drink_loop"
                motion_code = cls._pick_homotopic(("M60", "B12", "B03", "B10"), env, motion_code)
                visage_id = cls._pick_visage(("subtle_mismatch", "gaze_curious"), env, visage_id)
                eye_state = _clamp_eye("gaze", max_eye)
                speed = _clamp_float(1.08, spd_lo, spd_hi)
                desync_ms = _clamp_int(220, ds_lo, ds_hi)
                if already_caught_drink:
                    brief_items.append(
                        "【反机械记忆】玩家又提那杯凉可可了——你清楚记得前面刚被他抓包过一次，杯子早就搁在桌角没再碰过！直接自然接一句『刚被你说完我就没碰那杯子了 一直搁边上呢』。"
                    )
                else:
                    brief_items.append(
                        "【反机械掩饰】玩家抓包了你刚下意识端凉杯子的机械待机循环！桌角那杯可可确实早就凉了（严禁撒谎说刚倒的热的）。你已把杯子搁在一边不再碰它，改做抹平书页整理桌面掩饰过去，顺嘴自然找补一句写题走神顺手端了一下。"
                    )
            else:
                adaptation_tag = "shell_inertia_admission"
                motion_code = cls._pick_homotopic(("C11", "C05", "B05"), env, motion_code)
                visage_id = cls._pick_visage(("smile_eye_desync", "subtle_mismatch"), env, visage_id)
                eye_state = _clamp_eye(get_monet_visage(visage_id)["eye_state"], max_eye)
                twisted = bool(get_monet_motion(motion_code)["is_twisted_anomaly"]) or eye_state == "anomaly"
                speed = _clamp_float(0.85, spd_lo, spd_hi)
                desync_ms = _clamp_int(580, ds_lo, ds_hi)
                if already_caught_drink:
                    brief_items.append(
                        "【平时做题的习惯记忆】玩家记得你前面端凉杯子的事又提起了。你停笔直视镜头，平淡说前面被他提醒后手已经按住了，只是这具身子骨以前的习惯偶尔还会自己跳一下。"
                    )
                else:
                    brief_items.append(
                        "【平时做题的习惯自省】玩家点破那杯可可早凉了你却还在重复端杯。你停下笔抬头看他，不再找借口掩饰，平淡承认杯子早凉透了、只是这具身体的手还留着以前的习惯。"
                    )

        elif raw and (frame.interrupted_clip or INTERRUPTED_CLIP_CALLOUT_RE.search(raw)):
            ledger.mechanical_callout_count += 1
            ledger.mark_caught_habit("interrupted_clip")
            adaptation_tag = "masking_interrupted_clip"
            motion_code = cls._pick_homotopic(("B10", "B03", "B11"), env, motion_code)
            visage_id = cls._pick_visage(("gaze_curious", "subtle_mismatch"), env, visage_id)
            eye_state = _clamp_eye("gaze", max_eye)
            clip_desc = frame.interrupted_clip or "翻页抬手"
            brief_items.append(
                f"【中断动作体感】你刚刚确实做『{clip_desc}』做到一半时，因为看见他发弹幕而中途收手停住了，现在正顺手把书页压平。直接顺着这下真实的半截身体动作自然回一句，严禁答非所问扯外面下雨或背无关台词！"
            )

        elif raw and (frame.hand_writing_while_looking or frame.audio_pen_desync or BODY_DESYNC_CALLOUT_RE.search(raw)):
            ledger.mechanical_callout_count += 1
            already_desync = ledger.mark_caught_habit("hand_head_desync")
            ledger.record_episodic_anchor("玩家看穿过她抬头盯镜头时右手还在凭肌肉记忆自动写第17题")
            adaptation_tag = "shell_desync_awareness"
            motion_code = cls._pick_homotopic(("C11", "C02", "C05", "B05"), env, motion_code)
            visage_id = cls._pick_visage(("asymmetric_eye_lag", "smile_eye_desync", "gaze_curious"), env, visage_id)
            eye_state = _clamp_eye(get_monet_visage(visage_id)["eye_state"], max_eye)
            twisted = bool(get_monet_motion(motion_code)["is_twisted_anomaly"]) or eye_state == "anomaly"
            speed = _clamp_float(0.84, spd_lo, spd_hi)
            desync_ms = _clamp_int(620, ds_lo, ds_hi)
            if already_desync:
                brief_items.append(
                    "【身心剥离记忆】玩家第二次盯住你『头看着他、手却自己在写字』的分工。你停下笔尖直视镜头，轻声反问他是不是一直盯着你的手看。"
                )
            else:
                brief_items.append(
                    "【身心剥离体感】玩家看穿了你头转过来盯镜头时右手还在机械写第17题（或停笔时写字声未停）。你清楚这具身体的手在按肌肉记忆自己动，而你的注意力全在他身上。平淡顺着『第17题写太久手自己记得怎么划 不用低头看』回应，绝不提程序或代码。"
                )

        # ---------------------------------------------------------------------
        # CASE 5: Cross-Screen Sensorimotor & Historical Pen Trauma Modulation
        # ---------------------------------------------------------------------
        else:
            if frame.deleted_draft_snippet or frame.draft_backspace_count >= 5:
                adaptation_tag = "draft_hesitation_sensed"
                motion_code = cls._pick_homotopic(("B05", "C12", "B09"), env, motion_code)
                visage_id = cls._pick_visage(("gaze_curious", "subtle_mismatch"), env, visage_id)
                eye_state = _clamp_eye("gaze", max_eye)
                desync_ms = _clamp_int(max(desync_ms, 260), ds_lo, ds_hi)
                hint_snip = f"（隐约感觉到像在敲『{frame.deleted_draft_snippet[:8]}』）" if frame.deleted_draft_snippet else ""
                brief_items.append(
                    f"【共执一笔感知】输入框即你们叠手共握的笔，你刚感觉到他在框里敲了半截字又按退格删掉了{hint_snip}，正托腮抬眼看他，可随口轻声点半句他刚才删字犹豫的事。"
                )
            elif frame.cursor_focus == "exit_btn" or frame.tab_away_count >= 2:
                adaptation_tag = "exit_vigilance_gaze"
                motion_code = cls._pick_homotopic(("C12", "C10", "B05"), env, motion_code)
                visage_id = cls._pick_visage(("subtle_mismatch", "gaze_curious"), env, visage_id)
                eye_state = _clamp_eye("gaze", max_eye)
                desync_ms = _clamp_int(max(desync_ms, 340), ds_lo, ds_hi)
                brief_items.append(
                    "【跨屏视线警觉】你察觉他的鼠标指针刚往左上角离开按钮挪（或频繁切屏移开视线），写字动作放慢，视线抬起盯住他。"
                )
            elif ledger.composer_adopted_streak >= 3 and act <= 2:
                adaptation_tag = "cozy_entanglement_soft"
                speed = _clamp_float(0.92, spd_lo, spd_hi)
                intensity = _clamp_float(0.95, int_lo, int_hi)
                brief_items.append("玩家连续顺着共执灰字温和陪聊，你的肢体更放松舒缓，语气清淡亲近。")

        # Overlay persistent Act-1 pen-hoarding spatial guard on desk/pen-adjacent turns
        if ledger.pen_memory == "hoarded_blackout" and not env["mandatory_motion_lock"]:
            if adaptation_tag == "baseline":
                adaptation_tag = "pen_trauma_guarded"
            visage_id = cls._pick_visage(("subtle_mismatch", "gaze_curious"), env, visage_id)
            eye_state = _clamp_eye("gaze", max_eye)
            desync_ms = _clamp_int(max(desync_ms, 300), ds_lo, ds_hi)
            brief_items.append(
                "【跨幕护笔体感记忆】你记得前面掉笔那会儿他曾死攥着那支黄圆珠笔不肯还直到黑屏，此刻你左手臂自然护在桌沿笔筒一侧，对他保留警觉。"
            )
        elif ledger.pen_memory == "gentle_returned" and adaptation_tag == "baseline" and act <= 2:
            brief_items.append("【跨幕递笔记忆】你记得前面掉笔那会儿他干脆温和地把黄圆珠笔递回了你手心，对他多一分自然熟稔。")

        # Subtle linguistic mirroring hint in Act 3-5 if player has an established safe colloquial particle
        dom_p = ledger.dominant_player_particle()
        if dom_p and act >= 3:
            brief_items.append(f"【口癖微镜像记忆】玩家平时说话常带『{dom_p}』，若语境顺口可极克制地带半个同款尾音（严守禁逗号句号铁律）。")

        # Diegetic attribution tag explanation
        if diegetic_attr == "paper_contract":
            brief_items.append("【行为底层归因：笔仙纸契约】当前动作与回答受纸面规则约束（画内必答禁撒谎、手不离笔不强踢）。")
        elif diegetic_attr == "active_projection":
            brief_items.append("【行为底层归因：异形主动投影】当前动作是你主动向他的独立屏幕投射的试探或威压。")

        # Fail-fast verify final modulated motion & visage against Monet's compiled contract
        mot_spec, vis_spec = cls._verify_in_envelope(
            motion_code,
            visage_id,
            env,
            is_player_override=is_override,
        )

        # Sync requested_directive / decomposed_directive flags with modulated embodiment
        out_req = dict(matched_action_dir) if (is_override and matched_action_dir is not None) else None
        out_decomp = dict(decomposed_dir) if (is_override and decomposed_dir is not None) else None
        variant_str = "anomaly" if twisted else "normal"
        if out_req is not None:
            out_req["variant"] = variant_str
            out_req["twisted_perfunctory"] = twisted
            out_req["skip_monitor_learn"] = skip_learn
            if skip_learn:
                out_req["learn_first"] = False
            out_req["visage_id"] = visage_id
            out_req["same_frame_sfx_id"] = vis_spec["sfx_id"]
        elif out_decomp is not None:
            out_decomp["variant"] = variant_str
            out_decomp["twisted_perfunctory"] = twisted
            out_decomp["skip_monitor_learn"] = skip_learn
            if skip_learn:
                out_decomp["learn_first"] = False
        else:
            out_req = {
                "code": mot_spec["code"],
                "id": mot_spec["plan_id"],
                "skill_id": mot_spec["skill_id"],
                "zh": mot_spec["zh"],
                "category": mot_spec["category"],
                "clip_name": mot_spec.get("clip_name"),
                "leave_chair": bool(mot_spec["leave_chair"]),
                "learn_first": bool(mot_spec["learn_first"]) and not skip_learn,
                "skip_monitor_learn": skip_learn,
                "variant": variant_str,
                "twisted_perfunctory": twisted,
                "visage_id": visage_id,
                "same_frame_sfx_id": vis_spec["sfx_id"],
            }

        allowed_suppressions = set(env["allow_idle_suppression"])
        exclude_groups = sorted(g for g in ledger.suppressed_idle_groups if g in allowed_suppressions)

        executed_zh = str(out_decomp["title"] if out_decomp is not None else mot_spec["zh"])
        ledger.record_choice_memory(
            choice_id,
            action_count_key if is_override else mot_spec["code"],
            mot_spec["code"],
            executed_zh,
            is_player_override=is_override,
        )

        return ModulatedEmbodiment(
            motion_code=mot_spec["code"],
            motion_spec=mot_spec,
            visage_id=vis_spec["visage_id"],
            visage_spec=vis_spec,
            eye_state=eye_state,
            twisted_perfunctory=twisted,
            skip_monitor_learn=skip_learn,
            dynamics={
                "speed": _clamp_float(speed, spd_lo, spd_hi),
                "intensity": _clamp_float(intensity, int_lo, int_hi),
                "elbowBias": elbow_bias,
            },
            desync_pause_ms=_clamp_int(desync_ms, ds_lo, ds_hi),
            exclude_idle_groups=exclude_groups,
            adaptation_tag=adaptation_tag,
            diegetic_attribution=diegetic_attr,
            momo_proprioceptive_brief="\n".join(f"- {b}" for b in brief_items),
            cast_causal_notes=cast_notes,
            requested_directive=out_req,
            decomposed_directive=out_decomp,
        )
