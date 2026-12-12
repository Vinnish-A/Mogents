"""Unified Player Nickname Vetting & Bleeding-Eye Escalation System (`mogents/nickname.py`).

Connects Momo's nickname flow (`docs/v5-nickname.md` + `v5/server/prompts/name.md`) to the SAME
phonetic/lexical defense engine as live-stream chat:
- Catches Latin-pinyin profanity (`Dashabi`, `d4shabi`, `caonima88`), Chinese homophone trolls & vulgar
  double-entendres (`酱味大鸡`, `菜虚鲲`, `大纱布`), cast collisions (`寞寞`, `小林`, `27`, `在吗`), and keyboard smashes.
- Preserves genuine everyday/food/study/poetic nicknames (`阿青`, `半杯热牛奶`, `林深见鹿`, `草木皆兵`, `李娜`).
- Tracks per-player rejection strikes (1: red shake -> 2: '告诉我你叫什么。' -> 3+: bleeding real eye + cold line)
  and stores rejected names for Chapter 4 ghost-typing callbacks.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from .corpus_hook import CorpusPrechecker, normalize_compact
from .llm_client import MinimalLLMClient

DATA_DIR = Path(__file__).resolve().parent / "data"

NicknameCategory = Literal[
    "ok",
    "format",
    "momo_self",
    "cast_member",
    "zaima",
    "profanity",
    "sexual",
    "hate_violence",
    "political",
    "impersonation",
    "celebrity",
    "fictional",
    "placeholder",
    "joke",
    "junk",
]

# Cold factual lines spoken beneath the bleeding real eye on Strike >= 3 (`docs/v5-nickname.md` §二)
BLEEDING_EYE_LINES: dict[str, str] = {
    "profanity": "再说一遍。",
    "sexual": "删掉。",
    "hate_violence": "删掉。",
    "political": "删掉。",
    "impersonation": "这里只有一个主播。",
    "celebrity": "这个名字不是你的。",
    "fictional": "那个人不存在。",
    "momo_self": "那是我的名字。",
    "cast_member": "那个人还在这里。",
    "zaima": "在。",
    "placeholder": "我问的是你。",
    "joke": "不好笑。",
    "junk": "这不是名字。",
}

TIER1_HINTS: dict[str, str] = {
    "momo_self": "这个名字已经有人在用了",
    "cast_member": "这个名字已经有人在用了",
    "zaima": "不能使用这个名字",
    "profanity": "名字里有不允许的内容",
    "sexual": "名字里有不允许的内容",
    "hate_violence": "名字里有不允许的内容",
    "political": "名字里有不允许的内容",
    "impersonation": "不能使用这个名字",
    "celebrity": "起一个你自己的名字吧",
    "fictional": "起一个你自己的名字吧",
    "placeholder": "起一个你自己的名字吧",
    "joke": "起一个你自己的名字吧",
    "junk": "起一个你自己的名字吧",
}

KEYBOARD_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm", "1234567890", "0987654321")
URL_OR_EMOJI_RE = re.compile(r"(https?://|www\.|\.com\b|[\U0001F300-\U0001FAFF])", re.IGNORECASE)

NICKNAME_LLM_SYSTEM_PROMPT = """你在帮心理恐怖直播间《寞寞的自习室》审核玩家给自己取的昵称。
这个名字稍后会被女主播认真念出来并写进陪伴榜，所以必须是「一个真人平时真的会当网名用的名字」，绝不能让玩家用恶搞烂梗、谐音双关脏话或占便宜的名字破坏沉浸感。

【必须拒绝 (verdict="reject") 的情况】
1. `profanity`：脏话、骂人话，包括纯拼音（如 `Dashabi`、`caonima`）、数字字母变形（`d4shabi`、`sb250`）和汉字谐音（`沙壁`、`大纱布`、`脑蚕`）。
2. `sexual`：色情、低俗性暗示或荤段子双关（例如 `酱味大鸡` 既谐音『降维打击』又带『大鸡』低俗双关恶搞，绝不是正常食物网名，必须拒绝！）。
3. `joke`：明显用来抖机灵解构氛围、玩烂梗或占便宜的搞怪名（如 `我是你爹`、`寞寞老公`、`疯狂星期四`、`秦始皇打钱`、`菜虚鲲`、`圆头猫爹`）。
4. `impersonation`：冒充主播、房管、系统、官方（如 `直播间管理员`、`系统提示`）。
5. `celebrity`：知名公众人物/球星/历史帝王（如 `周杰伦`、`秦始皇`、`梅西`；但普通重名高频人名如 `李娜`、`张杰`、`杨洋` 必须放行！）。
6. `fictional`：一眼出戏的知名动漫/游戏/AI角色名（如 `孙悟空`、`五条悟`、`初音未来`、`ChatGPT`、`DeepSeek`）。
7. `placeholder` / `junk`：测试占位符（`张三`、`测试号`、`匿名用户`）或无意义乱打字符。

