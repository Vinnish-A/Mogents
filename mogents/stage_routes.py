"""Mogents stage orchestration and Monet story sessions."""
from __future__ import annotations

import asyncio
import logging
import re
import threading
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import dialogue, storage
from .live_schemas import NameVerdict
from monet.story import StorySessions

from monet import (
    StateDomainError,
    project_omega_bright_space,
    render_omega_bright_space_html,
)
from monet.runtime import generate_world_truth
from mogents.bridge import MogentsSessionManager
from mogents.monet_contract import (
    UnregisteredMonetContractError,
    get_monet_choice_plan,
)
from .stage_schemas import (
    CheckpointReq,
    ClassifyChoiceReq,
    ExecuteNodeReq,
    ForgetReq,
    GhostPenReq,
    SessionInitReq,
)

log = logging.getLogger("mogents")

_mgr_lock = threading.RLock()
_manager: MogentsSessionManager | None = None
_session_authority: dict[str, dict[str, Any]] = {}


stories = StorySessions()


class SessionStateSyncReq(BaseModel):
    sid: str = ""
    seed: int | None = None
    active_slot: int | None = None
    door_pin: str | None = None
    door_pin_ranks: dict[str, int] | None = None
    true_room: str | None = None
    exited_actors: list[str] | None = None
    qbox_solution_not_asked: bool | None = None
    door_1f_first_try: bool | None = None
    non_true_rooms_entered: int | None = None
    saw_1f_inner_notice: bool | None = None
    reset_taints: bool = False


class ExtendedVerifyDoorReq(BaseModel):
    sid: str = ""
    code: str = ""
    used_key: bool = False
    entered_room: str = ""
    exited_actors: list[str] | None = None


class SessionExecuteNodeReq(ExecuteNodeReq):
    sid: str = ""


class V6StepReq(BaseModel):
    sid: str = ""
    act: int = 1
    channel: str = "public"
    text: str = ""
    node_id: str = ""
    window_tag: str = ""
    player_name: str | None = None
    day0_seen: bool | None = None
    visited_underworld: bool | None = None
    forwarded_qbox: dict[str, str] | None = None
    proprioception: dict[str, Any] | None = None
    paid: bool = False  # 付了积分的点播（/200 描述、/80）；动作窗口里只有付过的才照做


_ZW_RE = re.compile(r"[\u200b-\u200f\u2028-\u202f\ufeff]")


def _derive_seeded_world(seed: int) -> tuple[str, dict[str, int], str]:
    """Unified Monet world-truth generator (4 distinct ranks in 1..9 + 3F-6F target room avoiding 314)."""
    wt = generate_world_truth(int(seed) & 0xFFFFFFFF)
    vr = wt.victim_ranks
    pin_ranks = {
        "host0": int(vr["host0"]),
        "juzi412": int(vr["juzi412"]),
        "ayou655": int(vr["ayou655"]),
        "xiaolin868": int(vr["xiaolin868"]),
    }
    rm = str(wt.target_room).strip()
    true_room = f"0{rm}" if len(rm) == 3 else rm
    return str(wt.door_1f_password), pin_ranks, true_room


def _get_or_init_auth(sid: str, seed: int | None = None) -> dict[str, Any]:
    eff_sid = (sid or "").strip()[:48] or "default_session"
    with _mgr_lock:
        rec = _session_authority.get(eff_sid)
        if rec is None:
            eff_seed = int(seed) if seed is not None else 20261213
            pin, ranks, true_room = _derive_seeded_world(eff_seed)
            rec = {
                "sid": eff_sid,
                "seed": eff_seed,
                "active_slot": 1,
                "door_pin": pin,
                "door_pin_ranks": ranks,
                "true_room": true_room,
                "exited_actors": [],
                "door_attempts": [],
                "monet_trace": [],
                # Monotonic session-level taints (immune to save-slot reloads within a session!)
                "qbox_solution_not_asked": True,
                "door_1f_first_try": True,
                "non_true_rooms_entered": 0,
                "saw_1f_inner_notice": False,
                "door_1f_unlocked": False,
                "pushed_true_room": False,
            }
            _session_authority[eff_sid] = rec
        return rec


