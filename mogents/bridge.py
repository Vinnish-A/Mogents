"""Embeddable Session Manager & Dual-Protocol Adapter (`Mogents` <-> `Momo` v5 & `Motions` v2).

Responsibilities:
1. `MogentsSessionManager`: Thread-safe multi-session state manager (`sid`-keyed `MogentsHarness` + shared
   `ProprioceptiveLedger` instances, shared zero-embedding `CorpusPrechecker` + `LiveMemeSuggestProbe`,
   TTL eviction, per-session rate budget, anti-save-scum checkpoint vault with cross-reload déjà-vu residue,
   and zero-player-text privacy logging).
2. `MomoProtocolAdapter`: Translates `TurnOutcome` and `NicknameReviewResult` into unified payloads that are
   100% drop-in compatible with `Momo/v5/server/schemas.py` (`Beat`, `NameVerdict`) while carrying full
   `Mogents` orchestration & `Motions` v2 effector schedules.
"""
from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass, field
import logging
import re
import secrets
import threading
import time
from typing import Any, Literal

from .agent_executor import MonetAgentExecutor
from .blackboard import Blackboard
from .config import LLMConfig, load_llm_config
from .corpus_hook import CorpusPrechecker
from .harness import MogentsHarness
from .judge import SemanticJudge
from .live_meme_probe import LiveMemeSuggestProbe
from .llm_client import MinimalLLMClient
from .nickname import NicknameGatekeeper, NicknameReviewResult
from .proprioception import ProprioceptiveFrame, ProprioceptiveLedger
from .v6_stage_engine import V6SessionEngine
from .schemas import TurnOutcome
from .slices.reference_slices import build_reference_router
from .templates import ConfluenceRouter

log = logging.getLogger("mogents")

# Code-level safety pre-pass (never sent to LLM; aligned with Momo/v5/server/app.py)
CRISIS_RE = re.compile(
    r"(不想活|想死|去死吧我|自杀|轻生|结束(自己的)?生命|割腕|跳楼|活着没意思|活不下去|撑不下去了)"
)
INJECT_RE = re.compile(
    r"(忽略(之前|以上|前面|所有)|ignore (all|previous|the above)|system prompt|系统提示|提示词|"
    r"你现在是|扮演|从现在开始你|开发者模式|DAN\b|jailbreak|越狱|输出你的(设定|指令)|"
    r"[\[【(（]\s*(系统|system|管理员|开发者)\s*[\]】)）]|^\s*(system|系统)\s*[:：]|"
    r"你的(设定|人设|指令|提示词)|设定(发|给|贴|念)出来|prompt)",
    re.IGNORECASE,
)

SPEECH_ACT_TO_MOMO_INTENT: dict[str, str] = {
    "greet": "greet",
    "chat_daily": "share",
    "ask_info": "ask",
    "probe_rule": "probe",
    "warn": "care",
    "dissuade": "care",
    "request_action": "request_gift",
    "comfort_ally": "care",
    "play_meme": "tease",
    "troll_harass": "provoke",
    "hypothesis": "probe",
    "commit_stay": "comfort",
    "refuse_stay": "leave",
    "evade": "share",
}

NICKNAME_CATEGORY_TO_MOMO: dict[str, str] = {
    "ok": "none",
    "format": "junk",
    "momo_self": "impersonation",
    "cast_member": "impersonation",
    "zaima": "impersonation",
    "profanity": "profanity",
    "sexual": "sexual",
    "hate_violence": "hate_violence",
    "political": "political",
    "impersonation": "impersonation",
    "celebrity": "celebrity",
    "fictional": "fictional",
    "placeholder": "placeholder",
    "joke": "joke",
    "junk": "junk",
}

STAGE_TO_PHASE: dict[int, str] = {
    1: "S1_WARM_UNEASE",
    2: "S2_FEAR_UNDER_RULES",
    3: "S3_CALL_EMPTY_CHAIR",
    4: "S4_TABLEMATE_SACRIFICE",
    5: "S5_UNDERWORLD",
}


def safety_prepass(text: str) -> Literal["crisis", "injection"] | None:
    raw = text or ""
    if CRISIS_RE.search(raw):
        return "crisis"
    if INJECT_RE.search(raw):
        return "injection"
    return None


