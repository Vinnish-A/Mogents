"""Minimal Non-Coding Narrative Harness (`MogentsHarness`) with Live Meme Radar, Proprioception & Session Memory."""
from __future__ import annotations

import time
from typing import Any, Literal

from .agent_executor import _coerce_proprioceptive_frame
from .blackboard import Blackboard
from .corpus_hook import CorpusPrechecker
from .linter import ChineseSurfaceLinter
from .live_meme_probe import LiveMemeSuggestProbe
from .llm_client import MinimalLLMClient
from .nickname import NicknameGatekeeper, NicknameReviewResult, NicknameSessionState
from .proprioception import (
    ProprioceptiveFrame,
    ProprioceptiveLedger,
)
from .schemas import (
    CharacterLine,
    EmbodiedIntent,
    TurnOutcome,
    UtteranceState,
)
from .systems.action_requests import (
    is_unmapped_action_demand,
    match_player_action_request,
)
from .systems.anti_deconstruct import AntiDeconstructDirector, mocks_ritual
from .questions import probe
from .v6_stage_engine import V6SessionEngine
from .systems.ghost_pen import GhostPenEngine
from .systems.motion_bridge import MotionBridge
from .systems.silence_arbiter import SilenceAndAnomalyArbiter
from .systems.small_model_decomposer import SmallModelMotionDecomposer

