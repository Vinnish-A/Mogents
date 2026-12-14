"""FastAPI Router & Standalone Microservice Factory for `Mogents` (`mogents/server.py`).

Exposes both:
1. Decoupled `Monet` Agent Node Executor endpoints (`/classify-choice`, `/execute-node`) where `Monet` owns all
   finite-state branching and `Mogents` executes bounded node classification, proprioceptive modulation,
   5-layer session memory updates, speech realization, & motion plans.
2. Backward-compatible `Momo` v5 session endpoints (`/session`, `/turn`, `/qbox`, `/nickname`, `/ghost-pen`,
   `/checkpoint`, `/verify-door`, `/forget`).
"""
from __future__ import annotations

import asyncio
from typing import Any, Literal

from fastapi import APIRouter, FastAPI, HTTPException
from pydantic import BaseModel, Field, field_validator

from .bridge import MogentsSessionManager
from .monet_contract import UnregisteredMonetContractError, load_monet_bundle


def _clip(v: Any, limit: int) -> str:
    if v is None:
        return ""
    s = str(v).replace("\r", " ").replace("\n", " ").strip()
    return s[:limit]


class ChatMsgItem(BaseModel):
    id: str = ""
    user: str = ""
    text: str = ""
    self_: bool = Field(False, alias="self")

    model_config = {"populate_by_name": True}


class SessionInitReq(BaseModel):
    sid: str = ""
    seed: int | None = None


class ClassifyChoiceReq(BaseModel):
    """`Monet -> Mogents` node-scoped choice classification request."""

    sid: str = ""
    node_id: str
    text: str = ""
    channel: str = "public"
    candidates: list[dict[str, Any]] | None = None
    recent_context: list[str] = Field(default_factory=list)

    @field_validator("sid", mode="before")
    @classmethod
    def _v_sid(cls, v: Any) -> str:
        return _clip(v, 48)

    @field_validator("node_id", mode="before")
    @classmethod
    def _v_nid(cls, v: Any) -> str:
        return _clip(v, 64)

    @field_validator("text", mode="before")
    @classmethod
    def _v_txt(cls, v: Any) -> str:
        return _clip(v, 160)


class ExecuteNodeReq(BaseModel):
    """`Monet -> Mogents` `AgentNodeExecutionPlan` realization request with optional `sid` & 60 Hz `proprioception`."""

    sid: str = ""
    choice_id: str = ""
    plan: dict[str, Any] | None = None
    text: str = ""
    epistemic_views: dict[str, list[str]] = Field(default_factory=dict)
    possessed_actors: list[str] = Field(default_factory=list)
    proprioception: dict[str, Any] | None = None
    detected_player_fact: str | None = None

    @field_validator("sid", mode="before")
    @classmethod
    def _v_sid(cls, v: Any) -> str:
        return _clip(v, 48)

    @field_validator("choice_id", mode="before")
    @classmethod
    def _v_cid(cls, v: Any) -> str:
        return _clip(v, 80)

    @field_validator("text", mode="before")
    @classmethod
    def _v_txt(cls, v: Any) -> str:
        return _clip(v, 160)


class MogentsTurnReq(BaseModel):
    """Accepts both clean Mogents turn requests AND Momo v5 `TurnReq`-shaped payloads."""

    sid: str = ""
    text: str = ""
    question: str = ""
    msgs: list[ChatMsgItem] = Field(default_factory=list)
    kind: str = "chat"
    channel: Literal["public", "qbox", "dm:27", "dm:夜航"] = "public"
    mode: Literal["auto", "fast_merged", "two_stage"] = "auto"
    refresh_ghost_pen: bool = False
    to: str = ""
    stage: int | None = None
    elapsed_sec: int | None = None
    rooster_crowed: bool | None = None
    chair_empty: bool | None = None
    tablemate_active: bool | None = None
    alive: list[str] | None = None
    facts: list[str] | None = None
    state: dict[str, Any] | None = None
    proprioception: dict[str, Any] | None = None

    @field_validator("sid", mode="before")
    @classmethod
    def _v_sid(cls, v: Any) -> str:
        return _clip(v, 48)

    @field_validator("text", "question", mode="before")
    @classmethod
    def _v_txt(cls, v: Any) -> str:
        return _clip(v, 160)

    def resolved_text(self) -> str:
        if self.text:
            return self.text
        if self.question:
            return self.question
        for m in reversed(self.msgs):
            if m.self_ and m.text.strip():
                return _clip(m.text, 160)
        for m in reversed(self.msgs):
            if m.text.strip():
                return _clip(m.text, 160)
        return ""

    def resolved_channel(self) -> Literal["public", "qbox", "dm:27", "dm:夜航"]:
        if self.channel != "public":
            return self.channel
        if self.kind == "qbox" or (self.question and not self.text):
            return "qbox"
        return "public"


class NicknameReq(BaseModel):
    sid: str = ""
    name: str = ""
    nickname: str = ""

    def resolved_name(self) -> str:
        return _clip(self.name or self.nickname, 24)


class GhostPenReq(BaseModel):
    sid: str = ""
    use_llm: bool = False


class CheckpointReq(BaseModel):
    sid: str
    action: Literal["save", "restore", "sync_flags"] = "sync_flags"
    slot: str = "before_underworld"
    flags: dict[str, Any] = Field(default_factory=dict)


