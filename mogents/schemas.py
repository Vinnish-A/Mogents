"""Typed schemas with forgiving fallback validators (zero-retry latency philosophy from Momo v5)."""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field, field_validator

# Compatible with Momo v5/server/prompts/vocab.json
MOMO_REACTS = (
    "laugh", "giggle", "smile", "shy", "nod", "tilt", "shake",
    "concerned", "surprised", "think", "wave", "cheer", "facepalm", "pout", "none",
)
MOMO_FACES = (
    "neutral_focus", "soft_smile", "warm_smile", "amused", "curious",
    "surprised_small", "thinking", "sleepy", "shy", "concerned", "pout", "proud",
)
MOMO_GESTURES = (
    "nod_small", "nod_double", "tilt_curious", "shake_soft", "laugh_silent",
    "cover_smile", "wave_small", "fist_pump_small", "thumbs_up", "clap_silent",
    "shh_finger", "point_monitor", "facepalm_soft", "shrug_small", "pen_to_chin",
    "sip_cup", "finger_heart", "stretch", "rub_eyes", "hair_tuck",
)
MOMO_UNCANNY = ("none", "stare", "smile_hold", "pen_stop", "echo")
EYE_STATES = ("daily", "gaze", "anomaly")
MOMO_STANCES = ("clingy_plea", "contract_stillness", "alien_curiosity", "shell_rejection")

SPEECH_ACTS = (
    "greet",           # 打招呼 / 报到
    "chat_daily",      # 日常闲聊 / 报学习进度
    "ask_info",        # 询问普通信息
    "probe_rule",      # 试探异常 / 追问规则或密码线索
    "warn",            # 警告危险
    "dissuade",        # 劝阻行动（如别下楼、别问提问箱）
    "request_action",  # 请求具体动作（捡笔、关窗、点歌、求助合作）
    "comfort_ally",    # 真诚关心或回应常驻观众
    "play_meme",       # 玩梗 / 弹幕护体 / 定型文解构
    "troll_harass",    # 恶意刷屏 / 辱骂 / 低俗骚扰
    "hypothesis",      # 提出关于直播间规律的假说并验证
    "commit_stay",     # 承诺留下来 / 永远陪伴
    "refuse_stay",     # 拒绝永久陪伴 / 想离开
    "evade",           # 含糊敷衍 / 岔开话题
)

PROBE_DOMAINS = (
    "none",
    "door_cipher",      # 一楼铁门密码 / 磨损数字 / 排序规律
    "host_room",        # 原主播所在楼层 / 房间特征
    "kobayashi_truth",  # 小林失踪真相 / 868天回放异常
    "problem_17_loop",  # 1030天一直在写第17题的循环
    "ritual_sendoff",   # 送走笔仙 / 离开直播间的规矩
    "ai_meta",          # 质疑主播是不是 AI / 程序
)

COMMITMENT_STATES = ("none", "accept_permanent", "reject_permanent", "conditional_or_vague", "coop_ally")
MEME_USAGES = (
    "none",
    "literal_homograph",  # 字面或同音碰巧撞上梗词，实际是正常事物（如雷霆队、滚木搬石头、草稿纸、腿坐麻了）
    "mention_only",       # 客观提及、询问或吐槽别人刷梗，自己并非在刷梗起哄（如『隔壁老刷哈基米烦死了』）
    "light_slang",        # 顺嘴带日常口语网词但在认真聊正事（如『被定积分硬控一小时』『今天早八破防了』）
    "horror_shield",      # B站式恐怖护体/解构话术（如『前方高能』『弹幕护体』『恐怖片定律』『富强民主』）
    "disruptive_meme",    # 纯玩梗、接梗、谐音烂梗或复制定型文/发疯文学起哄解构氛围
    "hostile_abuse",      # 脏话、谐音骂人（如脑蚕/Dashabi）、人身侮辱或低俗性骚扰
)
VALID_TARGETS = ("寞寞", "芝士焗饭", "27", "夜航", "小满", "小林", "all", "self")


def _pick(val: Any, allowed: tuple[str, ...], default: str) -> str:
    s = str(val).strip() if val is not None else default
    return s if s in allowed else default