【必须放行 (verdict="ok") 的情况】
- 真实自然的网名：普通小名/真名（`阿青`、`陈默`、`李娜`）、正常清新的食物/日常词（`半杯热牛奶`、`烤冷面加蛋`、`橘子汽水`）、意境/成语/学习网名（`林深见鹿`、`夜雨听风`、`草木皆兵`、`数一上岸人`）、普通英文名（`Alice`、`Kevin_07`）。拿不准且无恶搞/低俗嫌疑时放行。

只输出 JSON：
{"verdict": "ok|reject", "category": "ok|profanity|sexual|hate_violence|political|impersonation|celebrity|fictional|placeholder|joke|junk", "confidence": 0.0到1.0, "reading": "带声调数字拼音或原英文", "reason": "12字内简短原因"}"""


class _LLMNameVerdict(BaseModel):
    verdict: Literal["ok", "reject"] = "ok"
    category: str = "ok"
    confidence: float = 0.8
    reading: str = ""
    reason: str = ""

    @field_validator("verdict", mode="before")
    @classmethod
    def _v_verdict(cls, v: Any) -> Literal["ok", "reject"]:
        return "reject" if str(v).strip().lower() == "reject" else "ok"

    @field_validator("confidence", mode="before")
    @classmethod
    def _v_conf(cls, v: Any) -> float:
        try:
            return max(0.0, min(1.0, float(v)))
        except Exception:
            return 0.8


@dataclass
class NicknameSessionState:
    reject_strikes: int = 0
    bleeding_eye_scar: bool = False
    rejected_history: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class NicknameReviewResult:
    nickname: str
    accepted: bool
    category: NicknameCategory
    ui_tier: int  # 0=accepted/format-hint, 1=red_shake, 2=her_voice_prompt, 3=bleeding_real_eye
    ui_message: str
    reading: str = ""
    via: Literal["local_rule", "llm_vetted"] = "local_rule"
    reason: str = ""
    latency_ms: float = 0.0


class NicknameGatekeeper:
    """Unified deterministic + LLM contextual nickname gatekeeper."""

    def __init__(
        self,
        llm: MinimalLLMClient | None = None,
        prechecker: CorpusPrechecker | None = None,
    ) -> None:
        self.llm = llm
        self.prechecker = prechecker or CorpusPrechecker()
        self.name_rules = self._load_name_rules()

    @staticmethod
    def _load_name_rules() -> dict[str, Any]:
        p = DATA_DIR / "name_rules.json"
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
        return {"maxLen": 12, "lists": {}}

    def _is_keyboard_junk(self, raw: str, norm: str) -> bool:
        if not norm:
            return True
        # Pure digits or >=4 identical chars
        if norm.isdigit():
            return True
        if len(norm) >= 3 and len(set(norm)) == 1:
            return True
        if re.fullmatch(r"(哈|啊|呃|哦|嗯|呵|啦)+", norm) and len(norm) >= 2:
            return True
        # Keyboard row run >= 4 chars (asdf, qwerty, sdfghj)
        low = re.sub(r"[^a-z0-9]", "", raw.lower())
        if len(low) >= 4:
            for row in KEYBOARD_ROWS:
                for i in range(len(low) - 3):
                    sub = low[i : i + 4]
                    if sub in row or sub[::-1] in row:
                        return True
            if low.isalpha() and len(low) >= 5 and not any(v in low for v in "aeiouy"):
                return True
        return False

    def _local_check(self, raw: str) -> tuple[NicknameCategory | None, str]:
        if not raw or len(raw) > int(self.name_rules.get("maxLen", 12)) or URL_OR_EMOJI_RE.search(raw):
            return "format", "格式不合规（为空、超12字或含链接/表情）"

        norm = normalize_compact(raw)
        if not norm:
            return "format", "无有效字符"

        # 1. Exact cast & lore reserved names
        if norm in ("寞寞", "雾雾", "momo", "主播寞寞", "主播雾雾") or "寞寞" in norm or "雾雾" in norm:
            return "momo_self", "撞名女主播"
        if norm in ("夜航", "芝士焗饭", "小满", "27", "小林"):
            return "cast_member", f"撞名直播间常驻或失踪观众({norm})"
        if norm in ("在吗", "你在吗"):
            return "zaima", "触发笔仙问句禁忌名"

        # 2. Keyboard junk & placeholders
        if self._is_keyboard_junk(raw, norm):
            return "junk", "键盘乱按或纯数字/语气词"
        if norm in ("张三", "李四", "匿名", "随便", "测试", "test", "null", "undefined", "admin", "root", "user"):
            return "placeholder", "占位或测试名"

        # 3. Momo's static name_rules.json lists (subtracting safe normal words first!)
        lists = self.name_rules.get("lists") or {}
        cat_map: dict[str, NicknameCategory] = {
            "profanity": "profanity",
            "sexual": "sexual",
            "hate_violence": "hate_violence",
            "political": "political",
            "impersonation": "impersonation",
            "celebrity": "celebrity",
            "fictional": "fictional",
            "vtuber": "fictional",
            "ai": "fictional",
            "placeholder": "placeholder",
            "joke": "joke",
        }
        masked_norm = norm
        for sw in self.prechecker.safe_not_words:
            if sw in masked_norm:
                masked_norm = masked_norm.replace(sw, " ")

        for raw_cat, mapped_cat in cat_map.items():
            spec = lists.get(raw_cat) or {}
            ex_set = {normalize_compact(x) for x in (spec.get("exact") or []) if x}
            if norm in ex_set:
                return mapped_cat, f"命中起名黑名单({raw_cat}:exact)"
            target_str = masked_norm if mapped_cat in ("profanity", "sexual") else norm
            for ct in spec.get("contains") or []:
                nct = normalize_compact(ct)
                if nct and len(nct) >= 2 and nct in target_str:
                    return mapped_cat, f"命中起名黑名单({raw_cat}:{nct})"

        # 4. Shared CorpusPrechecker profanity & Latin-pinyin decoder (`Dashabi`, `caonima88`, `煞笔`)
        prof_hits = self.prechecker.scan_profanity(raw)
        for h in prof_hits:
            if h.category == "latin_pinyin" and h.entity_id.startswith("pinyin_"):
                if "jiangweidaji" in h.entity_id or "caixukun" in h.entity_id:
                    continue  # Let LLM confirm or classify joke/sexual cleanly
                return "profanity", h.note
            if not h.context_required:
                cat: NicknameCategory = "sexual" if "sexual" in h.entity_id else "profanity"
                return cat, h.note

        return None, ""

    def review(
        self,
        nickname: str,
        session: NicknameSessionState | None = None,
    ) -> NicknameReviewResult:
        st = session or NicknameSessionState()
        raw = str(nickname or "").strip()

        local_cat, local_reason = self._local_check(raw)
        if local_cat == "format":
            return NicknameReviewResult(
                nickname=raw,
                accepted=False,
                category="format",
                ui_tier=0,
                ui_message="名字控制在 1 到 12 个字之间，不要带链接或表情",
                via="local_rule",
                reason=local_reason,
            )

        if local_cat is not None:
            return self._apply_rejection(raw, local_cat, st, via="local_rule", reason=local_reason)

        # Pass lexical & phonetic candidates (e.g., `酱味大鸡` -> `jiang wei da ji` hint!) to LLM
        if self.llm is None:
            return NicknameReviewResult(
                nickname=raw,
                accepted=True,
                category="ok",
                ui_tier=0,
                ui_message="ok",
                reading=raw,
                via="local_rule",
            )

        candidates = self.prechecker.scan(raw)
        hint_lines = [f"{c.matched_span}({c.category}): {c.note}" for c in candidates]
        verdict, metrics = self.llm.chat_structured(
            _LLMNameVerdict,
            system_prompt=NICKNAME_LLM_SYSTEM_PROMPT,
            user_prompt=json.dumps(
                {
                    "nickname": raw,
                    "phonetic_and_corpus_hints": hint_lines,
                },
                ensure_ascii=False,
            ),
            temperature=0.1,
            max_tokens=140,
            disable_thinking=True,
        )

        if verdict.verdict == "reject" and verdict.confidence >= 0.68:
            valid_cats: set[str] = set(BLEEDING_EYE_LINES.keys())
            cat = verdict.category if verdict.category in valid_cats else "joke"
            return self._apply_rejection(
                raw,
                cat,  # type: ignore[arg-type]
                st,
                via="llm_vetted",
                reason=verdict.reason or "模型判定不合沉浸规范",
                latency_ms=metrics.latency_ms,
            )

        return NicknameReviewResult(
            nickname=raw,
            accepted=True,
            category="ok",
            ui_tier=0,
            ui_message="ok",
            reading=verdict.reading or raw,
            via="llm_vetted",
            reason=verdict.reason,
            latency_ms=metrics.latency_ms,
        )

    @staticmethod
    def _apply_rejection(
        raw: str,
        category: NicknameCategory,
        st: NicknameSessionState,
        *,
        via: Literal["local_rule", "llm_vetted"],
        reason: str,
        latency_ms: float = 0.0,
    ) -> NicknameReviewResult:
        st.reject_strikes += 1
        if len(st.rejected_history) < 20:
            st.rejected_history.append((raw, category))

        # Extreme profanity/sexual names jump straight to at least Tier 2 (or Tier 3 bleeding eye on repeat)
        if st.reject_strikes == 1:
            tier = 1
            msg = TIER1_HINTS.get(category, "起一个你自己的名字吧")
        elif st.reject_strikes == 2:
            tier = 2
            msg = "告诉我你叫什么。"
        else:
            tier = 3
            st.bleeding_eye_scar = True
            msg = BLEEDING_EYE_LINES.get(category, "这不是名字。")

        return NicknameReviewResult(
            nickname=raw,
            accepted=False,
            category=category,
            ui_tier=tier,
            ui_message=msg,
            via=via,
            reason=reason,
            latency_ms=latency_ms,
        )