def _is_pure_bright_space_unlocked(rec: dict[str, Any]) -> bool:
    return (
        bool(rec.get("door_1f_unlocked"))
        and bool(rec.get("pushed_true_room"))
        and bool(rec.get("qbox_solution_not_asked"))
        and len(rec.get("exited_actors") or []) == 0
        and bool(rec.get("door_1f_first_try"))
        and int(rec.get("non_true_rooms_entered") or 0) == 0
    )


def _public_auth_view(rec: dict[str, Any]) -> dict[str, Any]:
    pin = str(rec.get("door_pin") or "")
    worn = sorted({ch for ch in pin if ch.isdigit()})
    out: dict[str, Any] = {
        "ok": True,
        "sid": rec["sid"],
        "seed": rec["seed"],
        "activeSlot": rec["active_slot"],
        "doorPinRanks": dict(rec.get("door_pin_ranks") or {}),
        "wornDigits": worn,
        "exitedActors": list(rec.get("exited_actors") or []),
        "doorAttemptsCount": len(rec.get("door_attempts") or []),
        "monetTraceCount": len(rec.get("monet_trace") or []),
        "taints": {
            "qboxSolutionNotAsked": bool(rec["qbox_solution_not_asked"]),
            "door1fFirstTry": bool(rec["door_1f_first_try"]),
            "nonTrueRoomsEntered": int(rec["non_true_rooms_entered"]),
            "saw1fInnerNotice": bool(rec["saw_1f_inner_notice"]),
        },
    }
    return out


def set_manager(mgr: MogentsSessionManager | None) -> None:
    """Test hook allowing deterministic fake LLM injection without touching disk secrets."""
    global _manager
    with _mgr_lock:
        _manager = mgr


def get_manager() -> MogentsSessionManager:
    global _manager
    with _mgr_lock:
        if _manager is None:
            _manager = MogentsSessionManager(llm=dialogue.client(), enable_live_probe=True)
        return _manager


def is_registered_action_request(text: str) -> bool:
    """Returns True when player text matches one of the 155 registered Motions primitives or composable 5-channel action demands."""
    raw = (text or "").strip()
    if not raw:
        return False
    from mogents.systems.action_requests import is_unmapped_action_demand, match_player_action_request
    return bool(
        match_player_action_request(raw, allow_generic_fallback=False) is not None
        or is_unmapped_action_demand(raw)
    )


def forget(pid_or_sid: str) -> bool:
    """Clears in-memory Mogents session state when `/api/forget` or `/api/board/forget` runs."""
    removed_story = stories.forget(pid_or_sid)
    removed_auth = False
    if pid_or_sid:
        with _mgr_lock:
            removed_auth = _session_authority.pop(pid_or_sid.strip()[:48], None) is not None
    if _manager is None or not pid_or_sid:
        return removed_auth or removed_story
    return bool(_manager.forget_session(pid_or_sid) or removed_auth or removed_story)


async def check_name_for_momo(name: str, *, sid: str = "") -> tuple[NameVerdict, dict[str, Any]]:
    """Unified nickname check for `/api/name`, returning both Momo's `NameVerdict` and extended Mogents metadata."""
    mgr = get_manager()
    eff_sid = (sid or "").strip()[:48] or f"anon_name_{abs(hash(name)) % 100000}"
    raw = await asyncio.to_thread(mgr.review_nickname, sid=eff_sid, nickname=name[:16])
    verdict_model = NameVerdict(
        verdict=raw.get("verdict", "ok"),
        category=raw.get("category", "none"),
        confidence=float(raw.get("confidence", 0.9)),
        reading=str(raw.get("reading", ""))[:60],
        looks_real=bool(raw.get("looks_real", raw.get("verdict") == "ok")),
    )
    return verdict_model, raw


router = APIRouter(prefix="/api/mogents", tags=["mogents"])


