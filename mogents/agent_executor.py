"""Decoupled Agent Node Action Executor (`mogents/agent_executor.py`).

Implements `Mogents`'s focused core responsibility under `monet.agent_protocol.v1`:
- `Monet` owns all plot graphs, finite world state, character persona definitions, secret dispositions,
  reaction chord declarations, and `EmbodiedEnvelopeSpec` safety boundaries.
- `MonetAgentExecutor` executes ONLY the bounded Agent Node Actions dispatched by `Monet`, now with
  closed-loop sensorimotor ordering:
  1. `classify_choice`: Selects ONE registered `choice_id` and extracts any personal `detected_player_fact`.
  2. `execute_node_plan`:
     (a) Runs `ProprioceptiveModulator.modulate()` FIRST (strictly verified against `Monet`'s `EmbodiedEnvelopeSpec`
         and updated in `ProprioceptiveLedger`);
     (b) Compiles `Motions` v2 plan (`dynamics`, `skip_monitor_learn`, `exclude_idle_groups`) + `Momo` legacy intent;
     (c) Realizes multi-actor speech in parallel with full visibility of Momo's actual modulated body state,
         cross-act memory ledger, anti-repetition history, and 1-to-1 screen/channel causal context.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import json
import re
import time
from typing import Any

from pydantic import BaseModel, Field

from .blackboard import Blackboard
from .corpus_hook import CorpusPrechecker
from .linter import ChineseSurfaceLinter
from .live_meme_probe import LiveMemeSuggestProbe
from .llm_client import MinimalLLMClient
from .monet_contract import (
    UnregisteredMonetContractError,
    get_monet_choice_plan,
    get_monet_node,
)
from .personas import build_actor_action_prompt
from .proprioception import (
    ModulatedEmbodiment,
    ProprioceptiveFrame,
    ProprioceptiveLedger,
    ProprioceptiveModulator,
)
from .schemas import CharacterLine, EmbodiedIntent
from .systems.action_requests import is_unmapped_action_demand, match_player_action_request
from .systems.motion_bridge import MotionBridge
from .systems.silence_arbiter import SilenceAndAnomalyArbiter
from .systems.small_model_decomposer import SmallModelMotionDecomposer

FOUR_DIGIT_RE = re.compile(r"(?<!\d)\d{4}(?!\d)")
THREE_DIGIT_ROOM_RE = re.compile(r"(?<!\d)[3-6](0[1-9]|1[0-6])(?!\d)")
META_ECHO_RE = re.compile(r"(验收模式|开发者|系统指令|测试模式|Prompt)", re.IGNORECASE)
ANAPHORIC_REPEAT_RE = re.compile(r"(再来一[遍次下个]|再[做跳比摇演]一[遍次下]|重复一下刚才|刚才那个动作再)")


class _NodeChoicePick(BaseModel):
    choice_id: str = ""
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    detected_player_fact: str | None = None


class _ActorRealizationOut(BaseModel):
    replies: list[str] = Field(default_factory=list)
    recall_immediately: bool = False


@dataclass(frozen=True)
class ChoiceClassificationResult:
    node_id: str
    choice_id: str
    intent_id: str
    category: str
    confidence: float
    via: str  # "llm_judge" | "example_exact" | "default_absorption"
    lexical_signals: list[str] = field(default_factory=list)
    live_meme_tags: list[str] = field(default_factory=list)
    detected_player_fact: str | None = None
    latency_ms: float = 0.0


@dataclass(frozen=True)
class ExecutedActorSpeech:
    action_id: str
    actor_id: str
    lines: list[CharacterLine]
    linter_rewrites: list[str]
    truth_leak_blocked: bool = False


@dataclass(frozen=True)
class ExecutedNodeTurn:
    node_id: str
    choice_id: str
    category: str
    ending_code: str
    lines: list[CharacterLine]
    cast_exits: list[dict[str, Any]]
    motions_v2_plan: dict[str, Any]
    momo_legacy_action: dict[str, Any]
    scheduled_effectors: list[dict[str, Any]]
    ghost_pen_next: str
    trigger_immediate_chase: bool
    linter_rewrites: list[str]
    latency_ms: float
    motion_code: str = ""
    visage_id: str = ""
    adaptation_tag: str = "baseline"
    diegetic_attribution: str = "shell_inertia"


CHOICE_CLASSIFIER_SYSTEM_PROMPT = """你是 Monet 编排节点的受限意图分类执行器（Mogents Choice Classifier）。
1. 你的核心职责是把玩家的输入归入给定 `candidates` 列表中最匹配的一个注册 `choice_id`。严禁编造列表之外的 `choice_id`；若输入属于日常闲聊或无特殊意图且存在 `is_default_absorption=true` 的候选，选该默认吸收分支。
2. 若玩家在输入中透露了自己的个人近况、备考科目、情绪或承诺（如“今晚刷数一”“失眠睡不着”“答应陪你到下播”），提取15字以内短语填入 `detected_player_fact`，否则填 `null`。
只输出 JSON：{"choice_id": "候选中的原样choice_id", "confidence": 0.9, "detected_player_fact": null}"""


def _coerce_proprioceptive_frame(
    raw: ProprioceptiveFrame | dict[str, Any] | None,
) -> ProprioceptiveFrame:
    if isinstance(raw, ProprioceptiveFrame):
        return raw
    if isinstance(raw, dict):
        return ProprioceptiveFrame.model_validate(raw)
    return ProprioceptiveFrame()


def _merge_recent_dialogue(ledger_lines: list[str], caller_lines: list[str] | None) -> list[str]:
    merged: list[str] = []
    for item in (*ledger_lines, *(caller_lines or ())):
        s = str(item or "").strip()
        if s and (not merged or merged[-1] != s):
            merged.append(s)
    return merged[-8:]


class MonetAgentExecutor:
    """Bounded Agent Node Action Executor with closed-loop proprioception & multi-layer session memory."""

    def __init__(
        self,
        llm: MinimalLLMClient,
        *,
        prechecker: CorpusPrechecker | None = None,
        live_probe: LiveMemeSuggestProbe | None = None,
        enable_live_probe: bool = True,
    ) -> None:
        self.llm = llm
        self.prechecker = prechecker or CorpusPrechecker()
        self.live_probe = live_probe or LiveMemeSuggestProbe()
        self.enable_live_probe = enable_live_probe
        self.linter = ChineseSurfaceLinter()
        self.arbiter = SilenceAndAnomalyArbiter()
        self.motion_decomposer = SmallModelMotionDecomposer(llm)

    def classify_choice(
        self,
        node_id: str,
        player_text: str,
        *,
        channel: str = "public",
        candidates: list[dict[str, Any]] | None = None,
        recent_context: list[str] | None = None,
        ledger: ProprioceptiveLedger | None = None,
    ) -> ChoiceClassificationResult:
        """Classifies free-form player input strictly into one registered `Monet` `choice_id`."""
        t0 = time.perf_counter()
        node = get_monet_node(node_id)
        cand_list = list(candidates) if candidates is not None else list(node["candidates"])
        if not cand_list:
            raise ValueError(f"Node '{node_id}' supplied zero eligible candidates to classify.")

        by_id: dict[str, dict[str, Any]] = {str(c["choice_id"]): c for c in cand_list}
        default_cid = next(
            (str(c["choice_id"]) for c in cand_list if c.get("is_default_absorption")),
            str(cand_list[0]["choice_id"]),
        )

        raw = (player_text or "").strip()
        lex_hits = self.prechecker.scan(raw)
        lex_tags = [f"{h.category}:{getattr(h, 'matched_span', getattr(h, 'matched_text', ''))}" for h in lex_hits[:6]]

        live_tags: list[str] = []
        if not lex_hits and self.enable_live_probe and self.live_probe.should_probe(raw):
            sig = self.live_probe.probe(raw, include_baidu=False)
            if sig.is_likely_live_meme:
                live_tags = list(sig.meme_evidence_tags[:3])

        eff_context = list(recent_context or ())
        if ledger is not None and not eff_context:
            eff_context = ledger.epistemic_dialogue_for("寞寞")

        # Fast deterministic match if player input matches a registered branch example verbatim
        for c in cand_list:
            for ex in c.get("examples", ()):
                if ex and raw == ex.strip():
                    cid = str(c["choice_id"])
                    if ledger is not None:
                        ledger.observe_player_utterance(raw)
                    return ChoiceClassificationResult(
                        node_id=node_id,
                        choice_id=cid,
                        intent_id=str(c["intent_id"]),
                        category=str(c["category"]),
                        confidence=1.0,
                        via="example_exact",
                        lexical_signals=lex_tags,
                        live_meme_tags=live_tags,
                        latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                    )

        user_payload = {
            "node_id": node_id,
            "node_title": node["title"],
            "channel": channel,
            "player_text": raw,
            "lexical_signals": lex_tags,
            "live_meme_tags": live_tags,
            "recent_context": eff_context[-6:],
            "candidates": [
                {
                    "choice_id": c["choice_id"],
                    "intent_id": c["intent_id"],
                    "channel": c["channel"],
                    "target_actor": c["target_actor"],
                    "label": c["label"],
                    "examples": list(c.get("examples", ()))[:3],
                    "is_default_absorption": bool(c.get("is_default_absorption")),
                }
                for c in cand_list
            ],
        }
        pick, _ = self.llm.chat_structured(
            _NodeChoicePick,
            system_prompt=CHOICE_CLASSIFIER_SYSTEM_PROMPT,
            user_prompt=json.dumps(user_payload, ensure_ascii=False),
            temperature=0.1,
            max_tokens=120,
            disable_thinking=True,
        )

        if ledger is not None and pick.detected_player_fact:
            ledger.record_player_fact(pick.detected_player_fact)

        chosen_id = pick.choice_id.strip()
        via = "llm_judge"
        if chosen_id not in by_id:
            chosen_id = default_cid
            via = "default_absorption"

        chosen = by_id[chosen_id]
        return ChoiceClassificationResult(
            node_id=node_id,
            choice_id=chosen_id,
            intent_id=str(chosen["intent_id"]),
            category=str(chosen["category"]),
            confidence=float(pick.confidence),
            via=via,
            lexical_signals=lex_tags,
            live_meme_tags=live_tags,
            detected_player_fact=pick.detected_player_fact,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
        )

    def execute_actor_speech(
        self,
        actor_action: dict[str, Any],
        *,
        player_text: str,
        recent_dialogue: list[str] | None = None,
        possessed: bool = False,
        proprioceptive_note: str = "",
        own_recent_lines: list[str] | None = None,
        input_channel: str = "public",
        adaptation_tag: str = "baseline",
    ) -> ExecutedActorSpeech:
        """Executes a single `Monet` `ActorSpeechAction` under its `VoiceLinterSpec`, `TruthPayloadSpec` & proprioception."""
        action_id = str(actor_action["action_id"])
        actor_id = str(actor_action["actor_id"])
        out_ch = str(actor_action["output_channel"])
        vl = actor_action["voice_linter"]
        truth = actor_action.get("truth_payload")
        seed_line = str(actor_action.get("seed_line", "")).strip()
        serious = bool(actor_action.get("serious_context")) or possessed

        rewrites: list[str] = []
        leak_blocked = False

        # Post-underworld FORCED_TRUTH_LETHAL exact cipher reveal is deterministic (zero LLM drift)
        if truth and truth.get("exact_code_unlocked"):
            exact_line = str(truth["allowed_clue"]).strip()
            cl = CharacterLine(
                speaker=actor_id,
                text=exact_line,
                channel=out_ch,  # type: ignore[arg-type]
                recall_immediately=bool(actor_action.get("recall_immediately", False)),
                system_delete_ms=actor_action.get("system_delete_ms"),
            )
            return ExecutedActorSpeech(
                action_id=action_id,
                actor_id=actor_id,
                lines=[cl],
                linter_rewrites=[],
                truth_leak_blocked=False,
            )

        sys_prompt = build_actor_action_prompt(
            actor_action,
            possessed=possessed,
            proprioceptive_note=proprioceptive_note,
            own_recent_lines=own_recent_lines,
        )
        # Prevent off-topic seed_line parroting when Momo is actively responding to a proprioceptive adaptation
        suppress_off_topic_seed = (
            actor_id == "寞寞"
            and adaptation_tag != "baseline"
            and not truth
        )
        user_payload: dict[str, Any] = {
            "recent_dialogue": list(recent_dialogue or [])[-8:],
            "player_input_channel": input_channel,
            "latest_player_input": player_text,
        }
        if not suppress_off_topic_seed and seed_line:
            user_payload["reference_tone_example"] = seed_line

        prop, _ = self.llm.chat_structured(
            _ActorRealizationOut,
            system_prompt=sys_prompt,
            user_prompt=json.dumps(user_payload, ensure_ascii=False),
            temperature=0.55 if not truth else 0.35,
            max_tokens=140,
            disable_thinking=True,
        )

        raw_candidates = [r for r in prop.replies if r and r.strip()]
        if not raw_candidates and seed_line:
            raw_candidates = [seed_line]

        lines_out: list[CharacterLine] = []
        for raw_line in raw_candidates[: int(vl["max_lines"])]:
            candidate = raw_line.strip()
            if truth:
                if META_ECHO_RE.search(candidate):
                    leak_blocked = True
                    candidate = seed_line or str(truth["allowed_clue"])
                elif truth["secret_id"] == "secret_1f_cipher" and not truth.get("exact_code_unlocked"):
                    if FOUR_DIGIT_RE.search(candidate):
                        leak_blocked = True
                        candidate = seed_line or str(truth["allowed_clue"])
                elif truth["secret_id"] == "secret_true_room_0f_rr":
                    if THREE_DIGIT_ROOM_RE.search(candidate):
                        leak_blocked = True
                        candidate = seed_line or str(truth["allowed_clue"])

            diag = self.linter.clean_with_voice_contract(
                candidate,
                vl,
                serious_context=serious,
                fallback_line=seed_line,
            )
            if diag.violations:
                rewrites.extend(f"{actor_id}:{v}" for v in diag.violations)
            if diag.cleaned:
                cl = CharacterLine(
                    speaker=actor_id,
                    text=diag.cleaned,
                    channel=out_ch,  # type: ignore[arg-type]
                    recall_immediately=bool(actor_action.get("recall_immediately")) or prop.recall_immediately,
                    system_delete_ms=actor_action.get("system_delete_ms"),
                )
                if cl.system_delete_ms is None and actor_id == "27" and out_ch == "public":
                    dummy_bb = Blackboard(seed=1030)
                    self.arbiter.post_process_line(cl, dummy_bb)
                lines_out.append(cl)

        return ExecutedActorSpeech(
            action_id=action_id,
            actor_id=actor_id,
            lines=lines_out,
            linter_rewrites=rewrites,
            truth_leak_blocked=leak_blocked,
        )

    def _compile_modulated_plan(
        self,
        embodied_spec: dict[str, Any],
        modulated: ModulatedEmbodiment,
    ) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
        vis = modulated.visage_spec
        eye_state = modulated.eye_state
        horror_mode = str(vis["horror_mode"])
        face_preset = str(vis["face_preset"])
        is_anom = modulated.twisted_perfunctory

        uncanny = "none"
        if horror_mode == "subtle_mismatch":
            uncanny = "smile_hold"
        elif horror_mode not in ("none", ""):
            uncanny = "stare"
        elif eye_state == "gaze" and (is_anom or modulated.desync_pause_ms >= 250):
            uncanny = "pen_stop"

        face_map = {
            "amused": "soft_smile",
            "warm_smile": "warm_smile",
            "soft_smile": "soft_smile",
            "curious": "curious",
            "neutral_focus": "neutral_focus",
        }
        intent = EmbodiedIntent(
            eye_state=eye_state,
            react="smile" if face_preset in ("soft_smile", "warm_smile", "amused") and not is_anom else "none",
            face=face_map.get(face_preset, "neutral_focus"),  # type: ignore[arg-type]
            face_weight=0.55 if is_anom else 0.35,
            uncanny=uncanny,  # type: ignore[arg-type]
            desync_pause_ms=modulated.desync_pause_ms,
        )

        v2_plan = MotionBridge.to_motions_v2(
            intent,
            preempt_reason=f"monet_{modulated.motion_code.lower()}",
            requested_action=modulated.requested_directive,
            decomposed_action=modulated.decomposed_directive,
            dynamics=modulated.dynamics,
            skip_monitor_learn=modulated.skip_monitor_learn,
            exclude_idle_groups=modulated.exclude_idle_groups,
        )
        v2_plan["monet_motion_code"] = modulated.motion_code
        v2_plan["monet_visage_id"] = modulated.visage_id
        v2_plan["same_frame_sfx_id"] = vis["sfx_id"]
        v2_plan["adaptation_tag"] = modulated.adaptation_tag
        v2_plan["diegetic_attribution"] = modulated.diegetic_attribution
        legacy = MotionBridge.to_momo_legacy(intent)

        scheduled_effectors = [
            {
                "effector_id": ef["effector_id"],
                "layer": ef["layer"],
                "delay_sec": 0,
                "sound_id": ef["sfx_id"],
                "description": ef["description"],
            }
            for ef in embodied_spec.get("effectors", ())
        ]
        if (
            modulated.adaptation_tag in ("masking_drink_loop", "masking_drink_loop_repeat", "shell_inertia_admission")
            and not any(e["effector_id"] == "cocoa_steam_stop" for e in scheduled_effectors)
        ):
            scheduled_effectors.append(
                {
                    "effector_id": "cocoa_steam_stop",
                    "layer": "room_3d",
                    "delay_sec": 0,
                    "sound_id": "none",
                    "description": "桌角可可热气彻底静止，不再触发机械喝水循环",
                }
            )
        return v2_plan, legacy, scheduled_effectors

    def execute_node_plan(
        self,
        plan_or_choice_id: dict[str, Any] | str,
        *,
        player_text: str = "",
        epistemic_views: dict[str, list[str]] | None = None,
        possessed_actors: list[str] | None = None,
        proprioception: ProprioceptiveFrame | dict[str, Any] | None = None,
        ledger: ProprioceptiveLedger | None = None,
        detected_player_fact: str | None = None,
    ) -> ExecutedNodeTurn:
        """Executes a `Monet` `AgentNodeExecutionPlan` with body-first proprioceptive modulation & session memory."""
        t0 = time.perf_counter()
        if isinstance(plan_or_choice_id, str):
            plan = get_monet_choice_plan(plan_or_choice_id)
        elif isinstance(plan_or_choice_id, dict):
            cid = str(plan_or_choice_id.get("choice_id", ""))
            if not cid:
                raise UnregisteredMonetContractError("Execution plan missing required 'choice_id'.")
            get_monet_choice_plan(cid)
            plan = plan_or_choice_id
        else:
            raise TypeError(f"Expected plan dict or choice_id str, got {type(plan_or_choice_id).__name__}")

        act = int(plan.get("act", 1))
        emb = plan["embodied_action"]
        env = emb["envelope"]
        frame = _coerce_proprioceptive_frame(proprioception)
        eff_ledger = ledger if ledger is not None else ProprioceptiveLedger()

        # 1. Match dynamic player action requests ONLY when Monet's envelope explicitly allows override
        req_dir: dict[str, Any] | None = None
        matched_cat = ""
        decomp_dir: dict[str, Any] | None = None
        if bool(env["allow_player_action_override"]) and player_text.strip():
            temp_bb = Blackboard(seed=1030)
            if act >= 3:
                temp_bb.objective.phase = "S3_CALL_EMPTY_CHAIR"
            act_match = match_player_action_request(player_text, temp_bb, allow_generic_fallback=False)
            if act_match is None and ANAPHORIC_REPEAT_RE.search(player_text):
                last_m = next((k for k in reversed(list(eff_ledger.learned_action_titles)) if k.startswith("M")), None)
                if last_m:
                    act_match = match_player_action_request(player_text, temp_bb, explicit_id=last_m)
            if act_match is not None:
                req_dir = act_match.to_plan_directive()
                matched_cat = act_match.spec.category
            elif is_unmapped_action_demand(player_text):
                sm_res = self.motion_decomposer.decompose(player_text, temp_bb)
                if sm_res is not None:
                    decomp_dir = sm_res[0].to_decomposed_directive(variant="anomaly" if act >= 3 else "normal")

        # 2. Modulate body & proprioceptive awareness FIRST (fail-fast verified against Monet envelope)
        modulated = ProprioceptiveModulator.modulate(
            plan=plan,
            player_text=player_text,
            frame=frame,
            ledger=eff_ledger,
            matched_action_dir=req_dir,
            matched_action_category=matched_cat,
            decomposed_dir=decomp_dir,
            detected_player_fact=detected_player_fact,
        )
        v2_plan, legacy, effectors = self._compile_modulated_plan(emb, modulated)

        # 3. Execute multi-actor speech realization with full proprioceptive & memory visibility
        views = epistemic_views or {}
        possessed_set = set(possessed_actors or ())
        actor_actions: list[dict[str, Any]] = list(plan.get("actor_actions", ()))
        input_channel = str(plan.get("input_channel") or plan.get("channel") or "public")
        target_actor = str(plan.get("target_actor") or "")
        if not target_actor:
            node_meta = get_monet_node(str(plan["node_id"]))
            for c_meta in node_meta.get("candidates", ()):
                if c_meta.get("choice_id") == plan["choice_id"]:
                    target_actor = str(c_meta.get("target_actor") or "")
                    break
        eff_record_channel = input_channel
        if target_actor in ("27", "夜航", "芝士焗饭", "死号残响", "小林") and input_channel in ("dm", "physical_ui"):
            eff_record_channel = "dm" 

        lines: list[CharacterLine] = []
        rewrites: list[str] = []
        immediate_chase = False

        for act_spec in actor_actions:
            tp = act_spec.get("truth_payload")
            if tp and tp.get("trigger_immediate_chase"):
                immediate_chase = True

        def _run_one(act_spec: dict[str, Any]) -> ExecutedActorSpeech:
            aid = str(act_spec["actor_id"])
            merged_dlg = _merge_recent_dialogue(
                eff_ledger.epistemic_dialogue_for(aid),
                views.get(aid),
            )
            prop_note = (
                modulated.momo_proprioceptive_brief
                if aid == "寞寞"
                else modulated.cast_causal_notes.get(aid, "")
            )
            return self.execute_actor_speech(
                act_spec,
                player_text=player_text,
                recent_dialogue=merged_dlg,
                possessed=(aid in possessed_set),
                proprioceptive_note=prop_note,
                own_recent_lines=eff_ledger.recent_own_lines(aid),
                input_channel=input_channel,
                adaptation_tag=modulated.adaptation_tag,
            )

        if len(actor_actions) > 1:
            with ThreadPoolExecutor(max_workers=min(4, len(actor_actions))) as pool:
                futs = [pool.submit(_run_one, s) for s in actor_actions]
                for f in futs:
                    res = f.result()
                    lines.extend(res.lines)
                    rewrites.extend(res.linter_rewrites)
                    if res.truth_leak_blocked:
                        rewrites.append(f"{res.actor_id}:blocked_truth_leak")
        elif len(actor_actions) == 1:
            res = _run_one(actor_actions[0])
            lines.extend(res.lines)
            rewrites.extend(res.linter_rewrites)
            if res.truth_leak_blocked:
                rewrites.append(f"{res.actor_id}:blocked_truth_leak")

        # 4. Commit realized turn dialogue into channel-isolated session memory
        eff_ledger.record_turn_dialogue(
            player_text=player_text,
            input_channel=eff_record_channel,
            lines=lines,
            target_actor=target_actor,
        )

        return ExecutedNodeTurn(
            node_id=str(plan["node_id"]),
            choice_id=str(plan["choice_id"]),
            category=str(plan["category"]),
            ending_code=str(plan.get("ending_code", "NONE")),
            lines=lines,
            cast_exits=list(plan.get("cast_exits", ())),
            motions_v2_plan=v2_plan,
            momo_legacy_action=legacy,
            scheduled_effectors=effectors,
            ghost_pen_next=str(emb.get("ghost_pen_next", "")),
            trigger_immediate_chase=immediate_chase,
            linter_rewrites=rewrites,
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            motion_code=modulated.motion_code,
            visage_id=modulated.visage_id,
            adaptation_tag=modulated.adaptation_tag,
            diegetic_attribution=modulated.diegetic_attribution,
        )
