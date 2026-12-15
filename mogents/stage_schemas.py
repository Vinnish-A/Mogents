"""Payloads shared by the Monet graph and stage router."""

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


def _clip(v: Any, limit: int) -> str:
    if v is None:
        return ""
    s = str(v).replace("\r", " ").replace("\n", " ").strip()
    return s[:limit]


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


class GhostPenReq(BaseModel):
    sid: str = ""
    use_llm: bool = False


class CheckpointReq(BaseModel):
    sid: str
    action: Literal["save", "restore", "sync_flags"] = "sync_flags"
    slot: str = "before_underworld"
    flags: dict[str, Any] = Field(default_factory=dict)


class ForgetReq(BaseModel):
    sid: str = ""
    pid: str = ""