@router.get("/health")
async def mogents_health() -> dict[str, Any]:
    from mogents.corpus_hook import CorpusPrechecker
    from mogents.systems.action_requests import ACTION_CATALOG, DEFAULT_FALLBACK_ACTION_ID

    reg = stories.registry
    report = reg.freeze()
    pre = CorpusPrechecker()
    active = _manager.active_session_count if _manager is not None else 0
    return {
        "ok": True,
        "engine": "mogents",
        "role": "monet_ssot+mogents_agent_executor",
        "version": "0.6.0",
        "monet_version": reg.version,
        "monet_supernodes": report.supernode_count,
        "monet_choices": report.choice_branch_count,
        "monet_motions": report.motion_count,
        "parallel_channels": 5,
        "corpus_triggers": len(pre.exact_map),
        "copypasta_templates": len(pre.templates),
        "requested_actions_catalog": len(ACTION_CATALOG),
        "default_fallback_action": DEFAULT_FALLBACK_ACTION_ID,
        "active_sessions": active,
    }


@router.post("/classify-choice")
async def mogents_classify_choice(req: ClassifyChoiceReq) -> dict[str, Any]:
    mgr = get_manager()
    try:
        return await asyncio.to_thread(
            mgr.classify_monet_choice,
            node_id=req.node_id,
            player_text=req.text,
            channel=req.channel,
            candidates=req.candidates,
            recent_context=req.recent_context,
            sid=req.sid,
        )
    except UnregisteredMonetContractError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/execute-node")
async def mogents_execute_node(req: SessionExecuteNodeReq) -> dict[str, Any]:
    mgr = get_manager()
    try:
        out = await asyncio.to_thread(
            mgr.execute_monet_node,
            choice_id=req.choice_id,
            plan=req.plan,
            player_text=req.text,
            epistemic_views=req.epistemic_views,
            possessed_actors=req.possessed_actors,
            sid=req.sid,
            proprioception=req.proprioception,
            detected_player_fact=req.detected_player_fact,
        )
    except UnregisteredMonetContractError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    cid = str(out.get("choice_id") or "")
    if req.sid and cid:
        plan_tpl = get_monet_choice_plan(cid)
        muts = plan_tpl.get("applied_mutations") or {}
        with _mgr_lock:
            rec = _get_or_init_auth(req.sid)
            if cid not in rec["monet_trace"]:
                rec["monet_trace"].append(cid)
            if muts.get("qbox_solution_clean") == "TAINTED_ASKED":
                rec["qbox_solution_not_asked"] = False
    return out


@router.post("/session")
async def mogents_session(req: SessionInitReq | None = None) -> dict[str, Any]:
    mgr = get_manager()
    payload = req or SessionInitReq()
    entry = await asyncio.to_thread(mgr.create_session, sid=payload.sid or None, seed=payload.seed)
    summary = await asyncio.to_thread(mgr.public_session_summary, entry.sid)
    rec = _get_or_init_auth(entry.sid, payload.seed)
    summary["taints"] = _public_auth_view(rec)["taints"]
    summary["doorPinRanks"] = dict(rec["door_pin_ranks"])
    return summary


@router.get("/session-state")
async def mogents_get_session_state(
    sid: str = Query("default_session"),
) -> dict[str, Any]:
    rec = _get_or_init_auth(sid)
    return _public_auth_view(rec)


