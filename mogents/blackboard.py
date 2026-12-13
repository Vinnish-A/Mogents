"""Three-Layer Epistemic Blackboard & Canonical Event Log.

Separates:
1. ObjectiveLedger: deterministic program facts & per-run random seed secrets (sole authority for C / Ω endings).
2. InferredLedger: soft relational & behavioral estimates updated via SemanticJudge proposals with evidence IDs.
3. EpistemicMask: per-character visibility filter so characters and events remain decoupled.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
import hashlib
import random
from typing import Any, Callable, Literal


@dataclass(frozen=True)
class WorldSecrets:
    """Deterministic per-run generated truths (never invented by the LLM)."""

    seed: int
    worn_digits: tuple[int, int, int, int]
    door_password: str
    cipher_rule_metaphor: str
    target_floor: int
    target_room: str
    target_room_cues: tuple[str, str, str]


def default_world_seed_generator(seed: int) -> WorldSecrets:
    """Pluggable baseline generator for 1F cipher & 3F-6F apartment cues.

    Keeps the exact puzzle formula swappable while guaranteeing deterministic coupling
    between stream clues, Q-box hints, and underworld door verification.
    """
    rng = random.Random(seed)
    digits = tuple(sorted(rng.sample(range(0, 10), 4)))
    # Deterministic per-seed ordering rule (pluggable when final PR #5 cipher math is locked)
    rule_kind = seed % 3
    if rule_kind == 0:
        # Reverse descending
        ordered = sorted(digits, reverse=True)
        metaphor = "磨损最狠的四个键里，从最大的数一路退到最小的数，就像下楼梯一样"
    elif rule_kind == 1:
        # Even digits ascending, then odd digits ascending
        evens = [d for d in digits if d % 2 == 0]
        odds = [d for d in digits if d % 2 == 1]
        ordered = evens + odds
        metaphor = "那四个掉漆的键，先按成双的，再按落单的，各自从小往大走"
    else:
        # Outer-to-inner (smallest, largest, second-smallest, second-largest)
        ordered = [digits[0], digits[3], digits[1], digits[2]]
        metaphor = "掉漆的四个数，先掐一头一尾，再按中间剩下的一小一大"

    password = "".join(str(d) for d in ordered)
    floor = rng.choice([3, 4, 5, 6])
    room_idx = rng.randint(5, 12)  # Mid-corridor rooms (per 16-room slab floor)
    room_code = f"{floor}{room_idx:02d}"

    cue_pool = [
        ("水房斜对面第三扇门，门口水表箱一直在往外渗水", "声控灯坏了，一走近就一明一暗地闪", "门框右上角贴着半张褪色的宽带催缴单"),
        ("靠近东侧楼梯口往里数第五间，门把手缠着旧胶布", "头顶灯泡钨丝发红，走廊踢脚线积着黑霉印", "门底缝里塞着没拆封的去年物业停水通知"),
        ("中段水房右手边第二户，铁纱门下半截锈穿了", "门口墙皮鼓起一大块，电表转盘停在零上", "猫眼被从里面拿深色纸糊死了"),
    ]
    cues = cue_pool[rng.randrange(len(cue_pool))]
    return WorldSecrets(
        seed=seed,
        worn_digits=digits,  # type: ignore[arg-type]
        door_password=password,
        cipher_rule_metaphor=metaphor,
        target_floor=floor,
        target_room=room_code,
        target_room_cues=cues,
    )


@dataclass
class ObjectiveLedger:
    """Strictly program-controlled objective game state."""

    secrets: WorldSecrets
    phase: str = "S1_WARM_UNEASE"  # S1_WARM_UNEASE | S2_FEAR_UNDER_RULES | S3_CALL_EMPTY_CHAIR | S4_TABLEMATE_SACRIFICE | S5_UNDERWORLD
    elapsed_sec: int = 0
    rooster_crowed: bool = False
    require_dual_opening_gate: bool = True  # Configurable: 180s + rooster dual gate vs single gate

    # Key objective story flags (PR #5)
    chair_empty: bool = False
    pen_dropped_once: bool = False
    pen_returned_first: bool = False
    pen_box_tipped: bool = False
    has_old_pen: bool = False

    qbox_unlocked_initial: bool = True
    qbox_requires_minigame: bool = False
    minigame_completed: bool = False

    watched_vod_868: bool = False
    paused_vod_868: bool = False
    kobayashi_ghost_online: bool = False
    cheese_call_failed: bool = False

    tablemate_active: bool = False
    permanent_promise_answer: str | None = None  # "accepted" | "rejected" | None
    kicked_and_reentered: bool = False
    sacrificed_ally: str | None = None
    visited_underworld: bool = False
    returned_pen_to_origin_host: bool = False

    # PR #20 branch, signal-word, stance & 1F progression flags
    qbox_solution_not_asked: bool = True
    momo_stance: str = "clingy_plea"  # clingy_plea | contract_stillness | alien_curiosity | shell_rejection
    agreed_signal_word: str | None = None
    knows_others_exiting: bool = False
    door_1f_first_try: bool = True
    non_true_rooms_entered: int = 0

    # Cross-run & anti-save-scum audit state (persisted across convenience reloads!)
    completed_ending_c_before: bool = False
    audit_asked_cipher_ever: bool = False
    audit_cipher_probe_turns: list[int] = field(default_factory=list)

    @property
    def opening_horror_unlocked(self) -> bool:
        if self.require_dual_opening_gate:
            return self.elapsed_sec >= 180 and self.rooster_crowed
        return self.rooster_crowed or self.elapsed_sec >= 180

    @property
    def qbox_available(self) -> bool:
        if not self.qbox_unlocked_initial:
            return False
        if self.qbox_requires_minigame and not self.minigame_completed:
            return False
        return True


@dataclass
class EvidenceRecord:
    turn_id: int
    field_name: str
    delta: Any
    reason: str


@dataclass
class InferredLedger:
    """Agent-inferred relational & behavioral estimates, traceable to player turns."""

    trust: dict[str, int] = field(
        default_factory=lambda: {"寞寞": 50, "芝士焗饭": 45, "27": 40, "夜航": 40, "小满": 45}
    )
    qbox_adoption: int = 50
    supernatural_skepticism: int = 50
    system_research: int = 20
    meme_deconstruct_count: int = 0
    warned_cheese: bool = False
    sincere_with_27: bool = False
    heeded_yehang: bool = False
    problem_17_ask_count: int = 0
    tablemate_evasion_count: int = 0
    player_announced_afk: bool = False
    known_player_facts: list[str] = field(default_factory=list)
    evidence_log: list[EvidenceRecord] = field(default_factory=list)

    def adjust_trust(self, actor: str, delta: int, *, turn_id: int, reason: str) -> None:
        if actor not in self.trust or delta == 0:
            return
        old = self.trust[actor]
        self.trust[actor] = max(0, min(100, old + delta))
        self.evidence_log.append(EvidenceRecord(turn_id=turn_id, field_name=f"trust.{actor}", delta=delta, reason=reason))

    def record_fact(self, fact: str, *, turn_id: int) -> None:
        cleaned = fact.strip()
        if cleaned and cleaned not in self.known_player_facts:
            self.known_player_facts.append(cleaned)
            self.evidence_log.append(EvidenceRecord(turn_id=turn_id, field_name="known_player_facts", delta=cleaned, reason="player_disclosed"))


@dataclass
class ActorRuntimeStatus:
    name: str
    present: bool = True
    alive: bool = True
    possessed: bool = False  # True when entity speaks through dead/trapped account (小林, post-call 芝士焗饭)
    visible_channels: tuple[str, ...] = ("public",)
    strain: int = 30  # 0-100 internal tension


@dataclass
class EventLogEntry:
    turn_id: int
    channel: str  # "public" | "dm:27" | "qbox" | "system"
    actor: str
    text: str
    tags: tuple[str, ...] = ()
    deleted: bool = False


class Blackboard:
    """Shared state store with epistemic masking, convenience checkpoints, and Ending C/Ω evaluators."""

    def __init__(
        self,
        seed: int = 1030,
        *,
        seed_generator: Callable[[int], WorldSecrets] = default_world_seed_generator,
        omega_requires_sacrifice: bool = False,
    ) -> None:
        self.turn_id: int = 0
        self.omega_requires_sacrifice = omega_requires_sacrifice
        self.objective = ObjectiveLedger(secrets=seed_generator(seed))
        self.inferred = InferredLedger()
        self.actors: dict[str, ActorRuntimeStatus] = {
            # Entity monitors the entire stream platform including private chats and Q-box
            "寞寞": ActorRuntimeStatus("寞寞", visible_channels=("public", "qbox", "dm:27", "dm:夜航")),
            "芝士焗饭": ActorRuntimeStatus("芝士焗饭", visible_channels=("public",), strain=40),
            "小满": ActorRuntimeStatus("小满", visible_channels=("public",), strain=35),
            "27": ActorRuntimeStatus("27", visible_channels=("public", "dm:27"), strain=82),
            "夜航": ActorRuntimeStatus("夜航", visible_channels=("public", "dm:夜航"), strain=25),
            "小林": ActorRuntimeStatus("小林", present=False, alive=False, possessed=True, visible_channels=("public",)),
        }
        self.event_log: list[EventLogEntry] = []
        self._audit_shadow_asked_cipher: bool = False
        self._audit_shadow_probes: list[int] = []

    def append_event(
        self,
        *,
        channel: str,
        actor: str,
        text: str,
        tags: tuple[str, ...] = (),
        deleted: bool = False,
    ) -> None:
        self.event_log.append(
            EventLogEntry(
                turn_id=self.turn_id,
                channel=channel,
                actor=actor,
                text=text,
                tags=tags,
                deleted=deleted,
            )
        )

    @property
    def tablemate_evasion_count(self) -> int:
        return self.inferred.tablemate_evasion_count

    @tablemate_evasion_count.setter
    def tablemate_evasion_count(self, value: int) -> None:
        self.inferred.tablemate_evasion_count = max(0, int(value))

    def record_room_entered(self, room_id: str) -> int:
        """Tracks non-true rooms entered in underworld exploration (PR #20)."""
        cleaned = str(room_id or "").strip()
        if cleaned and cleaned != self.objective.secrets.target_room:
            self.objective.non_true_rooms_entered += 1
        return self.objective.non_true_rooms_entered

    def mark_cipher_queried(self, reason: str = "cipher_query") -> None:
        """Irreversibly marks that the player asked for or probed the door cipher in this run."""
        self.objective.audit_asked_cipher_ever = True
        self.objective.qbox_solution_not_asked = False
        self._audit_shadow_asked_cipher = True
        if self.turn_id not in self.objective.audit_cipher_probe_turns:
            self.objective.audit_cipher_probe_turns.append(self.turn_id)
        if self.turn_id not in self._audit_shadow_probes:
            self._audit_shadow_probes.append(self.turn_id)
        self.append_event(channel="system", actor="audit", text=reason, tags=("cipher_audit",))

    def save_checkpoint(self) -> dict[str, Any]:
        """Convenience save before entering underworld (PR #5 §五)."""
        return {
            "turn_id": self.turn_id,
            "objective": deepcopy(self.objective),
            "inferred": deepcopy(self.inferred),
            "actors": deepcopy(self.actors),
            "event_log": deepcopy(self.event_log),
        }

    def restore_checkpoint(self, snapshot: dict[str, Any]) -> None:
        """Restores game state while preserving anti-save-scum cipher query audit flags."""
        self.turn_id = int(snapshot["turn_id"])
        self.objective = deepcopy(snapshot["objective"])
        self.inferred = deepcopy(snapshot["inferred"])
        self.actors = deepcopy(snapshot["actors"])
        self.event_log = deepcopy(snapshot["event_log"])
        # Critical invariant: asking for password then reloading MUST NOT unlock Ending Ω
        if self._audit_shadow_asked_cipher:
            self.objective.audit_asked_cipher_ever = True
            self.objective.qbox_solution_not_asked = False
            for tid in self._audit_shadow_probes:
                if tid not in self.objective.audit_cipher_probe_turns:
                    self.objective.audit_cipher_probe_turns.append(tid)

    def epistemic_view(self, actor_name: str, recent_limit: int = 8) -> dict[str, Any]:
        """Builds an epistemiologically filtered context snapshot for a specific character."""
        status = self.actors.get(actor_name)
        allowed_channels = set(status.visible_channels) if status else {"public"}

        visible_events = [
            f"[{e.channel}] {e.actor}: {e.text}"
            for e in self.event_log
            if e.channel in allowed_channels and (not e.deleted or actor_name in ("寞寞", "27"))
        ][-recent_limit:]

        trust_val = self.inferred.trust.get(actor_name, 45)
        if trust_val < 30:
            trust_band = "躲着"
        elif trust_val < 50:
            trust_band = "不熟"
        elif trust_val < 70:
            trust_band = "有点信"
        else:
            trust_band = "信得过"

        view: dict[str, Any] = {
            "actor": actor_name,
            "possessed": bool(status and status.possessed),
            "phase": self.objective.phase,
            "chair_empty": self.objective.chair_empty,
            "trust_band": trust_band,
            "recent_dialogue": visible_events,
        }
        if actor_name == "寞寞":
            view["known_player_facts"] = list(self.inferred.known_player_facts)
            view["player_has_old_pen"] = self.objective.has_old_pen
            view["visited_underworld"] = self.objective.visited_underworld
        return view

    def select_sacrifice_candidate(
        self,
        eligible_pool: tuple[str, ...] = ("夜航", "27"),
        min_trust: int = 65,
    ) -> str | None:
        """Deterministically evaluates if a living, non-possessed ally is willing to sacrifice (Ending C)."""
        if not (self.objective.has_old_pen and self.objective.kicked_and_reentered):
            return None
        best_actor: str | None = None
        best_score = -1
        for name in eligible_pool:
            st = self.actors.get(name)
            if not st or not st.alive or st.possessed or not st.present:
                continue
            t = self.inferred.trust.get(name, 0)
            if t >= min_trust and t > best_score:
                best_actor = name
                best_score = t
        return best_actor

    def verify_underworld_door(self, entered_code: str) -> Literal["omega_bright_space", "underworld_corridor", "locked"]:
        """Purely objective verification at 1F iron door (PR #5 §四 & §五)."""
        if entered_code.strip() != self.objective.secrets.door_password:
            self.objective.door_1f_first_try = False
            return "locked"
        omega_ok = (
            self.objective.completed_ending_c_before
            and not self.objective.audit_asked_cipher_ever
            and (not self.omega_requires_sacrifice or self.objective.sacrificed_ally is not None)
        )
        if omega_ok:
            return "omega_bright_space"
        return "underworld_corridor"

    def state_fingerprint(self) -> str:
        raw = f"{self.turn_id}:{self.objective.phase}:{self.objective.has_old_pen}:{self.objective.audit_asked_cipher_ever}"
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
