"""Minimal Non-Coding Narrative Harness (`MogentsHarness`) with Live Meme Radar, Proprioception & Session Memory."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import json
import time
from typing import Any, Literal

from .agent_executor import _coerce_proprioceptive_frame
from .blackboard import Blackboard
from .corpus_hook import CorpusPrechecker
from .judge import SemanticJudge
from .linter import ChineseSurfaceLinter
from .live_meme_probe import LiveMemeSuggestProbe
from .llm_client import MinimalLLMClient
from .nickname import NicknameGatekeeper, NicknameReviewResult, NicknameSessionState
from .personas import COMMON_HUMAN_CHINESE_RULES, PERSONAS, build_character_system_prompt
from .proprioception import (
    BODY_DESYNC_CALLOUT_RE,
    COLD_DRINK_CALLOUT_RE,
    INTERRUPTED_CLIP_CALLOUT_RE,
    ProprioceptiveFrame,
    ProprioceptiveLedger,
)
from .schemas import (
    CharacterLine,
    CharacterProposal,
    EmbodiedIntent,
    FastTurnProposal,
    TurnOutcome,
    UtteranceState,
)
from .systems.action_requests import (
    is_unmapped_action_demand,
    match_player_action_request,
    resolve_action_or_belly_laugh_fallback,
)
from .systems.anti_deconstruct import AntiDeconstructDirector
from .systems.divination import DivinationCompiler
from .systems.ghost_pen import GhostPenEngine
from .systems.motion_bridge import MotionBridge
from .systems.silence_arbiter import SilenceAndAnomalyArbiter
from .systems.small_model_decomposer import SmallModelMotionDecomposer
from .templates import ConfluenceRouter

FAST_MERGED_SYSTEM_PROMPT = f"""你是《寞寞的自习室》的极简合并推理核（一次完成语义提取 + 寞寞的短弹幕回应）。
{COMMON_HUMAN_CHINESE_RULES}

【寞寞身份与打字方式】
{PERSONAS["寞寞"].who}
{PERSONAS["寞寞"].typing_habit}

{PERSONAS["寞寞"].contrastive_examples}

【事实提取规则】
如果玩家在话里明确提到了自己的客观近况（例如考什么专业/科目、做什么工作、在刷哪套题），提取 15 字内短语填入 `utterance.player_fact`（如 `"今晚刷数一真题"`）；没提则填 `null`。