@router.post("/session-state")
async def mogents_sync_session_state(req: SessionStateSyncReq) -> dict[str, Any]:
    with _mgr_lock:
        rec = _get_or_init_auth(req.sid, req.seed)
        if req.reset_taints:
            rec["qbox_solution_not_asked"] = True
            rec["door_1f_first_try"] = True
            rec["non_true_rooms_entered"] = 0
            rec["saw_1f_inner_notice"] = False
            rec["door_attempts"] = []
            rec["door_1f_unlocked"] = False
            rec["pushed_true_room"] = False
            rec["monet_trace"] = []
        if req.seed is not None:
            rec["seed"] = int(req.seed)
        if req.active_slot is not None and 1 <= int(req.active_slot) <= 6:
            rec["active_slot"] = int(req.active_slot)
        if req.door_pin and len(req.door_pin.strip()) == 4 and req.door_pin.strip().isdigit():
            pin = req.door_pin.strip()
            if all(ch != "0" for ch in pin) and len(set(pin)) == 4:
                rec["door_pin"] = pin
        if req.door_pin_ranks and isinstance(req.door_pin_ranks, dict):
            _rk_map = {"host0": "host0", "day0_host": "host0", "juzi412": "juzi412", "day412_juzi": "juzi412", "ayou655": "ayou655", "day655_ayou": "ayou655", "xiaolin868": "xiaolin868", "day868_xiaolin": "xiaolin868"}
            cleaned = {
                _rk_map[k]: int(v)
                for k, v in req.door_pin_ranks.items()
                if k in _rk_map and isinstance(v, (int, float)) and 1 <= int(v) <= 9
            }
            if len(cleaned) == 4 and len(set(cleaned.values())) == 4:
                rec["door_pin_ranks"] = cleaned
                rec["door_pin"] = f"{cleaned['host0']}{cleaned['juzi412']}{cleaned['ayou655']}{cleaned['xiaolin868']}"
        if req.true_room:
            rm = str(req.true_room).strip().replace(":", "")
            if len(rm) == 3 and rm.isdigit():
                rm = "0" + rm
            if len(rm) == 4 and rm.isdigit():
                rec["true_room"] = rm
        if req.exited_actors is not None:
            rec["exited_actors"] = [str(x).strip()[:16] for x in req.exited_actors if str(x).strip()][:4]

        # Monotonic session-level taint merges (reloading an old slot cannot scrub taints!)
        if req.qbox_solution_not_asked is False:
            rec["qbox_solution_not_asked"] = False
        if req.door_1f_first_try is False:
            rec["door_1f_first_try"] = False
        if req.non_true_rooms_entered is not None:
            rec["non_true_rooms_entered"] = max(int(rec["non_true_rooms_entered"]), max(0, int(req.non_true_rooms_entered)))
        if req.saw_1f_inner_notice is True:
            rec["saw_1f_inner_notice"] = True

        if _manager is not None and req.sid:
            try:
                _manager.manage_checkpoint(
                    sid=rec["sid"],
                    action="sync_flags",
                    flags={
                        "qbox_solution_not_asked": rec["qbox_solution_not_asked"],
                        "door_1f_first_try": rec["door_1f_first_try"],
                        "non_true_rooms_entered": rec["non_true_rooms_entered"],
                        "saw_1f_inner_notice": rec["saw_1f_inner_notice"],
                    },
                )
            except Exception:
                pass

        return _public_auth_view(rec)


def _record_sessionlog(sid: str, kind: str, stage: int | None, out: dict[str, Any]) -> None:
    if not sid or not isinstance(out, dict):
        return
    try:
        beat = out.get("beat") or {}
        d: dict[str, Any] = {
            "kind": kind,
            "ok": bool(out.get("ok")),
            "ms": out.get("ms", 0),
        }
        if beat.get("reply"):
            d["reply"] = beat["reply"]
        if beat.get("viewers"):
            d["viewers"] = [{"name": v.get("name"), "text": v.get("text")} for v in beat["viewers"] if isinstance(v, dict)]
        if out.get("scheduled_effectors"):
            d["effectors"] = [e.get("effector_id") for e in out["scheduled_effectors"] if isinstance(e, dict)]
        storage.record(sid, f"srv:mogents:{kind}", stage, **d)
    except Exception as exc:
        log.info("sessionlog mogents error %s", type(exc).__name__)


_FULL_BODY_DANCE_CODES = {
    *(f"M{i:02d}" for i in range(1, 21)),
    "M71", "M72", "M73", "M74", "M75", "M80", "M85", "M88", "M90", "M92", "M94", "M95", "M104", "M109",
}


class ReopenQuestionBox(BaseModel):
    sid: str


@router.post("/qbox/reopen")
def reopen_qbox(req: ReopenQuestionBox):
    entry = get_manager().get_or_create_session(req.sid)
    with entry.lock:
        entry.harness.stage.reopen_qbox()
    return {"ok": True, "qbox_closed": False}


