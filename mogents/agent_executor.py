"""Decoupled Agent Node Action Executor (`mogents/agent_executor.py`).

Implements `Mogents`'s stripped-down, focused core responsibility under `monet.agent_protocol.v1`:
- `Monet` owns all plot graphs, finite world state, character persona definitions, secret dispositions,
  and reaction chord declarations.
- `MonetAgentExecutor` executes ONLY the bounded Agent Node Actions dispatched by `Monet`:
  1. `classify_choice`: Given a `Monet` `Supernode` (or live `AgentDecisionRequest` candidate list), combines
     zero-embedding lexical/pinyin prechecking + live meme autocomplete probing + LLM semantic classification
     to select ONE registered `choice_id` (never inventing unregistered branches).
  2. `execute_actor_speech`: Realizes a single `ActorSpeechAction` under its `VoiceLinterSpec` and bounded
     `TruthPayloadSpec` (blocking digit/meta leaks and enforcing 27's 1.4s public censorship).
  3. `execute_node_plan`: Executes a full `AgentNodeExecutionPlan` (parallel multi-actor speech realization +
     `EmbodiedActionSpec` compilation into `Motions` v2 / 5-channel parallel motion directives).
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
from .schemas import CharacterLine, EmbodiedIntent
from .systems.action_requests import is_unmapped_action_demand, match_player_action_request
from .systems.motion_bridge import MotionBridge
from .systems.silence_arbiter import SilenceAndAnomalyArbiter
from .systems.small_model_decomposer import SmallModelMotionDecomposer

FOUR_DIGIT_RE = re.compile(r"(?<!\d)\d{4}(?!\d)")
THREE_DIGIT_ROOM_RE = re.compile(r"(?<!\d)[3-6](0[1-9]|1[0-6])(?!\d)")
META_ECHO_RE = re.compile(r"(验收模式|开发者|系统指令|测试模式|Prompt)", re.IGNORECASE)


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


CHOICE_CLASSIFIER_SYSTEM_PROMPT = """你是 Monet 编排节点的受限意图分类执行器（Mogents Choice Classifier）。
你的唯一职责是把玩家的输入归入给定 `candidates` 列表中最匹配的一个注册 `choice_id`。
严禁编造列表之外的 `choice_id`；若输入属于日常闲聊或无特殊意图且存在 `is_default_absorption=true` 的候选，选该默认吸收分支。
只输出 JSON：{"choice_id": "候选中的原样choice_id", "confidence": 0.9, "detected_player_fact": null}"""


class MonetAgentExecutor:
    """Stateless/thin executor performing bounded Agent Node Actions for `Monet`."""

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
        lex_tags = [f"{h.category}:{h.matched_text}" for h in lex_hits[:6]]

        live_tags: list[str] = []
        if not lex_hits and self.enable_live_probe and self.live_probe.should_probe(raw):
            sig = self.live_probe.probe(raw, include_baidu=False)
            if sig.is_likely_live_meme:
                live_tags = list(sig.meme_evidence_tags[:3])

        # Fast deterministic match if player input matches a registered branch example verbatim
        for c in cand_list:
            for ex in c.get("examples", ()):
                if ex and raw == ex.strip():
                    cid = str(c["choice_id"])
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
            "recent_context": list(recent_context or [])[-6:],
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
    ) -> ExecutedActorSpeech:
        """Executes a single `Monet` `ActorSpeechAction` under its `VoiceLinterSpec` & `TruthPayloadSpec`."""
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

        sys_prompt = build_actor_action_prompt(actor_action, possessed=possessed)
        user_prompt = json.dumps(
            {
                "recent_dialogue": list(recent_dialogue or [])[-8:],
                "latest_player_input": player_text,
                "reference_seed_line": seed_line,
            },
            ensure_ascii=False,
        )
        prop, _ = self.llm.chat_structured(
            _ActorRealizationOut,
            system_prompt=sys_prompt,
            user_prompt=user_prompt,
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
                    # Apply 27's 1.4s public taboo auto-delete rule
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

    def _compile_embodied_plan(
        self,
        embodied_spec: dict[str, Any],
        *,
        act: int,
        player_text: str,
    ) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
        eye_state = str(embodied_spec["eye_state"])
        horror_mode = str(embodied_spec["horror_mode"])
        face_preset = str(embodied_spec["face_preset"])
        is_anom = bool(embodied_spec["is_twisted_anomaly"]) or eye_state == "anomaly"

        uncanny = "none"
        if horror_mode == "subtle_mismatch":
            uncanny = "smile_hold"
        elif horror_mode not in ("none", ""):
            uncanny = "stare"
        elif eye_state == "gaze" and is_anom:
            uncanny = "pen_stop"

        face_map = {
            "amused": "soft_smile",
            "warm_smile": "warm_smile",
            "soft_smile": "soft_smile",
            "curious": "curious",
            "neutral_focus": "neutral_focus",
        }
        intent = EmbodiedIntent(
            eye_state=eye_state,  # type: ignore[arg-type]
            react="smile" if face_preset in ("soft_smile", "warm_smile", "amused") and not is_anom else "none",
            face=face_map.get(face_preset, "neutral_focus"),  # type: ignore[arg-type]
            face_weight=0.55 if is_anom else 0.35,
            uncanny=uncanny,  # type: ignore[arg-type]
            desync_pause_ms=480 if is_anom else 0,
        )

        # Support dynamic 108-action / 5-channel parallel small-model decomposition on action-catalog nodes
        req_dir: dict[str, Any] | None = None
        decomp_dir: dict[str, Any] | None = None
        temp_bb = Blackboard(seed=1030)
        if act >= 3:
            temp_bb.objective.phase = "S3_CALL_EMPTY_CHAIR"

        if player_text.strip():
            act_match = match_player_action_request(player_text, temp_bb, allow_generic_fallback=False)
            if act_match is not None:
                req_dir = act_match.to_plan_directive()
            elif is_unmapped_action_demand(player_text):
                sm_res = self.motion_decomposer.decompose(player_text, temp_bb)
                if sm_res is not None:
                    decomp_dir = sm_res[0].to_decomposed_directive(variant="anomaly" if act >= 3 else "normal")

        if req_dir is None and decomp_dir is None:
            req_dir = {
                "code": embodied_spec["motion_code"],
                "id": embodied_spec["motion_plan_id"],
                "skill_id": embodied_spec["motion_skill_id"],
                "zh": embodied_spec["motion_zh"],
                "category": embodied_spec["motion_category"],
                "clip_name": embodied_spec.get("clip_name"),
                "leave_chair": bool(embodied_spec["leave_chair"]),
                "learn_first": bool(embodied_spec["learn_first"]),
                "variant": "anomaly" if is_anom else "normal",
                "visage_id": embodied_spec["visage_id"],
                "same_frame_sfx_id": embodied_spec["same_frame_sfx_id"],
            }

        v2_plan = MotionBridge.to_motions_v2(
            intent,
            preempt_reason=f"monet_{embodied_spec['motion_code'].lower()}",
            requested_action=req_dir,
            decomposed_action=decomp_dir,
        )
        v2_plan["monet_visage_id"] = embodied_spec["visage_id"]
        v2_plan["same_frame_sfx_id"] = embodied_spec["same_frame_sfx_id"]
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
        return v2_plan, legacy, scheduled_effectors

    def execute_node_plan(
        self,
        plan_or_choice_id: dict[str, Any] | str,
        *,
        player_text: str = "",
        epistemic_views: dict[str, list[str]] | None = None,
        possessed_actors: list[str] | None = None,
    ) -> ExecutedNodeTurn:
        """Executes a `Monet` `AgentNodeExecutionPlan` (either live dict from `MonetSession` or by `choice_id`)."""
        t0 = time.perf_counter()
        if isinstance(plan_or_choice_id, str):
            plan = get_monet_choice_plan(plan_or_choice_id)
        elif isinstance(plan_or_choice_id, dict):
            cid = str(plan_or_choice_id.get("choice_id", ""))
            if not cid:
                raise UnregisteredMonetContractError("Execution plan missing required 'choice_id'.")
            # Fail-fast verify choice_id is registered in Monet
            get_monet_choice_plan(cid)
            plan = plan_or_choice_id
        else:
            raise TypeError(f"Expected plan dict or choice_id str, got {type(plan_or_choice_id).__name__}")

        views = epistemic_views or {}
        possessed_set = set(possessed_actors or ())
        actor_actions: list[dict[str, Any]] = list(plan.get("actor_actions", ()))

        lines: list[CharacterLine] = []
        rewrites: list[str] = []
        immediate_chase = False

        for act_spec in actor_actions:
            tp = act_spec.get("truth_payload")
            if tp and tp.get("trigger_immediate_chase"):
                immediate_chase = True

        if len(actor_actions) > 1:
            with ThreadPoolExecutor(max_workers=min(4, len(actor_actions))) as pool:
                futs = [
                    pool.submit(
                        self.execute_actor_speech,
                        act_spec,
                        player_text=player_text,
                        recent_dialogue=views.get(str(act_spec["actor_id"])),
                        possessed=(str(act_spec["actor_id"]) in possessed_set),
                    )
                    for act_spec in actor_actions
                ]
                for f in futs:
                    res = f.result()
                    lines.extend(res.lines)
                    rewrites.extend(res.linter_rewrites)
                    if res.truth_leak_blocked:
                        rewrites.append(f"{res.actor_id}:blocked_truth_leak")
        elif len(actor_actions) == 1:
            act_spec = actor_actions[0]
            res = self.execute_actor_speech(
                act_spec,
                player_text=player_text,
                recent_dialogue=views.get(str(act_spec["actor_id"])),
                possessed=(str(act_spec["actor_id"]) in possessed_set),
            )
            lines.extend(res.lines)
            rewrites.extend(res.linter_rewrites)
            if res.truth_leak_blocked:
                rewrites.append(f"{res.actor_id}:blocked_truth_leak")

        emb = plan["embodied_action"]
        v2_plan, legacy, effectors = self._compile_embodied_plan(
            emb,
            act=int(plan.get("act", 1)),
            player_text=player_text,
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
        )