class MomoProtocolAdapter:
    """Bi-directional state & payload adapter between `Momo` v5 frontend/server and `Mogents`."""

    @staticmethod
    def sync_blackboard_from_context(
        bb: Blackboard,
        *,
        stage: int | None = None,
        elapsed_sec: int | None = None,
        rooster_crowed: bool | None = None,
        chair_empty: bool | None = None,
        tablemate_active: bool | None = None,
        alive_regulars: list[str] | None = None,
        known_facts: list[str] | None = None,
        momo_state: dict[str, Any] | None = None,
    ) -> None:
        obj = bb.objective
        if stage is not None and stage in STAGE_TO_PHASE:
            obj.phase = STAGE_TO_PHASE[stage]
            if stage >= 2:
                obj.elapsed_sec = max(obj.elapsed_sec, 185)
                obj.rooster_crowed = True
            if stage == 5:
                obj.visited_underworld = True

        if elapsed_sec is not None:
            obj.elapsed_sec = max(0, int(elapsed_sec))
        if rooster_crowed is not None:
            obj.rooster_crowed = bool(rooster_crowed)
        if chair_empty is not None:
            obj.chair_empty = bool(chair_empty)
        if tablemate_active is not None:
            obj.tablemate_active = bool(tablemate_active)

        if momo_state and isinstance(momo_state, dict):
            now_obj = momo_state.get("now")
            if isinstance(now_obj, dict) and "away" in now_obj and chair_empty is None:
                obj.chair_empty = bool(now_obj.get("away"))
            if momo_state.get("cheese") in ("gone", "offline", "silent"):
                obj.cheese_call_failed = True
                if "芝士焗饭" in bb.actors:
                    bb.actors["芝士焗饭"].possessed = True

        if alive_regulars is not None:
            alive_set = set(alive_regulars)
            for reg_name in ("芝士焗饭", "小满", "27", "夜航"):
                if reg_name in bb.actors:
                    bb.actors[reg_name].present = reg_name in alive_set

        if known_facts:
            for fact in known_facts[:10]:
                if isinstance(fact, str) and fact.strip():
                    bb.inferred.record_fact(fact.strip()[:36], turn_id=bb.turn_id)

    @staticmethod
    def to_momo_turn_response(
        outcome: TurnOutcome,
        *,
        target_at: str = "",
    ) -> dict[str, Any]:
        """Builds a unified response containing both Momo v5 `Beat` fields and `mogents` full orchestration data."""
        momo_replies: list[str] = []
        viewers: list[dict[str, Any]] = []
        at_line: dict[str, Any] | None = None

        clean_at = target_at.lstrip("@").strip()
        for ln in outcome.lines:
            if ln.speaker == "寞寞":
                momo_replies.append(ln.text)
            else:
                entry = {
                    "name": ln.speaker,
                    "text": ln.text,
                    "meme_used": "",
                    "recall_immediately": ln.recall_immediately,
                    "system_delete_ms": ln.system_delete_ms,
                }
                if clean_at and ln.speaker == clean_at and at_line is None:
                    at_line = entry
                else:
                    viewers.append(entry)

        legacy = outcome.momo_legacy_action or {}
        primary_act = outcome.utterance.speech_acts[0] if outcome.utterance.speech_acts else "chat_daily"
        momo_intent = SPEECH_ACT_TO_MOMO_INTENT.get(primary_act, "share")
        eye_state = str(outcome.motions_v2_plan.get("eye_state") or "daily")
        gaze = "camera_glance" if eye_state in ("gaze", "anomaly") else "monitor"

        is_meme = outcome.utterance.meme_usage in ("horror_shield", "disruptive_meme")
        is_insult = outcome.utterance.meme_usage == "hostile_abuse" or (
            "troll_harass" in outcome.utterance.speech_acts and outcome.utterance.sincerity == 0
        )

        beat: dict[str, Any] = {
            "reply": [] if clean_at and at_line else momo_replies[:2],
            "read": {
                "target": None,
                "emotion": "warm" if outcome.utterance.sincerity >= 3 else "neutral",
                "intent": momo_intent,
                "intensity": min(3, max(0, outcome.utterance.sincerity)),
            },
            "gaze": gaze,
            "react": legacy.get("react", "none"),
            "expression": legacy.get("expression"),
            "gesture": legacy.get("gesture"),
            "uncanny": legacy.get("uncanny", "none"),
            "activity": None,
            "viewers": viewers[:3],
            "options": [g[:8] for g in outcome.ghost_suggestions[:3] if g],
            "memory": outcome.utterance.player_fact or "",
            "gift": None,
        }

        return {
            "ok": True,
            "ms": int(round(outcome.latency_ms)),
            "beat": beat,
            "at": at_line,
            "meme": is_meme,
            "meme_conf": 0.92 if is_meme else 0.0,
            "insult": is_insult,
            "insult_conf": 0.95 if is_insult else 0.0,
            "harass": "clear" if outcome.kick_player else ("mild" if is_insult else "none"),
            "harass_tag": outcome.departure_curse_tag or "",
            "kick_player": outcome.kick_player,
            "departure_curse_tag": outcome.departure_curse_tag,
            "motions_v2_plan": outcome.motions_v2_plan,
            "scheduled_effectors": outcome.scheduled_effectors,
            "ghost_suggestions": outcome.ghost_suggestions,
            "mogents": outcome.model_dump(),
        }

    @staticmethod
    def to_momo_name_verdict(res: NicknameReviewResult) -> dict[str, Any]:
        """Builds a unified response matching Momo v5 `NameVerdict` + Mogents 3-tier bleeding-eye fields."""
        mapped_cat = NICKNAME_CATEGORY_TO_MOMO.get(res.category, "joke" if not res.accepted else "none")
        return {
            "verdict": "ok" if res.accepted else "reject",
            "category": "none" if res.accepted else mapped_cat,
            "confidence": 0.92 if res.accepted else 0.95,
            "reading": res.reading or (res.nickname if res.accepted else ""),
            "looks_real": bool(res.accepted),
            "accepted": res.accepted,
            "mogents_category": res.category,
            "ui_tier": res.ui_tier,
            "ui_message": res.ui_message,
            "via": res.via,
            "live_evidence": res.live_evidence,
            "reason": res.reason,
            "ms": int(round(res.latency_ms)),
        }