@router.post("/v6-step")
async def mogents_v6_step(req: V6StepReq) -> dict[str, Any]:
    clean_txt = _ZW_RE.sub("", req.text or "").strip()
    if not clean_txt:
        return {"ok": False, "why": "empty"}
    mgr = get_manager()
    eff_sid = req.sid or "default_session"
    out = await asyncio.to_thread(
        mgr.run_v6_step,
        sid=eff_sid,
        act=max(0, min(5, int(req.act))),
        channel=(req.channel or "public").strip()[:32],
        player_text=clean_txt[:160],
        node_id=(req.node_id or "").strip()[:64],
        window_tag=(req.window_tag or "").strip()[:48],
        player_name=(req.player_name or "").strip()[:16] or None,
        day0_seen=req.day0_seen,
        visited_underworld=req.visited_underworld,
        forwarded_qbox=req.forwarded_qbox,
        proprioception=req.proprioception,
        paid=bool(req.paid),
    )
    if not out.get("ok"):
        return out

    # Enrich motions_v2_plan + scheduled_effectors + ghost_suggestions for unified frontend actuation
    dec = str(out.get("decision") or "")
    m_code = str(out.get("motion_code") or "")
    v2_plan = dict(out.get("motions_v2_plan") or {})
    r_tier_str = str(out.get("route_tier") or "")
    if dec.startswith(("perform_action:", "fallback_M65:")) or r_tier_str.startswith("tier2_proprio:anaphoric_repeat:"):
        from mogents.systems.action_requests import REQUESTED_ACTIONS_BY_ID, match_player_action_request

        skip_learn = "habituated_skip_learn" in dec or r_tier_str.startswith("tier2_proprio:anaphoric_repeat:")
        matched = match_player_action_request(clean_txt, allow_generic_fallback=False)
        spec = matched.spec if matched is not None else REQUESTED_ACTIONS_BY_ID.get(m_code)
        if spec is not None and not dec.startswith("fallback_M65:"):
            req_act = matched.to_plan_directive() if matched is not None else {
                "id": spec.plan_id,
                "code": spec.code,
                "skill_id": spec.skill_id,
                "leave_chair": spec.leave_chair,
                "breakdown_steps": spec.resolved_breakdown_steps(),
                **({"clip_name": spec.clip_name} if spec.clip_name else {}),
            }
            req_act["title"] = spec.zh
            req_act["learn_first"] = False if skip_learn else bool(spec.learn_first or "unlisted_monitor" in dec)
            if skip_learn:
                req_act["learn_first"] = False
                v2_plan["skip_monitor_learn"] = True
        else:
            req_act = {
                "id": "m65_nailoong_belly_laugh" if m_code == "M65" else m_code.lower(),
                "code": m_code,
                "clip_name": "nailoong_belly_laugh" if m_code == "M65" else "",
                "learn_first": False if skip_learn else ("unlisted_monitor" in dec),
                "leave_chair": m_code in _FULL_BODY_DANCE_CODES,
                "is_fallback": m_code == "M65",
            }
        v2_plan["requested_action"] = req_act
    if int(req.act) >= 2:
        v2_plan["exclude_idle_groups"] = ["drink"]
    out["motions_v2_plan"] = v2_plan
    out["monet_visage_id"] = out.get("visage_id") or ""
    effs = list(out.get("effectors") or [])
    out["scheduled_effectors"] = [{"effector_id": str(e), "delay_sec": 0.0} for e in effs if e]
    if out.get("composer_gray"):
        out["ghost_suggestions"] = [str(out["composer_gray"])]

    muts = out.get("mutations") or {}
    if req.sid:
        with _mgr_lock:
            rec = _get_or_init_auth(req.sid)
            if muts.get("qbox_solution_clean") == "TAINTED_ASKED":
                rec["qbox_solution_not_asked"] = False
            tag_step = f"v6:{out.get('stage_card_key')}:{dec}"[:72]
            v6_list = rec.setdefault("v6_trace", [])
            if tag_step not in v6_list:
                v6_list.append(tag_step)
    _record_sessionlog(req.sid, f"v6:{req.channel}", req.act, out)
    return out