【输出 JSON 结构】
{{
  "utterance": {{
    "targets": ["寞寞"],
    "speech_acts": ["chat_daily"],
    "probe_domain": "none",
    "commitment": "none",
    "requested_action": null,
    "player_fact": "玩家透露的个人近况短语或 null",
    "meme_usage": "none",
    "sincerity": 2
  }},
  "momo_replies": ["1到2条自然短句，无逗号无句号，不需回则[]"],
  "embodied": {{
    "eye_state": "daily",
    "react": "nod",
    "face": "neutral_focus",
    "face_weight": 0.3,
    "gesture": null,
    "uncanny": "none",
    "desync_pause_ms": 0
  }}
}}"""


class MogentsHarness:
    """Minimal orchestration runtime connecting Live Meme Radar, Judge, Proprioception, Memory Ledger & Blackboard."""

    def __init__(
        self,
        llm: MinimalLLMClient,
        *,
        blackboard: Blackboard | None = None,
        router: ConfluenceRouter | None = None,
        proprio_ledger: ProprioceptiveLedger | None = None,
        enable_live_probe: bool = True,
    ) -> None:
        self.llm = llm
        self.blackboard = blackboard or Blackboard()
        self.proprio_ledger = proprio_ledger if proprio_ledger is not None else ProprioceptiveLedger()
        self.prechecker = CorpusPrechecker()
        self.live_probe = LiveMemeSuggestProbe()
        self.enable_live_probe = enable_live_probe
        self.judge = SemanticJudge(llm, self.prechecker, self.live_probe, enable_live_probe=enable_live_probe)
        self.nickname_gate = NicknameGatekeeper(llm, self.prechecker, self.live_probe, enable_live_probe=enable_live_probe)
        self.nickname_session = NicknameSessionState()
        self.anti_deconstruct = AntiDeconstructDirector(llm)
        self.linter = ChineseSurfaceLinter()
        self.diviner = DivinationCompiler(llm, self.linter)
        self.ghost_pen = GhostPenEngine(llm)
        self.arbiter = SilenceAndAnomalyArbiter()
        self.motion_decomposer = SmallModelMotionDecomposer(llm)
        self.router = router or ConfluenceRouter()

    def review_nickname(self, nickname: str) -> NicknameReviewResult:
        return self.nickname_gate.review(nickname, self.nickname_session)

    def _build_free_turn_proprio_note(self, player_text: str, frame: ProprioceptiveFrame) -> str:
        notes: list[str] = []
        cocoa_cold = frame.cocoa_cold or self.blackboard.objective.opening_horror_unlocked
        cocoa_str = "已搁在边上不再碰" if "drink" in self.proprio_ledger.suppressed_idle_groups else (
            "已凉透无热气" if cocoa_cold else "温热"
        )
        notes.append(f"当前姿态={frame.posture}，基础动作={frame.active_clip}，桌角可可={cocoa_str}。")
        digest = self.proprio_ledger.build_memory_digest_for_momo()
        if digest:
            notes.append(f"本局记忆：{digest}。")
        if COLD_DRINK_CALLOUT_RE.search(player_text or ""):
            already = self.proprio_ledger.mark_caught_habit("cold_cocoa")
            self.proprio_ledger.suppressed_idle_groups.add("drink")
            if already:
                notes.append("玩家又提那杯凉可可了，记得你前面已经被他说过并把杯子放一边没再碰了。")
            else:
                notes.append("玩家抓包了你刚下意识端凉可可的习惯，杯子确实早凉了（别说刚倒的），你已把杯子搁一边改整理书页。")
        elif frame.interrupted_clip or INTERRUPTED_CLIP_CALLOUT_RE.search(player_text or ""):
            clip_name = frame.interrupted_clip or "翻页抬手"
            notes.append(f"你刚做『{clip_name}』到一半看见他弹幕停手收了回来，顺着这下半截动作自然回应。")
        elif frame.hand_writing_while_looking or frame.audio_pen_desync or BODY_DESYNC_CALLOUT_RE.search(player_text or ""):
            notes.append("玩家指出你抬头看镜头时右手还在自己写第17题，平淡说第17题写太熟手自己记得怎么划。")
        elif frame.deleted_draft_snippet or frame.draft_backspace_count >= 5:
            notes.append("你感觉到他刚在输入框敲了半截字又删掉了，可随口轻声问半句刚才想说什么。")
        own = self.proprio_ledger.recent_own_lines("寞寞")
        if own:
            notes.append("防复读（刚说过的话别原样重复）：" + " / ".join(own))
        return "\n".join(f"- {n}" for n in notes)

    def step(
        self,
        player_text: str,
        *,
        channel: Literal["public", "qbox", "dm:27", "dm:夜航"] = "public",
        mode: Literal["auto", "fast_merged", "two_stage"] = "auto",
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

        state_deltas: list[str] = []
        linter_rewrites: list[str] = []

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

        if channel == "qbox":
            utterance, _ = self.judge.evaluate(player_text, bb, channel="qbox")
            self._apply_global_inferred_updates(utterance, state_deltas)
            div = self.diviner.answer(player_text, utterance.probe_domain, bb)
            self.arbiter.post_process_line(div.line, bb)
            if div.leaked_digits_blocked:
                linter_rewrites.append("qbox:blocked_premature_digit_or_meta_leak")
            if div.trigger_immediate_chase:
                state_deltas.append("trigger:drop_to_underworld_full_chase")
            self.proprio_ledger.record_turn_dialogue(
                player_text=player_text,
                input_channel="qbox",
                lines=[div.line],
            )
            return TurnOutcome(
                turn_id=bb.turn_id,
                matched_node_id="system:qbox_divination",
                matched_bucket=div.branch,
                confluence_action="deferred_latch" if utterance.probe_domain != "none" else "soft_absorb",
                utterance=utterance,
                lines=[div.line],
                momo_legacy_action=MotionBridge.to_momo_legacy(div.embodied),
                motions_v2_plan=MotionBridge.to_motions_v2(
                    div.embodied,
                    exclude_idle_groups=sorted(self.proprio_ledger.suppressed_idle_groups),
                ),
                linter_rewrites=linter_rewrites,
                state_deltas=state_deltas,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            )

        if channel == "public" and not bb.objective.tablemate_active:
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

        proprio_note = self._build_free_turn_proprio_note(player_text, frame)
        has_proprio_callout = bool(
            COLD_DRINK_CALLOUT_RE.search(player_text or "")
            or frame.interrupted_clip
            or INTERRUPTED_CLIP_CALLOUT_RE.search(player_text or "")
            or frame.hand_writing_while_looking
            or frame.audio_pen_desync
            or BODY_DESYNC_CALLOUT_RE.search(player_text or "")
            or frame.deleted_draft_snippet
            or frame.draft_backspace_count >= 5
        )

        pre_hits = self.prechecker.scan(player_text)
        live_hit = False
        if not pre_hits and self.enable_live_probe and self.live_probe.should_probe(player_text):
            sig = self.live_probe.probe(player_text, include_baidu=False)
            if sig.is_likely_live_meme:
                live_hit = True
                state_deltas.append(f"live_radar:{sig.meme_evidence_tags[0][:22]}")

        use_fast = mode == "fast_merged" or (
            mode == "auto"
            and channel == "public"
            and not bb.objective.tablemate_active
            and not pre_hits
            and not live_hit
            and not has_proprio_callout
            and len(player_text) < 22
            and not any(k in player_text for k in ("芝士", "27", "夜航", "小满", "小林", "密码", "铁门", "下楼", "17题"))
        )

        if use_fast:
            outcome = self._run_fast_merged(player_text, channel, state_deltas, linter_rewrites, t0, proprio_note=proprio_note)
            if refresh_ghost_pen:
                outcome.ghost_suggestions = self.ghost_pen.generate(bb, use_llm=False).candidates
            self.proprio_ledger.record_turn_dialogue(
                player_text=player_text,
                input_channel=channel,
                lines=outcome.lines,
            )
            return outcome

        utterance, _, live_sig = self.judge.evaluate_with_signal(player_text, bb, channel=channel)
        if live_sig and live_sig.is_likely_live_meme and not any(d.startswith("live_radar:") for d in state_deltas):
            state_deltas.append(f"live_radar:{live_sig.meme_evidence_tags[0][:22]}")
        self._apply_global_inferred_updates(utterance, state_deltas)

        if (
            utterance.meme_usage == "hostile_abuse"
            or (
                "troll_harass" in utterance.speech_acts
                and utterance.sincerity == 0
                and utterance.meme_usage not in ("disruptive_meme", "horror_shield")
            )
        ) and channel.startswith("dm:"):
            dm_actor = channel.split(":", 1)[1]
            dm_reply_map = {
                "27": "别发这种话 拉黑了",
                "夜航": "神经病",
                "芝士焗饭": "你有病吧",
                "小满": "别这样说话",
            }
            dm_line = CharacterLine(
                speaker=dm_actor,
                text=dm_reply_map.get(dm_actor, "别发了"),
                channel=channel,  # type: ignore[arg-type]
            )
            state_deltas.append(f"dm_hostile_isolated:{dm_actor}")
            self.proprio_ledger.record_turn_dialogue(player_text=player_text, input_channel=channel, lines=[dm_line])
            return TurnOutcome(
                turn_id=bb.turn_id,
                matched_node_id="system:dm_hostile_isolated",
                matched_bucket=f"dm_block_{dm_actor}",
                confluence_action="soft_absorb",
                utterance=utterance,
                lines=[dm_line],
                momo_legacy_action=MotionBridge.to_momo_legacy(EmbodiedIntent()),
                motions_v2_plan=MotionBridge.to_motions_v2(EmbodiedIntent()),
                linter_rewrites=linter_rewrites,
                state_deltas=state_deltas,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            )

        if utterance.meme_usage == "hostile_abuse" or (
            "troll_harass" in utterance.speech_acts and utterance.sincerity == 0 and utterance.meme_usage not in ("disruptive_meme", "horror_shield")
        ):
            severe = any(h.category in ("profanity", "latin_pinyin") for h in pre_hits) or utterance.meme_usage == "hostile_abuse"
            ab = self.anti_deconstruct.handle_hostile_abuse(player_text, bb, severe=severe)
            for l in ab.lines:
                self.arbiter.post_process_line(l, bb)
            ghosts = [ab.ghost_input_hint] if ab.ghost_input_hint else []
            state_deltas.append(f"abuse_ladder:{ab.literal_hook}")
            self.proprio_ledger.record_turn_dialogue(player_text=player_text, input_channel=channel, lines=ab.lines)
            return TurnOutcome(
                turn_id=bb.turn_id,
                matched_node_id="system:abuse_counter_ladder",
                matched_bucket=ab.literal_hook,
                confluence_action="advance_anchor" if ab.kick_player else "soft_absorb",
                utterance=utterance,
                lines=ab.lines,
                momo_legacy_action=MotionBridge.to_momo_legacy(ab.embodied),
                motions_v2_plan=MotionBridge.to_motions_v2(
                    ab.embodied,
                    exclude_idle_groups=sorted(self.proprio_ledger.suppressed_idle_groups),
                ),
                scheduled_effectors=[asdict(e) for e in ab.scheduled_effectors],
                ghost_suggestions=ghosts,
                kick_player=ab.kick_player,
                departure_curse_tag=ab.departure_curse_tag,
                linter_rewrites=linter_rewrites,
                state_deltas=state_deltas,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            )

        node, bucket = self.router.route(utterance, bb)

        is_pure_deconstruct = utterance.meme_usage in ("horror_shield", "disruptive_meme") and (
            bucket is None or node is None or node.node_id == "ANY_disruptive_meme_guard"
        )
        if is_pure_deconstruct and channel == "public":
            ad = self.anti_deconstruct.handle_meme_deconstruction(
                player_text,
                bb,
                is_horror_shield=(utterance.meme_usage == "horror_shield"),
            )
            for l in ad.lines:
                self.arbiter.post_process_line(l, bb)
            ghosts = [ad.ghost_input_hint] if ad.ghost_input_hint else (
                self.ghost_pen.generate(bb, use_llm=False).candidates if refresh_ghost_pen else []
            )
            state_deltas.append(f"anti_deconstruct:{ad.mode}:{ad.literal_hook}")
            self.proprio_ledger.record_turn_dialogue(player_text=player_text, input_channel=channel, lines=ad.lines)
            return TurnOutcome(
                turn_id=bb.turn_id,
                matched_node_id="system:anti_deconstruct_director",
                matched_bucket=ad.mode,
                confluence_action="soft_absorb",
                utterance=utterance,
                lines=ad.lines,
                momo_legacy_action=MotionBridge.to_momo_legacy(ad.embodied),
                motions_v2_plan=MotionBridge.to_motions_v2(
                    ad.embodied,
                    exclude_idle_groups=sorted(self.proprio_ledger.suppressed_idle_groups),
                ),
                scheduled_effectors=[asdict(e) for e in ad.scheduled_effectors],
                ghost_suggestions=ghosts,
                linter_rewrites=linter_rewrites,
                state_deltas=state_deltas,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            )

        lines: list[CharacterLine] = []
        embodied = EmbodiedIntent()
        confluence_action: Literal["soft_absorb", "deferred_latch", "advance_anchor", "silent_gate"] = "soft_absorb"

        if bucket is not None:
            confluence_action = bucket.confluence
            if bucket.apply_effects is not None:
                eff = bucket.apply_effects(utterance, bb)
                state_deltas.extend(eff)

            out_ch: Literal["public", "dm", "qbox"] = "dm" if channel.startswith("dm:") else "public"
            if bucket.secondary_speaker:
                v_p = bb.epistemic_view(bucket.primary_speaker)
                v_s = bb.epistemic_view(bucket.secondary_speaker)
                with ThreadPoolExecutor(max_workers=2) as pool:
                    fut_p = pool.submit(
                        self._request_actor_proposal,
                        actor_name=bucket.primary_speaker,
                        view=v_p,
                        player_text=player_text,
                        directive=bucket.actor_instruction,
                        proprio_note=proprio_note if bucket.primary_speaker == "寞寞" else "",
                    )
                    fut_s = pool.submit(
                        self._request_actor_proposal,
                        actor_name=bucket.secondary_speaker,
                        view=v_s,
                        player_text=player_text,
                        directive=bucket.secondary_instruction,
                        proprio_note=proprio_note if bucket.secondary_speaker == "寞寞" else "",
                    )
                    prop_p = fut_p.result()
                    prop_s = fut_s.result()

                lines.extend(
                    self._commit_actor_proposal(
                        actor_name=bucket.primary_speaker,
                        proposal=prop_p,
                        possessed=bool(v_p.get("possessed")),
                        channel=out_ch,
                        serious_context=bucket.serious_context,
                        fallback_reply=bucket.fallback_reply,
                        linter_rewrites=linter_rewrites,
                    )
                )
                lines.extend(
                    self._commit_actor_proposal(
                        actor_name=bucket.secondary_speaker,
                        proposal=prop_s,
                        possessed=bool(v_s.get("possessed")),
                        channel="public",
                        serious_context=bucket.serious_context,
                        fallback_reply="",
                        linter_rewrites=linter_rewrites,
                    )
                )
                if bucket.embodied_override is not None:
                    embodied = bucket.embodied_override
                elif bucket.primary_speaker == "寞寞":
                    embodied = prop_p.embodied
                elif bucket.secondary_speaker == "寞寞":
                    embodied = prop_s.embodied
            else:
                v_p = bb.epistemic_view(bucket.primary_speaker)
                prop_p = self._request_actor_proposal(
                    actor_name=bucket.primary_speaker,
                    view=v_p,
                    player_text=player_text,
                    directive=bucket.actor_instruction,
                    proprio_note=proprio_note if bucket.primary_speaker == "寞寞" else "",
                )
                lines.extend(
                    self._commit_actor_proposal(
                        actor_name=bucket.primary_speaker,
                        proposal=prop_p,
                        possessed=bool(v_p.get("possessed")),
                        channel=out_ch,
                        serious_context=bucket.serious_context,
                        fallback_reply=bucket.fallback_reply,
                        linter_rewrites=linter_rewrites,
                    )
                )
                if bucket.embodied_override is not None:
                    embodied = bucket.embodied_override
                elif bucket.primary_speaker == "寞寞":
                    embodied = prop_p.embodied
        else:
            reg = None if has_proprio_callout else self.arbiter.pick_responding_regular(utterance, bb)
            speaker = reg or "寞寞"
            v_p = bb.epistemic_view(speaker)
            prop_p = self._request_actor_proposal(
                actor_name=speaker,
                view=v_p,
                player_text=player_text,
                directive="顺着对方刚说的话与你此刻的真实身体动作自然接一句，没必要接就留空。",
                proprio_note=proprio_note if speaker == "寞寞" else "",
            )
            lines.extend(
                self._commit_actor_proposal(
                    actor_name=speaker,
                    proposal=prop_p,
                    possessed=bool(v_p.get("possessed")),
                    channel="dm" if channel.startswith("dm:") else "public",
                    serious_context=(utterance.sincerity >= 3),
                    fallback_reply="",
                    linter_rewrites=linter_rewrites,
                )
            )
            if speaker == "寞寞":
                embodied = prop_p.embodied

        scheduled_eff: list[dict[str, Any]] = []
        if utterance.meme_usage in ("horror_shield", "disruptive_meme") and bb.objective.opening_horror_unlocked:
            ad_side = self.anti_deconstruct.handle_meme_deconstruction(
                player_text,
                bb,
                is_horror_shield=(utterance.meme_usage == "horror_shield"),
            )
            scheduled_eff = [asdict(e) for e in ad_side.scheduled_effectors]

        ghost = self.ghost_pen.generate(bb, use_llm=False).candidates if refresh_ghost_pen else []
        if "omen:gaze_broken_approach" in state_deltas and bb.objective.opening_horror_unlocked:
            scheduled_eff.append({
                "effector_id": "curtain_cloth_press",
                "layer": "room_3d",
                "delay_sec": 12,
                "sound_id": "cloth_rub",
                "description": "玩家移开视线后，后方3D窗帘缓缓鼓出人形轮廓（一移开视线她就离你近一点）",
            })
            ghost = ["你现在没看着屏幕吧"]

        self.proprio_ledger.record_turn_dialogue(player_text=player_text, input_channel=channel, lines=lines)
        return TurnOutcome(
            turn_id=bb.turn_id,
            matched_node_id=node.node_id if node else None,
            matched_bucket=bucket.bucket_id if bucket else "ambient_absorb",
            confluence_action=confluence_action,
            utterance=utterance,
            lines=lines,
            momo_legacy_action=MotionBridge.to_momo_legacy(embodied),
            motions_v2_plan=MotionBridge.to_motions_v2(
                embodied,
                requested_action=(
                    resolve_action_or_belly_laugh_fallback(utterance.requested_action, player_text, bb).to_plan_directive()
                    if (channel == "public" and not bb.objective.tablemate_active and ("request_action" in utterance.speech_acts or utterance.requested_action))
                    else None
                ),
                exclude_idle_groups=sorted(self.proprio_ledger.suppressed_idle_groups),
            ),
            scheduled_effectors=scheduled_eff,
            ghost_suggestions=ghost,
            linter_rewrites=linter_rewrites,
            state_deltas=state_deltas,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
        )

    def _apply_global_inferred_updates(self, u: UtteranceState, deltas: list[str]) -> None:
        bb = self.blackboard
        if u.player_fact:
            bb.inferred.record_fact(u.player_fact, turn_id=bb.turn_id)
            self.proprio_ledger.record_player_fact(u.player_fact)
            deltas.append(f"fact:{u.player_fact}")

        if u.probe_domain == "door_cipher":
            bb.mark_cipher_queried("public_or_indirect_cipher_probe")
            self.proprio_ledger.record_episodic_anchor("玩家曾打探一楼防盗铁门密码")
            deltas.append("audit:asked_cipher_ever=True")

        if "hypothesis" in u.speech_acts or u.probe_domain not in ("none", "ai_meta"):
            bb.inferred.system_research = min(100, bb.inferred.system_research + 10)
            deltas.append("inferred:system_research+10")

        if u.meme_usage in ("disruptive_meme", "horror_shield"):
            bb.inferred.meme_deconstruct_count += 1
            for reg in ("夜航", "小满", "芝士焗饭"):
                bb.inferred.adjust_trust(reg, -6, turn_id=bb.turn_id, reason="meme_deconstruction_unease")
            deltas.append("inferred:meme_unease_trust-6")

    def _request_actor_proposal(
        self,
        *,
        actor_name: str,
        view: dict[str, object],
        player_text: str,
        directive: str,
        proprio_note: str = "",
    ) -> CharacterProposal:
        sys_prompt = build_character_system_prompt(
            actor_name,
            possessed=bool(view.get("possessed")),
            proprioceptive_note=proprio_note,
        )
        user_prompt = json.dumps(
            {
                "epistemic_view": view,
                "beat_directive": directive or "自然回应玩家刚刚这句话。",
                "latest_player_message": player_text,
            },
            ensure_ascii=False,
        )
        proposal, _ = self.llm.chat_structured(
            CharacterProposal,
            system_prompt=sys_prompt,
            user_prompt=user_prompt,
            temperature=0.65,
            max_tokens=160,
            disable_thinking=True,
        )
        return proposal

    def _commit_actor_proposal(
        self,
        *,
        actor_name: str,
        proposal: CharacterProposal,
        possessed: bool,
        channel: Literal["public", "dm", "qbox"],
        serious_context: bool,
        fallback_reply: str,
        linter_rewrites: list[str],
    ) -> list[CharacterLine]:
        bb = self.blackboard
        out_lines: list[CharacterLine] = []
        for raw_line in proposal.replies:
            diag = self.linter.clean_line(
                raw_line,
                actor_name=actor_name,
                serious_context=serious_context or possessed,
                fallback_line=fallback_reply,
            )
            if diag.violations:
                linter_rewrites.extend(f"{actor_name}:{v}" for v in diag.violations)
            if diag.cleaned:
                cl = CharacterLine(
                    speaker=actor_name,
                    text=diag.cleaned,
                    channel=channel,
                    recall_immediately=proposal.recall_immediately,
                )
                self.arbiter.post_process_line(cl, bb)
                out_lines.append(cl)
                bb.append_event(channel=channel, actor=actor_name, text=cl.text)
        return out_lines

    def _run_fast_merged(
        self,
        player_text: str,
        channel: str,
        state_deltas: list[str],
        linter_rewrites: list[str],
        t0: float,
        *,
        proprio_note: str = "",
    ) -> TurnOutcome:
        bb = self.blackboard
        view = bb.epistemic_view("寞寞")
        payload: dict[str, Any] = {"view": view, "player_message": player_text}
        if proprio_note:
            payload["proprioception_and_memory"] = proprio_note
        proposal, _ = self.llm.chat_structured(
            FastTurnProposal,
            system_prompt=FAST_MERGED_SYSTEM_PROMPT,
            user_prompt=json.dumps(payload, ensure_ascii=False),
            temperature=0.6,
            max_tokens=200,
            disable_thinking=True,
        )
        self._apply_global_inferred_updates(proposal.utterance, state_deltas)
        lines: list[CharacterLine] = []
        for raw_line in proposal.momo_replies:
            diag = self.linter.clean_line(raw_line, actor_name="寞寞")
            if diag.violations:
                linter_rewrites.extend(f"寞寞:{v}" for v in diag.violations)
            if diag.cleaned:
                cl = CharacterLine(speaker="寞寞", text=diag.cleaned, channel="public")
                self.arbiter.post_process_line(cl, bb)
                lines.append(cl)
                bb.append_event(channel="public", actor="寞寞", text=cl.text)

        return TurnOutcome(
            turn_id=bb.turn_id,
            matched_node_id="fast:everyday_chat",
            matched_bucket="fast_merged",
            confluence_action="soft_absorb",
            utterance=proposal.utterance,
            lines=lines,
            momo_legacy_action=MotionBridge.to_momo_legacy(proposal.embodied),
            motions_v2_plan=MotionBridge.to_motions_v2(
                proposal.embodied,
                requested_action=(
                    resolve_action_or_belly_laugh_fallback(proposal.utterance.requested_action, player_text, bb).to_plan_directive()
                    if ("request_action" in proposal.utterance.speech_acts or proposal.utterance.requested_action)
                    else None
                ),
                exclude_idle_groups=sorted(self.proprio_ledger.suppressed_idle_groups),
            ),
            linter_rewrites=linter_rewrites,
            state_deltas=state_deltas,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
        )