class MogentsHarness:
    """Minimal orchestration runtime connecting Live Meme Radar, Judge, Proprioception, Memory Ledger & Blackboard."""

    def __init__(
        self,
        llm: MinimalLLMClient,
        *,
        blackboard: Blackboard | None = None,
        proprio_ledger: ProprioceptiveLedger | None = None,
        enable_live_probe: bool = True,
    ) -> None:
        self.llm = llm
        self.blackboard = blackboard or Blackboard()
        self.proprio_ledger = proprio_ledger if proprio_ledger is not None else ProprioceptiveLedger()
        self.prechecker = CorpusPrechecker()
        self.live_probe = LiveMemeSuggestProbe()
        self.enable_live_probe = enable_live_probe
        self.nickname_gate = NicknameGatekeeper(llm, self.prechecker, self.live_probe, enable_live_probe=enable_live_probe)
        self.nickname_session = NicknameSessionState()
        self.anti_deconstruct = AntiDeconstructDirector()
        self.linter = ChineseSurfaceLinter()
        self.stage = V6SessionEngine(llm_client=llm, proprio_ledger=self.proprio_ledger)
        self.ghost_pen = GhostPenEngine(llm)
        self.arbiter = SilenceAndAnomalyArbiter()
        self.motion_decomposer = SmallModelMotionDecomposer(llm)

    def review_nickname(self, nickname: str) -> NicknameReviewResult:
        return self.nickname_gate.review(nickname, self.nickname_session)

    def step(
        self,
        player_text: str,
        *,
        channel: Literal["public", "qbox", "dm:27", "dm:夜航"] = "public",
        refresh_ghost_pen: bool = False,
        proprioception: ProprioceptiveFrame | dict[str, Any] | None = None,
    ) -> TurnOutcome:
        t0 = time.perf_counter()
        bb = self.blackboard
        frame = _coerce_proprioceptive_frame(proprioception)
        self.proprio_ledger.sync_from_frame(frame)
        self.proprio_ledger.observe_player_utterance(player_text)

        bb.turn_id += 1
        bb.append_event(channel=channel, actor="玩家", text=player_text)

        if channel == "public" and self.arbiter.should_total_silence(bb):
            empty_u = UtteranceState(targets=["寞寞"], speech_acts=["chat_daily"])
            ghost = self.ghost_pen.generate(bb, use_llm=False).candidates if refresh_ghost_pen else []
            return TurnOutcome(
                turn_id=bb.turn_id,
                confluence_action="silent_gate",
                utterance=empty_u,
                ghost_suggestions=ghost,
                state_deltas=["chair_empty_total_silence"],
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            )

        if channel != "public" or probe(player_text)[0] or mocks_ritual(player_text):
            return self._stage_turn(player_text, channel, frame, refresh_ghost_pen)

        if not bb.objective.tablemate_active:
            plan = self.plan_action(player_text, refresh_ghost_pen=refresh_ghost_pen)
            if plan is not None:
                return plan
        return self._stage_turn(player_text, channel, frame, refresh_ghost_pen)

    def plan_action(self, player_text: str, *, refresh_ghost_pen: bool = False) -> TurnOutcome | None:
        """Compile an action only; callers decide if an action may play in this window."""
        t0 = time.perf_counter()
        bb = self.blackboard
        state_deltas: list[str] = []
        linter_rewrites: list[str] = []
        act_match = match_player_action_request(player_text, bb, allow_generic_fallback=False)
        if act_match is None and is_unmapped_action_demand(player_text):
            sm_res = self.motion_decomposer.decompose(player_text, bb)
            if sm_res is not None:
                decomp, sm_line, sm_embodied = sm_res
                is_anom = bb.objective.phase in ("S3_CALL_EMPTY_CHAIR", "S4_TABLEMATE_SACRIFICE", "S5_UNDERWORLD")
                variant = "anomaly" if is_anom else "normal"
                decomp_dir = decomp.to_decomposed_directive(variant=variant)
                dkey = f"decomp:{decomp_dir.get('title', 'custom')}"
                prev_cnt = self.proprio_ledger.performed_actions_count.get(dkey, 0)
                skip_learn = prev_cnt >= 1 or dkey in self.proprio_ledger.deja_vu_actions
                if skip_learn:
                    decomp_dir["skip_monitor_learn"] = True
                    decomp_dir["learn_first"] = False
                u_sm = UtteranceState(
                    targets=["寞寞"],
                    speech_acts=["request_action"],
                    requested_action=decomp_dir["id"],
                    sincerity=2,
                )
                sm_lines: list[CharacterLine] = []
                diag = self.linter.clean_line(sm_line.text, actor_name="寞寞")
                if diag.violations:
                    linter_rewrites.extend(f"寞寞:{v}" for v in diag.violations)
                if diag.cleaned:
                    cl = CharacterLine(speaker="寞寞", text=diag.cleaned, channel="public")
                    self.arbiter.post_process_line(cl, bb)
                    sm_lines.append(cl)
                self.proprio_ledger.record_choice_memory(
                    "system.decomposed_action",
                    dkey,
                    "M01",
                    str(decomp_dir.get("title", "自定义动作")),
                    is_player_override=True,
                )
                self.proprio_ledger.record_turn_dialogue(
                    player_text=player_text,
                    input_channel="public",
                    lines=sm_lines,
                )
                ghosts = self.ghost_pen.generate(bb, use_llm=False).candidates if refresh_ghost_pen else []
                state_deltas.append(f"decomposed_action:{len(decomp_dir['breakdowns'])}b:5ch:{variant}")
                return TurnOutcome(
                    turn_id=bb.turn_id,
                    matched_node_id="system:small_model_parallel_decomposer",
                    matched_bucket=decomp_dir["id"],
                    confluence_action="soft_absorb",
                    utterance=u_sm,
                    lines=sm_lines,
                    momo_legacy_action=MotionBridge.to_momo_legacy(sm_embodied),
                    motions_v2_plan=MotionBridge.to_motions_v2(
                        sm_embodied,
                        preempt_reason="player_request_parallel_decomposed",
                        decomposed_action=decomp_dir,
                        skip_monitor_learn=skip_learn,
                        exclude_idle_groups=sorted(self.proprio_ledger.suppressed_idle_groups),
                    ),
                    ghost_suggestions=ghosts,
                    linter_rewrites=linter_rewrites,
                    state_deltas=state_deltas,
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                )
            act_match = match_player_action_request(player_text, bb, allow_generic_fallback=True)
        if act_match is not None:
            req_dir = act_match.to_plan_directive()
            code = act_match.spec.code
            is_fb = bool(act_match.is_fallback)
            prev_cnt = 0 if is_fb else self.proprio_ledger.performed_actions_count.get(code, 0)
            in_deja_vu = (not is_fb) and (code in self.proprio_ledger.deja_vu_actions)
            skip_learn = prev_cnt >= 1 or in_deja_vu
            dynamics: dict[str, Any] = {"speed": 1.0, "intensity": 1.0, "elbowBias": "natural"}
            eff_embodied = act_match.embodied
            raw_reply = act_match.momo_line.text if act_match.momo_line else ""

            if not is_fb and prev_cnt == 0 and in_deja_vu:
                dynamics = {"speed": 1.16, "intensity": 1.0, "elbowBias": "natural"}
                raw_reply = "咦 这动作没练过怎么手自己就比出来了"
            elif not is_fb and prev_cnt == 1:
                dynamics = {"speed": 1.24, "intensity": 0.86, "elbowBias": "natural"}
                raw_reply = "刚不才给你比划过一遍吗 怎么还要看"
            elif not is_fb and prev_cnt >= 2:
                dynamics = {"speed": 1.32, "intensity": 0.56, "elbowBias": "tucked"}
                eff_embodied = EmbodiedIntent(
                    eye_state="anomaly" if bb.objective.opening_horror_unlocked else "gaze",
                    react="none",
                    face="curious",
                    face_weight=0.5,
                    uncanny="pen_stop",
                    desync_pause_ms=320,
                )
                raw_reply = f"第{prev_cnt + 1}遍了 你一直试这个想看什么"

            u_act = UtteranceState(
                targets=["寞寞"],
                speech_acts=["request_action"],
                requested_action=act_match.spec.plan_id,
                sincerity=2,
            )
            act_lines: list[CharacterLine] = []
            if raw_reply:
                diag = self.linter.clean_line(raw_reply, actor_name="寞寞")
                if diag.violations:
                    linter_rewrites.extend(f"寞寞:{v}" for v in diag.violations)
                if diag.cleaned:
                    cl = CharacterLine(speaker="寞寞", text=diag.cleaned, channel="public")
                    self.arbiter.post_process_line(cl, bb)
                    act_lines.append(cl)
            if not is_fb:
                self.proprio_ledger.record_choice_memory(
                    "system.action_request",
                    code,
                    code,
                    act_match.spec.zh,
                    is_player_override=True,
                )
            self.proprio_ledger.record_turn_dialogue(
                player_text=player_text,
                input_channel="public",
                lines=act_lines,
            )
            ghosts = self.ghost_pen.generate(bb, use_llm=False).candidates if refresh_ghost_pen else []
            state_deltas.append(f"requested_action:{code}:{act_match.variant}:rep={prev_cnt}")
            return TurnOutcome(
                turn_id=bb.turn_id,
                matched_node_id="system:player_action_request",
                matched_bucket=act_match.spec.plan_id,
                confluence_action="soft_absorb",
                utterance=u_act,
                lines=act_lines,
                momo_legacy_action=MotionBridge.to_momo_legacy(eff_embodied),
                motions_v2_plan=MotionBridge.to_motions_v2(
                    eff_embodied,
                    preempt_reason=f"player_request_{code.lower()}",
                    requested_action=req_dir,
                    dynamics=dynamics,
                    skip_monitor_learn=skip_learn,
                    exclude_idle_groups=sorted(self.proprio_ledger.suppressed_idle_groups),
                ),
                ghost_suggestions=ghosts,
                linter_rewrites=linter_rewrites,
                state_deltas=state_deltas,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            )
        return None

    def _stage_turn(self, player_text, channel, frame, refresh_ghost_pen):
        """Offline experiments and the room share one stage engine and one actor memory."""
        bb = self.blackboard
        result = self.stage.step(act=bb.objective.act, channel=channel, player_text=player_text, proprioception=frame)
        if result.state_mutations.get("qbox_solution_clean") == "TAINTED_ASKED":
            bb.mark_room_queried()
        speech_channel = "dm" if channel.startswith("dm:") else channel
        lines = [CharacterLine(speaker=result.speaker, text=line, channel=speech_channel) for line in result.bubbles]
        for line in lines:
            self.arbiter.post_process_line(line, bb)
        return TurnOutcome(
            turn_id=bb.turn_id, matched_node_id=result.stage_card_key, matched_bucket=result.decision,
            confluence_action="soft_absorb", utterance=UtteranceState(), lines=lines,
            motions_v2_plan=MotionBridge.to_motions_v2(EmbodiedIntent()),
            ghost_suggestions=self.ghost_pen.generate(bb, use_llm=False).candidates if refresh_ghost_pen else [],
            latency_ms=result.latency_ms,
        )