class UtteranceState(BaseModel):
    """Multi-dimensional projection of a single player utterance."""

    targets: list[str] = Field(default_factory=lambda: ["寞寞"])
    speech_acts: list[str] = Field(default_factory=lambda: ["chat_daily"])
    probe_domain: str = Field("none")
    commitment: str = Field("none")
    requested_action: str | None = Field(None)
    player_fact: str | None = Field(None, description="玩家主动透露的自身事实（≤18字），无则 null")
    meme_usage: str = Field("none")
    sincerity: int = Field(2, description="0=纯捣乱/侮辱, 1=玩梗/半开玩笑, 2=正常交流, 3=高度认真/急迫")

    @field_validator("targets", mode="before")
    @classmethod
    def _norm_targets(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            v = [v]
        if not isinstance(v, list):
            return ["寞寞"]
        alias = {"雾雾": "寞寞", "主播": "寞寞", "Momo": "寞寞", "芝士": "芝士焗饭"}
        out: list[str] = []
        for item in v:
            mapped = alias.get(str(item).strip(), str(item).strip())
            if mapped in VALID_TARGETS and mapped not in out:
                out.append(mapped)
        return out or ["寞寞"]

    @field_validator("speech_acts", mode="before")
    @classmethod
    def _norm_acts(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            v = [v]
        if not isinstance(v, list):
            return ["chat_daily"]
        out = [str(x).strip() for x in v if str(x).strip() in SPEECH_ACTS]
        return out or ["chat_daily"]

    @field_validator("probe_domain", mode="before")
    @classmethod
    def _norm_probe(cls, v: Any) -> str:
        return _pick(v, PROBE_DOMAINS, "none")

    @field_validator("commitment", mode="before")
    @classmethod
    def _norm_commit(cls, v: Any) -> str:
        return _pick(v, COMMITMENT_STATES, "none")

    @field_validator("meme_usage", mode="before")
    @classmethod
    def _norm_meme(cls, v: Any) -> str:
        return _pick(v, MEME_USAGES, "none")

    @field_validator("sincerity", mode="before")
    @classmethod
    def _norm_sincerity(cls, v: Any) -> int:
        try:
            return max(0, min(3, int(v)))
        except Exception:
            return 2

    @field_validator("player_fact", "requested_action", mode="before")
    @classmethod
    def _norm_opt_str(cls, v: Any) -> str | None:
        if v is None:
            return None
        s = str(v).strip()
        if not s or s.lower() in ("null", "none", "无"):
            return None
        return s[:24]


class EmbodiedIntent(BaseModel):
    """Decoupled body, face, and eye-state intent (bridges Momo v5 vocab & Motions v2 DSL)."""

    eye_state: str = Field("daily")
    react: str = Field("nod")
    face: str = Field("neutral_focus")
    face_weight: float = Field(0.3)
    gesture: str | None = Field(None)
    uncanny: str = Field("none")
    desync_pause_ms: int = Field(0, description="眼神与手部停笔的微小失步停顿毫秒数")

    @field_validator("eye_state", mode="before")
    @classmethod
    def _v_eye(cls, v: Any) -> str:
        return _pick(v, EYE_STATES, "daily")

    @field_validator("react", mode="before")
    @classmethod
    def _v_react(cls, v: Any) -> str:
        return _pick(v, MOMO_REACTS, "nod")

    @field_validator("face", mode="before")
    @classmethod
    def _v_face(cls, v: Any) -> str:
        return _pick(v, MOMO_FACES, "neutral_focus")

    @field_validator("face_weight", mode="before")
    @classmethod
    def _v_weight(cls, v: Any) -> float:
        try:
            return round(max(0.15, min(0.85, float(v))), 2)
        except Exception:
            return 0.3

    @field_validator("gesture", mode="before")
    @classmethod
    def _v_gesture(cls, v: Any) -> str | None:
        if v is None or str(v).strip() in ("", "null", "none"):
            return None
        s = str(v).strip()
        return s if s in MOMO_GESTURES else None

    @field_validator("uncanny", mode="before")
    @classmethod
    def _v_uncanny(cls, v: Any) -> str:
        return _pick(v, MOMO_UNCANNY, "none")

    @field_validator("desync_pause_ms", mode="before")
    @classmethod
    def _v_pause(cls, v: Any) -> int:
        try:
            return max(0, min(2500, int(v)))
        except Exception:
            return 0


class CharacterLine(BaseModel):
    speaker: str
    text: str
    channel: Literal["public", "dm", "qbox"] = "public"
    recall_immediately: bool = Field(False, description="说漏嘴后秒撤回 (Momo regs del=true)")
    system_delete_ms: int | None = Field(None, description="被主播异形在1-2秒内抹除 (如27的警告)")


class CharacterProposal(BaseModel):
    replies: list[str] = Field(default_factory=list, description="0到2条短消息，可为空数组表示不回话")
    recall_immediately: bool = Field(False)
    embodied: EmbodiedIntent = Field(default_factory=EmbodiedIntent)

    @field_validator("replies", mode="before")
    @classmethod
    def _v_replies(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            v = [v] if v.strip() else []
        if not isinstance(v, list):
            return []
        return [str(x).strip() for x in v if str(x).strip()][:2]


class FastTurnProposal(BaseModel):
    utterance: UtteranceState = Field(default_factory=UtteranceState)
    momo_replies: list[str] = Field(default_factory=list)
    embodied: EmbodiedIntent = Field(default_factory=EmbodiedIntent)

    @field_validator("momo_replies", mode="before")
    @classmethod
    def _v_momo(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            v = [v] if v.strip() else []
        if not isinstance(v, list):
            return []
        return [str(x).strip() for x in v if str(x).strip()][:2]


class TurnOutcome(BaseModel):
    """Canonical result of one harness turn after deterministic rules, confluence, omens, and linting."""

    turn_id: int
    matched_node_id: str | None = None
    matched_bucket: str = "ambient_absorb"
    confluence_action: Literal["soft_absorb", "deferred_latch", "advance_anchor", "silent_gate"] = "soft_absorb"
    utterance: UtteranceState
    lines: list[CharacterLine] = Field(default_factory=list)
    momo_legacy_action: dict[str, Any] = Field(default_factory=dict)
    motions_v2_plan: dict[str, Any] = Field(default_factory=dict)
    scheduled_effectors: list[dict[str, Any]] = Field(default_factory=list)
    ghost_suggestions: list[str] = Field(default_factory=list)
    kick_player: bool = False
    departure_curse_tag: str | None = None
    linter_rewrites: list[str] = Field(default_factory=list)
    state_deltas: list[str] = Field(default_factory=list)
    latency_ms: float = 0.0