@router.post("/ghost-pen")
async def mogents_ghost_pen(req: GhostPenReq) -> dict[str, Any]:
    mgr = get_manager()
    return await asyncio.to_thread(mgr.generate_ghost_pen, sid=req.sid, use_llm=req.use_llm)


@router.post("/checkpoint")
async def mogents_checkpoint(req: CheckpointReq) -> dict[str, Any]:
    mgr = get_manager()
    rec = _get_or_init_auth(req.sid)
    merged_flags = dict(req.flags or {})
    with _mgr_lock:
        if merged_flags.get("qbox_solution_not_asked") is False:
            rec["qbox_solution_not_asked"] = False
        if merged_flags.get("door_1f_first_try") is False:
            rec["door_1f_first_try"] = False
        if "non_true_rooms_entered" in merged_flags:
            rec["non_true_rooms_entered"] = max(int(rec["non_true_rooms_entered"]), int(merged_flags["non_true_rooms_entered"] or 0))
        if merged_flags.get("saw_1f_inner_notice") is True:
            rec["saw_1f_inner_notice"] = True

    res = await asyncio.to_thread(
        mgr.manage_checkpoint,
        sid=req.sid,
        action=req.action,
        slot=req.slot,
        flags=merged_flags,
    )
    if req.action == "restore":
        await asyncio.to_thread(
            mgr.manage_checkpoint,
            sid=req.sid,
            action="sync_flags",
            slot=req.slot,
            flags={
                "qbox_solution_not_asked": rec["qbox_solution_not_asked"],
                "door_1f_first_try": rec["door_1f_first_try"],
                "non_true_rooms_entered": rec["non_true_rooms_entered"],
                "saw_1f_inner_notice": rec["saw_1f_inner_notice"],
            },
        )
    res["taints"] = _public_auth_view(rec)["taints"]
    return res


@router.post("/verify-door")
async def mogents_verify_door(req: ExtendedVerifyDoorReq) -> dict[str, Any]:
    with _mgr_lock:
        rec = _get_or_init_auth(req.sid)
        if req.exited_actors is not None:
            rec["exited_actors"] = [str(x).strip()[:16] for x in req.exited_actors if str(x).strip()][:4]

        code = (req.code or "").strip()[:8]
        if req.used_key:
            rec["door_1f_first_try"] = False
            rec["door_1f_unlocked"] = True
            matched = True
        elif code:
            rec["door_attempts"].append(code)
            matched = code == rec["door_pin"]
            if not matched:
                rec["door_1f_first_try"] = False
            else:
                rec["door_1f_unlocked"] = True
        else:
            matched = bool(rec["door_1f_unlocked"])

        if req.entered_room:
            rm = str(req.entered_room).strip().replace(":", "")
            if len(rm) == 3 and rm.isdigit():
                rm = "0" + rm
            if rm and rm != rec["true_room"]:
                rec["non_true_rooms_entered"] = int(rec["non_true_rooms_entered"]) + 1
            elif rm and rm == rec["true_room"] and rec["door_1f_unlocked"]:
                rec["pushed_true_room"] = True

        pure_4_gates = (
            bool(rec["qbox_solution_not_asked"])
            and len(rec["exited_actors"]) == 0
            and bool(rec["door_1f_first_try"])
            and int(rec["non_true_rooms_entered"]) == 0
        )

        return {
            "ok": True,
            "sid": rec["sid"],
            "matched": matched,
            "unlocked": bool(rec["door_1f_unlocked"]),
            "attempts": len(rec["door_attempts"]),
            "door_1f_first_try": bool(rec["door_1f_first_try"]),
            "pure_route_qualified": bool(matched and pure_4_gates),
            "bright_space_ready": _is_pure_bright_space_unlocked(rec),
            "taints": _public_auth_view(rec)["taints"],
        }


