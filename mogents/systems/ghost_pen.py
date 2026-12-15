"""'Co-Holding the Pen' (`共执一笔`) Input Gray-Text Engine.

Implements the 3-stage folklore UI progression without ever presenting an 'AI Assistant':
1. `cozy_assist` (0-15m): Handy, natural casual danmaku pre-baked per beat so clicking feels effortless.
2. `mind_read_half` (15-22m): Unfinished half-clauses mirroring what the player just saw (paused VOD shadow, empty chair).
3. `pen_contention` (22-29m): Deterministic front-end keystroke struggle sequence (`我` -> delete -> `我留下来`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import re
from typing import Any, Literal

from ..blackboard import Blackboard
from ..monet_contract import load_monet_bundle
from ..llm_client import MinimalLLMClient, extract_json_object

GhostStage = Literal["cozy_assist", "mind_read_half", "pen_contention"]

GHOST_PEN_PROMPT = """你负责生成《寞寞的自习室》聊天输入框里自动浮现的浅灰色半截字（对应民俗里『两只手叠在一起握笔』）。
界面上没有任何AI提示，这行灰字必须像玩家自己脑子里刚冒出来的念头。

- 若 mode 为 `cozy_assist`：生成 2 条顺手、自然的直播间日常短句（每条 4 到 10 个字，无标点），比如刚进来问卷子、聊下雨、搭话。
- 若 mode 为 `mind_read_half`：根据 `recent_triggers` 里玩家刚撞见的诡异细节，生成 2 条**没打完的半截话**（5 到 11 个字，严禁带问号或句号，停在最发毛的半中间，比如 `椅子后面刚才是不是`、`芝士他明明还没`）。
只输出 JSON：{"candidates": ["灰字1", "灰字2"]}"""


@dataclass
class GhostPenPayload:
    stage: GhostStage
    candidates: list[str] = field(default_factory=list)
    contention_script: list[dict[str, Any]] = field(default_factory=list)


class GhostPenEngine:
    """Side-channel pre-baker for the input box's gray ghost-text."""

    def __init__(self, llm: MinimalLLMClient | None = None) -> None:
        self.llm = llm

    def resolve_stage(self, blackboard: Blackboard) -> GhostStage:
        obj = blackboard.objective
        if obj.kicked_and_reentered or obj.phase == "S4_TABLEMATE_SACRIFICE":
            return "pen_contention"
        if obj.cheese_taken or obj.chair_empty or obj.paused_vod_868 or obj.phase == "S3_TAPPING":
            return "mind_read_half"
        return "cozy_assist"

    def generate(self, blackboard: Blackboard, *, use_llm: bool = True) -> GhostPenPayload:
        stage = self.resolve_stage(blackboard)
        obj = blackboard.objective

        # Stage 3 is 100% deterministic client-side keystroke choreography (zero network latency)
        if stage == "pen_contention":
            return GhostPenPayload(
                stage="pen_contention",
                candidates=["我会一直陪着你"],
                contention_script=[
                    {"op": "type", "text": "我"},
                    {"op": "wait_ms", "ms": 380},
                    {"op": "backspace", "count": 1},
                    {"op": "wait_ms", "ms": 260},
                    {"op": "type", "text": "我不走"},
                ],
            )

        triggers: list[str] = []
        if obj.paused_vod_868:
            triggers.append("玩家刚暂停了868天回放，看见椅子后面的人影还在自己动")
        if obj.cheese_taken:
            triggers.append(load_monet_bundle()["room_text"]["SCENE"]["芝士焗饭:last"])
        if obj.chair_empty:
            triggers.append("寞寞起身离开了画面，空椅子对着镜头已经安静了很久")

        # Deterministic zero-latency fallbacks
        if stage == "mind_read_half":
            fallback = []
            if obj.cheese_taken:
                fallback.append("刚才发消息的真是芝士")
            if obj.paused_vod_868:
                fallback.append("椅子后面刚才那个人")
            if obj.chair_empty:
                fallback.append("她离开多久了")
            fallback.extend(["第17题她写了多少天", "刚才那声鸡叫你们没听"])
            fallback = fallback[:2]
        else:
            fallback = ["在写哪套数学卷呀", "外面雨下好大"]

        if not use_llm or self.llm is None:
            return GhostPenPayload(stage=stage, candidates=fallback)

        try:
            recent_chat = [f"{e.actor}: {e.text}" for e in blackboard.event_log[-3:] if e.channel == "public"]
            resp = self.llm.chat(
                system_prompt=GHOST_PEN_PROMPT,
                user_prompt=json.dumps(
                    {"mode": stage, "recent_triggers": triggers, "recent_chat": recent_chat},
                    ensure_ascii=False,
                ),
                temperature=0.5,
                max_tokens=90,
                json_mode=True,
                disable_thinking=True,
            )
            parsed = extract_json_object(resp.content)
            raw_list = parsed.get("candidates", [])
            cleaned: list[str] = []
            for item in raw_list:
                s = re.sub(r"[，,。！？!?~～…\.]+", "", str(item).strip()).strip()
                if 3 <= len(s) <= 13:
                    cleaned.append(s)
            return GhostPenPayload(stage=stage, candidates=cleaned[:2] or fallback)
        except Exception:
            return GhostPenPayload(stage=stage, candidates=fallback)