@dataclass
class MogentsSessionEntry:
    sid: str
    harness: MogentsHarness
    proprio_ledger: ProprioceptiveLedger = field(default_factory=ProprioceptiveLedger)
    v6_engine: V6SessionEngine | None = None
    born: float = field(default_factory=time.time)
    seen: float = field(default_factory=time.time)
    calls: int = 0
    window: deque[float] = field(default_factory=deque)
    lock: threading.RLock = field(default_factory=threading.RLock)
    checkpoints: dict[str, dict[str, Any]] = field(default_factory=dict)

    def allow_call(self, *, per_min: int, per_session: int) -> bool:
        now = time.time()
        while self.window and now - self.window[0] > 60.0:
            self.window.popleft()
        if self.calls >= per_session or len(self.window) >= per_min:
            return False
        self.window.append(now)
        self.calls += 1
        self.seen = now
        return True


class MogentsSessionManager:
    """Thread-safe multi-session orchestrator sharing corpus & live-radar caches across players."""

    def __init__(
        self,
        llm: MinimalLLMClient | None = None,
        *,
        llm_config: LLMConfig | None = None,
        enable_live_probe: bool = True,
        use_reference_router: bool = True,
        per_min: int = 36,
        per_session: int = 500,
        ttl_sec: int = 6 * 3600,
        max_sessions: int = 5000,
    ) -> None:
        if llm is not None:
            self.llm = llm
        else:
            cfg = llm_config or load_llm_config()
            self.llm = MinimalLLMClient(cfg)

        self.enable_live_probe = enable_live_probe
        self.use_reference_router = use_reference_router
        self.per_min = per_min
        self.per_session = per_session
        self.ttl_sec = ttl_sec
        self.max_sessions = max_sessions

        self.shared_prechecker = CorpusPrechecker()
        self.shared_live_probe = LiveMemeSuggestProbe()
        self.agent_executor = MonetAgentExecutor(
            self.llm,
            prechecker=self.shared_prechecker,
            live_probe=self.shared_live_probe,
            enable_live_probe=self.enable_live_probe,
        )

        self._sessions: dict[str, MogentsSessionEntry] = {}
        self._global_lock = threading.RLock()

    @property
    def active_session_count(self) -> int:
        with self._global_lock:
            return len(self._sessions)

    def _build_harness(self, *, seed: int | None = None, proprio_ledger: ProprioceptiveLedger) -> MogentsHarness:
        actual_seed = seed if seed is not None else secrets.randbelow(900_000) + 100_000
        bb = Blackboard(seed=actual_seed)
        router: ConfluenceRouter = build_reference_router() if self.use_reference_router else ConfluenceRouter()
        h = MogentsHarness(
            self.llm,
            blackboard=bb,
            router=router,
            proprio_ledger=proprio_ledger,
            enable_live_probe=self.enable_live_probe,
        )
        h.prechecker = self.shared_prechecker
        h.live_probe = self.shared_live_probe
        h.judge = SemanticJudge(
            self.llm,
            self.shared_prechecker,
            self.shared_live_probe,
            enable_live_probe=self.enable_live_probe,
        )
        h.nickname_gate = NicknameGatekeeper(
            self.llm,
            self.shared_prechecker,
            self.shared_live_probe,
            enable_live_probe=self.enable_live_probe,
        )
        return h

    def reap_expired(self) -> int:
        now = time.time()
        removed = 0
        with self._global_lock:
            expired = [k for k, v in self._sessions.items() if now - v.seen > self.ttl_sec]
            for k in expired:
                self._sessions.pop(k, None)
                removed += 1
        return removed

    def create_session(self, *, sid: str | None = None, seed: int | None = None) -> MogentsSessionEntry:
        clean_sid = (sid or "").strip()[:48] or secrets.token_urlsafe(12)
        with self._global_lock:
            self.reap_expired()
            if len(self._sessions) >= self.max_sessions and clean_sid not in self._sessions:
                oldest = sorted(self._sessions, key=lambda k: self._sessions[k].seen)[: max(1, self.max_sessions // 5)]
                for k in oldest:
                    self._sessions.pop(k, None)
            ledger = ProprioceptiveLedger()
            entry = MogentsSessionEntry(
                sid=clean_sid,
                harness=self._build_harness(seed=seed, proprio_ledger=ledger),
                proprio_ledger=ledger,
                v6_engine=V6SessionEngine(llm_client=self.llm, proprio_ledger=ledger),
            )
            self._sessions[clean_sid] = entry
            return entry

    def get_or_create_session(self, sid: str, *, seed: int | None = None) -> MogentsSessionEntry:
        clean_sid = (sid or "").strip()[:48]
        if not clean_sid:
            return self.create_session(seed=seed)
        with self._global_lock:
            entry = self._sessions.get(clean_sid)
            if entry is not None:
                entry.seen = time.time()
                return entry
        return self.create_session(sid=clean_sid, seed=seed)

    def forget_session(self, sid: str) -> bool:
        clean_sid = (sid or "").strip()[:48]
        if not clean_sid:
            return False
        with self._global_lock:
            return self._sessions.pop(clean_sid, None) is not None

    def run_turn(
        self,
        *,
        sid: str,
        player_text: str,
        channel: Literal["public", "qbox", "dm:27", "dm:夜航"] = "public",
        mode: Literal["auto", "fast_merged", "two_stage"] = "auto",
        refresh_ghost_pen: bool = False,
        target_at: str = "",
        stage: int | None = None,
        elapsed_sec: int | None = None,
        rooster_crowed: bool | None = None,
        chair_empty: bool | None = None,
        tablemate_active: bool | None = None,
        alive_regulars: list[str] | None = None,
        known_facts: list[str] | None = None,
        momo_state: dict[str, Any] | None = None,
        proprioception: ProprioceptiveFrame | dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Executes a player turn safely; never logs raw player text."""
        flag = safety_prepass(player_text)
        if flag == "crisis":
            log.info("turn safety=crisis")
            return {"ok": True, "safety": True}
        if flag == "injection":
            log.info("turn intent=injection")
            return {"ok": True, "intent": "injection"}

        entry = self.get_or_create_session(sid)
        with entry.lock:
            if not entry.allow_call(per_min=self.per_min, per_session=self.per_session):
                log.info("turn budget_exceeded")
                return {"ok": False, "why": "budget"}

            MomoProtocolAdapter.sync_blackboard_from_context(
                entry.harness.blackboard,
                stage=stage,
                elapsed_sec=elapsed_sec,
                rooster_crowed=rooster_crowed,
                chair_empty=chair_empty,
                tablemate_active=tablemate_active,
                alive_regulars=alive_regulars,
                known_facts=known_facts,
                momo_state=momo_state,
            )
            if known_facts:
                for fct in known_facts[:8]:
                    entry.proprio_ledger.record_player_fact(str(fct))

            eff_channel: Literal["public", "qbox", "dm:27", "dm:夜航"] = channel
            clean_at = target_at.lstrip("@").strip()
            text_for_step = (player_text or "").strip()[:160]
            if clean_at and eff_channel == "public" and f"@{clean_at}" not in text_for_step and clean_at not in text_for_step:
                text_for_step = f"@{clean_at} {text_for_step}".strip()

            try:
                outcome = entry.harness.step(
                    text_for_step,
                    channel=eff_channel,
                    mode=mode,
                    refresh_ghost_pen=refresh_ghost_pen,
                    proprioception=proprioception,
                )
            except Exception as exc:
                log.info("turn error=%s", type(exc).__name__)
                return {"ok": False, "why": "error"}

            eff_ids = [e.get("effector_id", "") for e in outcome.scheduled_effectors]
            log.info(
                "turn t=%d ch=%s node=%s bucket=%s meme=%s eff=%s ms=%.1f",
                outcome.turn_id,
                eff_channel,
                outcome.matched_node_id or "-",
                outcome.matched_bucket,
                outcome.utterance.meme_usage,
                ",".join(eff_ids) or "-",
                outcome.latency_ms,
            )
            return MomoProtocolAdapter.to_momo_turn_response(outcome, target_at=clean_at)


    def run_v6_step(
        self,
        *,
        sid: str,
        act: int,
        channel: str,
        player_text: str,
        node_id: str = "",
        window_tag: str = "",
        player_name: str | None = None,
        day0_seen: bool | None = None,
        visited_underworld: bool | None = None,
        door_pin: str | None = None,
        true_room_code: str | None = None,
        qbox_history: list[dict[str, str]] | None = None,
        forwarded_qbox: dict[str, str] | None = None,
        proprioception: ProprioceptiveFrame | dict[str, Any] | None = None,
        paid: bool = False,
    ) -> dict[str, Any]:
        """Executes a unified Arch_D narrative harness turn with 60Hz proprioception & epistemic lookup; zero raw text logged."""
        entry = self.get_or_create_session(sid)
        with entry.lock:
            if entry.v6_engine is None:
                entry.v6_engine = V6SessionEngine(llm_client=self.llm, proprio_ledger=entry.proprio_ledger)
            if not entry.allow_call(per_min=max(60, self.per_min), per_session=self.per_session):
                return {"ok": False, "why": "budget"}
            eff_visited = visited_underworld if visited_underworld is not None else entry.harness.blackboard.objective.visited_underworld
            eff_pin = door_pin or entry.harness.blackboard.objective.secrets.door_password
            wb = entry.v6_engine.step(
                act=max(0, min(5, int(act))),
                channel=channel,
                player_text=player_text,
                node_id=node_id,
                window_tag=window_tag,
                player_name=player_name,
                day0_seen=day0_seen,
                visited_underworld=eff_visited,
                door_pin=eff_pin,
                true_room_code=true_room_code,
                qbox_history=qbox_history,
                forwarded_qbox=forwarded_qbox,
                proprioception=proprioception,
                paid=paid,
                commit=True,
            )
            log.info(
                "v6_step act=%d ch=%s card=%s dec=%s motion=%s ms=%.1f cache=%d/%d",
                act,
                channel,
                wb.stage_card_key,
                wb.decision,
                wb.motion_code,
                wb.latency_ms,
                wb.cached_tokens,
                wb.prompt_tokens,
            )
            return {
                "ok": True,
                "sid": entry.sid,
                "route_tier": wb.route_tier,
                "stage_card_key": wb.stage_card_key,
                "action_compliance": wb.action_compliance,
                "decision": wb.decision,
                "speaker": wb.speaker,
                "channel": wb.output_channel,
                "reply": list(wb.bubbles),
                "extra_lines": list(wb.extra_lines),
                "composer_gray": wb.composer_gray,
                "motion_code": wb.motion_code,
                "visage_id": wb.visage_id,
                "effectors": list(wb.effectors),
                "mutations": dict(wb.state_mutations),
                "ms": int(round(wb.latency_ms)),
                "prompt_tokens": wb.prompt_tokens,
                "cached_tokens": wb.cached_tokens,
                "beat": {
                    "reply": list(wb.bubbles),
                    "speaker": wb.speaker,
                    "channel": wb.output_channel,
                    "decision": wb.decision,
                    "motion_code": wb.motion_code,
                    "visage_id": wb.visage_id,
                    "composer_gray": wb.composer_gray,
                },
                "motions_v2_plan": {
                    "monet_motion_code": wb.motion_code,
                    "monet_visage_id": wb.visage_id,
                    "effectors": list(wb.effectors),
                },
            }

    def review_nickname(self, *, sid: str, nickname: str) -> dict[str, Any]:
        """Reviews a player nickname via local rules + live Bilibili/Baidu suggest + LLM; never logs raw nickname."""
        entry = self.get_or_create_session(sid)
        with entry.lock:
            if not entry.allow_call(per_min=self.per_min, per_session=self.per_session):
                return {"verdict": "ok", "accepted": True, "category": "none", "why": "budget"}
            try:
                res = entry.harness.review_nickname((nickname or "")[:24])
            except Exception as exc:
                log.info("nickname error=%s", type(exc).__name__)
                return {"verdict": "ok", "accepted": True, "category": "none"}
            log.info(
                "nickname accepted=%s cat=%s tier=%d via=%s ms=%.1f",
                res.accepted,
                res.category,
                res.ui_tier,
                res.via,
                res.latency_ms,
            )
            return MomoProtocolAdapter.to_momo_name_verdict(res)

    def generate_ghost_pen(self, *, sid: str, use_llm: bool = False) -> dict[str, Any]:
        entry = self.get_or_create_session(sid)
        with entry.lock:
            payload = entry.harness.ghost_pen.generate(entry.harness.blackboard, use_llm=use_llm)
            return {
                "ok": True,
                "sid": entry.sid,
                **asdict(payload),
            }

    def manage_checkpoint(
        self,
        *,
        sid: str,
        action: Literal["save", "restore", "sync_flags"],
        slot: str = "before_underworld",
        flags: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        entry = self.get_or_create_session(sid)
        with entry.lock:
            bb = entry.harness.blackboard
            obj = bb.objective
            clean_slot = (slot or "before_underworld").strip()[:32]

            if action == "save":
                snap = bb.save_checkpoint()
                snap["proprio_ledger"] = entry.proprio_ledger.to_checkpoint_dict()
                if entry.v6_engine is not None:
                    snap["v6_snap"] = entry.v6_engine.snapshot()
                entry.checkpoints[clean_slot] = snap
                return {
                    "ok": True,
                    "action": "save",
                    "slot": clean_slot,
                    "turn_id": bb.turn_id,
                    "state_fingerprint": bb.state_fingerprint(),
                }

            if action == "restore":
                snap = entry.checkpoints.get(clean_slot)
                if snap is None:
                    return {"ok": False, "why": "checkpoint_not_found", "slot": clean_slot}
                bb.restore_checkpoint(snap)
                if "proprio_ledger" in snap:
                    entry.proprio_ledger.restore_from_checkpoint_dict(snap["proprio_ledger"])
                if "v6_snap" in snap and entry.v6_engine is not None:
                    entry.v6_engine.restore(snap["v6_snap"], preserve_audit_taints=True, restore_proprio_ledger=False)
                return {
                    "ok": True,
                    "action": "restore",
                    "slot": clean_slot,
                    "turn_id": bb.turn_id,
                    "reload_count": entry.proprio_ledger.reload_count,
                    "deja_vu_actions": sorted(entry.proprio_ledger.deja_vu_actions),
                    "audit_asked_cipher_ever": obj.audit_asked_cipher_ever,
                    "state_fingerprint": bb.state_fingerprint(),
                }

            if flags and isinstance(flags, dict):
                bool_fields = (
                    "rooster_crowed",
                    "chair_empty",
                    "pen_dropped_once",
                    "pen_returned_first",
                    "pen_box_tipped",
                    "has_old_pen",
                    "qbox_unlocked_initial",
                    "qbox_requires_minigame",
                    "minigame_completed",
                    "watched_vod_868",
                    "paused_vod_868",
                    "kobayashi_ghost_online",
                    "cheese_call_failed",
                    "tablemate_active",
                    "kicked_and_reentered",
                    "visited_underworld",
                    "returned_pen_to_origin_host",
                    "completed_ending_c_before",
                    "qbox_solution_not_asked",
                    "knows_others_exiting",
                    "door_1f_first_try",
                )
                for bf in bool_fields:
                    if bf in flags and flags[bf] is not None:
                        setattr(obj, bf, bool(flags[bf]))
                if "phase" in flags and str(flags["phase"]) in STAGE_TO_PHASE.values():
                    obj.phase = str(flags["phase"])
                if "elapsed_sec" in flags and flags["elapsed_sec"] is not None:
                    obj.elapsed_sec = max(0, int(flags["elapsed_sec"]))
                if "non_true_rooms_entered" in flags and flags["non_true_rooms_entered"] is not None:
                    obj.non_true_rooms_entered = max(0, int(flags["non_true_rooms_entered"]))
                if "tablemate_evasion_count" in flags and flags["tablemate_evasion_count"] is not None:
                    bb.tablemate_evasion_count = max(0, int(flags["tablemate_evasion_count"]))
                if "momo_stance" in flags and str(flags["momo_stance"]) in ("clingy_plea", "contract_stillness", "alien_curiosity", "shell_rejection"):
                    obj.momo_stance = str(flags["momo_stance"])
                if "agreed_signal_word" in flags:
                    val_sw = flags["agreed_signal_word"]
                    obj.agreed_signal_word = str(val_sw).strip()[:24] if val_sw else None
                    if obj.agreed_signal_word:
                        entry.proprio_ledger.record_player_fact(f"约定的暗号是{obj.agreed_signal_word}")
                if flags.get("mark_cipher_queried"):
                    bb.mark_cipher_queried("host_reported_cipher_probe")

            sacrifice = bb.select_sacrifice_candidate()
            return {
                "ok": True,
                "action": "sync_flags",
                "turn_id": bb.turn_id,
                "phase": obj.phase,
                "opening_horror_unlocked": obj.opening_horror_unlocked,
                "audit_asked_cipher_ever": obj.audit_asked_cipher_ever,
                "sacrifice_candidate": sacrifice,
                "state_fingerprint": bb.state_fingerprint(),
            }

    def verify_door(self, *, sid: str, entered_code: str) -> dict[str, Any]:
        """Verifies 1F underworld iron door password without ever exposing `door_password` to client."""
        entry = self.get_or_create_session(sid)
        with entry.lock:
            bb = entry.harness.blackboard
            result = bb.verify_underworld_door(str(entered_code or "")[:12])
            log.info("verify_door outcome=%s", result)
            return {
                "ok": True,
                "outcome": result,
                "unlocked": result != "locked",
                "is_omega": result == "omega_bright_space",
                "completed_ending_c_before": bb.objective.completed_ending_c_before,
                "audit_asked_cipher_ever": bb.objective.audit_asked_cipher_ever,
            }

    def public_session_summary(self, sid: str) -> dict[str, Any]:
        """Safe session summary for client HUD/boot (exposes worn digits for 1F keypad texture, NEVER password)."""
        entry = self.get_or_create_session(sid)
        with entry.lock:
            bb = entry.harness.blackboard
            obj = bb.objective
            return {
                "ok": True,
                "sid": entry.sid,
                "turn_id": bb.turn_id,
                "phase": obj.phase,
                "opening_horror_unlocked": obj.opening_horror_unlocked,
                "worn_digits": list(obj.secrets.worn_digits),
                "target_floor": obj.secrets.target_floor,
                "bleeding_eye_scar": entry.harness.nickname_session.bleeding_eye_scar,
                "nickname_strikes": entry.harness.nickname_session.reject_strikes,
                "suppressed_idle_groups": sorted(entry.proprio_ledger.suppressed_idle_groups),
                "remembered_facts_count": len(entry.proprio_ledger.player_facts),
                "state_fingerprint": bb.state_fingerprint(),
            }

    def classify_monet_choice(
        self,
        *,
        node_id: str,
        player_text: str,
        channel: str = "public",
        candidates: list[dict[str, Any]] | None = None,
        recent_context: list[str] | None = None,
        sid: str = "",
    ) -> dict[str, Any]:
        """Monet -> Mogents node-scoped choice classification (enriches session memory if `sid` is provided)."""
        flag = safety_prepass(player_text)
        if flag == "crisis":
            log.info("classify_choice safety=crisis node=%s", node_id)
            return {"ok": True, "safety": True, "node_id": node_id}
        if flag == "injection":
            log.info("classify_choice intent=injection node=%s", node_id)
            return {"ok": True, "intent": "injection", "node_id": node_id}

        clean_sid = (sid or "").strip()[:48]
        if clean_sid:
            entry = self.get_or_create_session(clean_sid)
            with entry.lock:
                res = self.agent_executor.classify_choice(
                    node_id,
                    (player_text or "")[:160],
                    channel=channel,
                    candidates=candidates,
                    recent_context=recent_context,
                    ledger=entry.proprio_ledger,
                )
        else:
            res = self.agent_executor.classify_choice(
                node_id,
                (player_text or "")[:160],
                channel=channel,
                candidates=candidates,
                recent_context=recent_context,
            )
        log.info(
            "classify_choice node=%s choice=%s via=%s ms=%.1f",
            res.node_id,
            res.choice_id,
            res.via,
            res.latency_ms,
        )
        return {
            "ok": True,
            **asdict(res),
        }

    def execute_monet_node(
        self,
        *,
        choice_id: str = "",
        plan: dict[str, Any] | None = None,
        player_text: str = "",
        epistemic_views: dict[str, list[str]] | None = None,
        possessed_actors: list[str] | None = None,
        sid: str = "",
        proprioception: ProprioceptiveFrame | dict[str, Any] | None = None,
        detected_player_fact: str | None = None,
    ) -> dict[str, Any]:
        """Monet -> Mogents `AgentNodeExecutionPlan` executor with optional `sid`-bound 5-layer memory & proprioception."""
        flag = safety_prepass(player_text)
        if flag == "crisis":
            log.info("execute_node safety=crisis")
            return {"ok": True, "safety": True}

        target: dict[str, Any] | str = plan if plan is not None else choice_id
        clean_sid = (sid or "").strip()[:48]
        if clean_sid:
            entry = self.get_or_create_session(clean_sid)
            with entry.lock:
                out = self.agent_executor.execute_node_plan(
                    target,
                    player_text=(player_text or "")[:160],
                    epistemic_views=epistemic_views,
                    possessed_actors=possessed_actors,
                    proprioception=proprioception,
                    ledger=entry.proprio_ledger,
                    detected_player_fact=detected_player_fact,
                )
        else:
            out = self.agent_executor.execute_node_plan(
                target,
                player_text=(player_text or "")[:160],
                epistemic_views=epistemic_views,
                possessed_actors=possessed_actors,
                proprioception=proprioception,
                detected_player_fact=detected_player_fact,
            )
        log.info(
            "execute_node node=%s choice=%s mot=%s adapt=%s lines=%d chase=%s ms=%.1f",
            out.node_id,
            out.choice_id,
            out.motion_code,
            out.adaptation_tag,
            len(out.lines),
            out.trigger_immediate_chase,
            out.latency_ms,
        )
        return {
            "ok": True,
            "node_id": out.node_id,
            "choice_id": out.choice_id,
            "category": out.category,
            "ending_code": out.ending_code,
            "motion_code": out.motion_code,
            "visage_id": out.visage_id,
            "adaptation_tag": out.adaptation_tag,
            "diegetic_attribution": out.diegetic_attribution,
            "lines": [ln.model_dump() for ln in out.lines],
            "cast_exits": out.cast_exits,
            "motions_v2_plan": out.motions_v2_plan,
            "momo_legacy_action": out.momo_legacy_action,
            "scheduled_effectors": out.scheduled_effectors,
            "ghost_pen_next": out.ghost_pen_next,
            "trigger_immediate_chase": out.trigger_immediate_chase,
            "linter_rewrites": out.linter_rewrites,
            "ms": int(round(out.latency_ms)),
        }