def _build_bright_space_projection_for_session(sid: str) -> dict[str, Any]:
    with _mgr_lock:
        rec = _get_or_init_auth(sid)
        if not _is_pure_bright_space_unlocked(rec):
            raise HTTPException(status_code=403, detail="bright_space_locked")
        reg = stories.registry
        chosen = [c for c in (rec.get("monet_trace") or []) if c in reg.choices_by_id]
        if not chosen:
            chosen = list(reg.preset_traces["trace_omega"].chosen_branch_ids)
        elif "end.omega.push_true_door_enter_bright_space" not in chosen:
            chosen.append("end.omega.push_true_door_enter_bright_space")
        rm = str(rec.get("true_room") or "0411")
        dur_room = f"{rm[:2]}:{rm[2:]}" if len(rm) == 4 else rm
        pin = str(rec.get("door_pin") or "")
        worn = [int(ch) for ch in sorted({c for c in pin if c.isdigit()})]
        seed = int(rec.get("seed") or 20261213)

    return project_omega_bright_space(
        reg,
        chosen,
        run_seed=seed,
        door_1f_password=pin,
        day0_duration_room=dur_room,
        worn_digits=worn,
    )


@router.get("/bright-space")
async def mogents_bright_space_json(sid: str = Query(...)) -> dict[str, Any]:
    projected = await asyncio.to_thread(_build_bright_space_projection_for_session, sid)
    storage.record(sid, "srv:mogents:bright_space", 5, ok=True, nodes=len(projected["visited_supernodes"]))
    return {"ok": True, "projection": projected}


@router.get("/bright-space/view", response_class=HTMLResponse)
async def mogents_bright_space_html(sid: str = Query(...)) -> HTMLResponse:
    def _render() -> str:
        projected = _build_bright_space_projection_for_session(sid)
        return render_omega_bright_space_html(stories.registry, projected)

    html = await asyncio.to_thread(_render)
    storage.record(sid, "srv:mogents:bright_space_view", 5, ok=True)
    return HTMLResponse(content=html, headers={"Cache-Control": "no-store"})


@router.get("/ledger")
async def mogents_ledger(sid: str = Query("default_session")) -> dict[str, Any]:
    rec = _get_or_init_auth(sid)
    view = _public_auth_view(rec)
    t = view.get("taints") or {}
    exited = list(view.get("exitedActors") or [])
    omega_ok = bool(
        t.get("qboxSolutionNotAsked", True)
        and t.get("door1fFirstTry", True)
        and int(t.get("nonTrueRoomsEntered", 0)) == 0
        and len(exited) == 0
    )
    return {
        "ok": True,
        "sid": view.get("sid", sid),
        "qbox_solution_not_asked": bool(t.get("qboxSolutionNotAsked", True)),
        "door_1f_first_try": bool(t.get("door1fFirstTry", True)),
        "non_true_rooms_entered": int(t.get("nonTrueRoomsEntered", 0)),
        "saw_1f_inner_notice": bool(t.get("saw1fInnerNotice", False)),
        "exited_actors": exited,
        "door_pin_ranks": view.get("doorPinRanks", {}),
        "omega_eligible": omega_ok,
        "apex_eligible": omega_ok,
    }


@router.post("/forget")
async def mogents_forget(req: ForgetReq) -> dict[str, Any]:
    removed = forget(req.sid or req.pid)
    return {"ok": True, "removed": removed}

def _submit(operation, sid, value):
    try:
        return operation(sid, value)
    except StateDomainError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.get("/story/graph")
def story_graph():
    return stories.graph()


@router.get("/story/{sid}")
def story_current(sid: str):
    return stories.current(sid)


@router.post("/story/{sid}/choose/{choice_id}")
def story_choose(sid: str, choice_id: str):
    return _submit(stories.choose, sid, choice_id)


@router.post("/story/{sid}/save/{slot}")
def story_save(sid: str, slot: int):
    return _submit(stories.save, sid, slot)


@router.post("/story/{sid}/restore/{slot}")
def story_restore(sid: str, slot: int):
    return _submit(stories.restore, sid, slot)