class VerifyDoorReq(BaseModel):
    sid: str
    code: str = ""


class ForgetReq(BaseModel):
    sid: str = ""
    pid: str = ""


def create_mogents_router(
    manager: MogentsSessionManager | None = None,
    *,
    prefix: str = "/api/mogents",
) -> APIRouter:
    """Builds a FastAPI `APIRouter` exposing all `/api/mogents/*` endpoints."""
    mgr = manager or MogentsSessionManager()
    router = APIRouter(prefix=prefix, tags=["mogents"])

    @router.get("/health")
    async def mogents_health() -> dict[str, Any]:
        bundle = load_monet_bundle()
        return {
            "ok": True,
            "engine": "mogents",
            "role": "agent_node_executor",
            "version": "0.4.0",
            "monet_schema": bundle["schema_version"],
            "monet_nodes": len(bundle["nodes"]),
            "monet_choice_plans": len(bundle["choice_execution_templates"]),
            "monet_motions": len(bundle.get("motions", {})),
            "monet_visages": len(bundle.get("visages", {})),
            "corpus_triggers": len(mgr.shared_prechecker.exact_map),
            "copypasta_templates": len(mgr.shared_prechecker.templates),
            "active_sessions": mgr.active_session_count,
        }

    @router.post("/classify-choice")
    async def mogents_classify_choice(req: ClassifyChoiceReq) -> dict[str, Any]:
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
    async def mogents_execute_node(req: ExecuteNodeReq) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(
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

    @router.post("/session")
    async def mogents_session(req: SessionInitReq | None = None) -> dict[str, Any]:
        payload = req or SessionInitReq()
        entry = await asyncio.to_thread(
            mgr.create_session,
            sid=payload.sid or None,
            seed=payload.seed,
        )
        return await asyncio.to_thread(mgr.public_session_summary, entry.sid)

    @router.post("/turn")
    async def mogents_turn(req: MogentsTurnReq) -> dict[str, Any]:
        txt = req.resolved_text()
        if not txt:
            return {"ok": False, "why": "empty"}
        return await asyncio.to_thread(
            mgr.run_turn,
            sid=req.sid,
            player_text=txt,
            channel=req.resolved_channel(),
            mode=req.mode,
            refresh_ghost_pen=req.refresh_ghost_pen,
            target_at=req.to,
            stage=req.stage,
            elapsed_sec=req.elapsed_sec,
            rooster_crowed=req.rooster_crowed,
            chair_empty=req.chair_empty,
            tablemate_active=req.tablemate_active,
            alive_regulars=req.alive,
            known_facts=req.facts,
            momo_state=req.state,
            proprioception=req.proprioception,
        )

    @router.post("/qbox")
    async def mogents_qbox(req: MogentsTurnReq) -> dict[str, Any]:
        txt = req.resolved_text()
        if not txt:
            return {"ok": False, "why": "empty"}
        return await asyncio.to_thread(
            mgr.run_turn,
            sid=req.sid,
            player_text=txt,
            channel="qbox",
            mode="two_stage",
            refresh_ghost_pen=req.refresh_ghost_pen,
            stage=req.stage,
            elapsed_sec=req.elapsed_sec,
            rooster_crowed=req.rooster_crowed,
            chair_empty=req.chair_empty,
            tablemate_active=req.tablemate_active,
            alive_regulars=req.alive,
            known_facts=req.facts,
            momo_state=req.state,
            proprioception=req.proprioception,
        )

    @router.post("/nickname")
    async def mogents_nickname(req: NicknameReq) -> dict[str, Any]:
        raw = req.resolved_name()
        if not raw:
            return {
                "verdict": "reject",
                "category": "junk",
                "confidence": 1.0,
                "accepted": False,
                "mogents_category": "format",
                "ui_tier": 0,
                "ui_message": "名字控制在 1 到 12 个字之间，不要带链接或表情",
            }
        return await asyncio.to_thread(mgr.review_nickname, sid=req.sid, nickname=raw)

    @router.post("/ghost-pen")
    async def mogents_ghost_pen(req: GhostPenReq) -> dict[str, Any]:
        return await asyncio.to_thread(mgr.generate_ghost_pen, sid=req.sid, use_llm=req.use_llm)

    @router.post("/checkpoint")
    async def mogents_checkpoint(req: CheckpointReq) -> dict[str, Any]:
        return await asyncio.to_thread(
            mgr.manage_checkpoint,
            sid=req.sid,
            action=req.action,
            slot=req.slot,
            flags=req.flags,
        )

    @router.post("/verify-door")
    async def mogents_verify_door(req: VerifyDoorReq) -> dict[str, Any]:
        return await asyncio.to_thread(mgr.verify_door, sid=req.sid, entered_code=req.code)

    @router.post("/forget")
    async def mogents_forget(req: ForgetReq) -> dict[str, Any]:
        target = req.sid or req.pid
        removed = await asyncio.to_thread(mgr.forget_session, target)
        return {"ok": True, "removed": removed}

    return router


def create_app(manager: MogentsSessionManager | None = None) -> FastAPI:
    """Standalone FastAPI app factory (`uvicorn mogents.server:create_app --factory`)."""
    app = FastAPI(title="Mogents Agent Node Executor Service", docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(create_mogents_router(manager=manager))
    return app
