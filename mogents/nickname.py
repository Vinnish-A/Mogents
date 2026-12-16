"""Unified Player Nickname Vetting & Bleeding-Eye Escalation System (`mogents/nickname.py`).

Combines:
1. Fast local rules (<1ms): Latin-pinyin syllable decoder (`Dashabi` -> `da sha bi`), cast collision (`小林`), junk.
2. Live Bilibili/Baidu Suggest Probe (`LiveMemeSuggestProbe`): catches brand-new time-sensitive homophone memes
   NOT in any local dictionary (e.g. `酱味大鸡` -> Bilibili suggests `都是铜陵人我原本没想酱味大鸡 / 酱味大鸡是什么梗` -> `joke`!).
3. Contextual LLM review (`deepseek-v4.1-flash-1214`): distinguishes viral meme/troll names from normal food/poetic names (`半杯热牛奶`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
import json
import unicodedata
from pathlib import Path
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from .corpus_hook import CorpusPrechecker, LEET_MAP, normalize_compact
from .live_meme_probe import LiveMemeSignal, LiveMemeSuggestProbe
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

KEYBOARD_ROWS = (
    "qwertyuiop", "asdfghjkl", "zxcvbnm", "1234567890", "abcdefghijklmnopqrstuvwxyz",
    "qazwsxedcrfvtgbyhnujmikolp", "1qaz2wsx3edc4rfv5tgb", "147258369", "159357",
)
URL_OR_EMOJI_RE = re.compile(
    r"https?:|www\.|\.(?:com|cn|net|org|top|xyz|io|me|cc|vip|club|site|link)\b|"
    r"[a-z0-9._%+-]+@[a-z0-9.-]+|[<>]|qq群|vx|v信|微信|wechat|加我|私聊|tg@|[\U0001F000-\U0001FAFF☀-➿]",
    re.I,
)
NAME_RULES = json.loads((DATA_DIR / "name_rules.json").read_text(encoding="utf-8"))
CAST_NAMES = {
    kind: frozenset(normalize_compact(value) for value in names)
    for kind, names in NAME_RULES["cast"].items()
}


def _compile_rules():
    category_map = {"meme": "joke", "ai": "fictional", "vtuber": "fictional"}
    for key, spec in NAME_RULES["lists"].items():
        names = {normalize_compact(x) for x in spec.get("names", [])}
        exact = names | {normalize_compact(x) for x in spec.get("exact", [])}
        contains = {normalize_compact(x) for x in spec.get("contains", [])}
        contains.update(n for n in names if len(re.findall("[一-鿿]", n)) >= 3 or (n.isascii() and len(n) >= 6))
        yield category_map.get(key, key), exact, tuple(word for word in contains if len(word) >= 2)


LOCAL_RULES = tuple(_compile_rules())
NICKNAME_LLM_SYSTEM_PROMPT = (DATA_DIR / "name.md").read_text(encoding="utf-8")


class _LLMNameVerdict(BaseModel):
    verdict: Literal["ok", "reject"]
    category: NicknameCategory
    confidence: float = Field(ge=0.0, le=1.0)
    reading: str = ""
    reason: str = ""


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
    ui_tier: int
    ui_message: str
    reading: str = ""
    via: Literal["local_rule", "llm_vetted"] = "local_rule"
    live_evidence: list[str] = field(default_factory=list)
    reason: str = ""
    latency_ms: float = 0.0
    confidence: float = 1.0

    def public_payload(self) -> dict[str, Any]:
        category = {
            "ok": "none", "format": "junk", "momo_self": "impersonation",
            "cast_member": "impersonation", "zaima": "impersonation",
        }.get(self.category, self.category)
        return {
            "verdict": "ok" if self.accepted else "reject",
            "category": category,
            "confidence": self.confidence,
            "reading": self.reading,
            "looks_real": self.accepted,
            "accepted": self.accepted,
            "mogents_category": self.category,
            "ui_tier": self.ui_tier,
            "ui_message": self.ui_message,
            "via": self.via,
            "live_evidence": self.live_evidence,
            "reason": self.reason,
            "ms": int(round(self.latency_ms)),
        }


class NicknameGatekeeper:
    """Unified deterministic + Live Suggest Radar + LLM contextual nickname gatekeeper."""

    def __init__(
        self,
        llm: MinimalLLMClient | None = None,
        prechecker: CorpusPrechecker | None = None,
        live_probe: LiveMemeSuggestProbe | None = None,
        enable_live_probe: bool = True,
    ) -> None:
        self.llm = llm
        self.prechecker = prechecker or CorpusPrechecker()
        self.live_probe = live_probe or LiveMemeSuggestProbe()
        self.enable_live_probe = enable_live_probe

    def _is_keyboard_junk(self, raw: str, norm: str) -> bool:
        if not norm:
            return True
        if norm.isdigit():
            return True
        if re.search(r"(.)\1\1", norm) or re.fullmatch(r"(.{1,2})\1{2,}", norm):
            return True
        if re.fullmatch(r"(哈|啊|呃|哦|嗯|呵|啦)+", norm) and len(norm) >= 2:
            return True
        if len(norm) == 1 and norm.isascii():
            return True
        low = re.sub(r"[^a-z0-9]", "", raw.lower())
        if len(low) >= 3 and low == norm:
            if any(low in row or low[::-1] in row for row in KEYBOARD_ROWS):
                return True
            for row in KEYBOARD_ROWS:
                for i in range(len(low) - 3):
                    sub = low[i : i + 4]
                    if sub in row or sub[::-1] in row:
                        return True
            if low.isalpha() and len(low) >= 5 and not any(v in low for v in "aeiouy"):
                return True
        return False

    def local_check(self, raw: str) -> tuple[NicknameCategory | None, str]:
        raw = unicodedata.normalize("NFKC", raw)
        if not raw or len(raw) > NAME_RULES["maxLen"] or URL_OR_EMOJI_RE.search(raw):
            return "format", "格式不合规（为空、超12字或含链接/表情）"

        if sum(ch.isdigit() for ch in raw) >= 6:
            return "format", "不能使用联系方式"
        if any(unicodedata.category(ch) in ("Cc", "Cf", "Co") for ch in raw):
            return "format", "不能使用控制字符"
        norm = normalize_compact(raw)
        if not norm:
            return "format", "无有效字符"

        if norm in CAST_NAMES["host"] or "寞寞" in norm:
            return "momo_self", "撞名女主播"
        if norm in CAST_NAMES["viewers"]:
            return "cast_member", "撞名直播间常驻或失踪观众"
        if any(word in norm for word in CAST_NAMES["zaima"]):
            return "zaima", "触发笔仙问句禁忌名"

        if "?" in raw or norm.endswith(("吗", "呢")):
            return "format", "不能使用问句"
        if self._is_keyboard_junk(raw, norm):
            return "junk", "键盘乱按或纯数字/语气词"
        masked_norm = norm
        for sw in self.prechecker.safe_not_words:
            if sw in masked_norm:
                masked_norm = masked_norm.replace(sw, " ")

        for category, exact, contains in LOCAL_RULES:
            target = masked_norm if category in ("profanity", "sexual") else norm
            forms = {target, target.translate(LEET_MAP)} if norm.isascii() else {target}
            if forms.intersection(exact) or any(word in form for form in forms for word in contains):
                return category, f"命中起名黑名单({category})"

        prof_hits = self.prechecker.scan_profanity(raw)
        for h in prof_hits:
            if h.category == "latin_pinyin" and h.entity_id.startswith("pinyin_"):
                if "caixukun" in h.entity_id:
                    continue
                return "profanity", h.note
            if h.category == "profanity":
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

        local_cat, local_reason = self.local_check(raw)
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
        pinyin_str = self.prechecker.to_pinyin_string(raw)

        # Query Bilibili + Baidu live autocomplete so brand-new homophone memes like `酱味大鸡` are caught WITHOUT local hardcoding!
        live_sig: LiveMemeSignal | None = None
        if self.enable_live_probe and self.live_probe.should_probe(raw, is_nickname=True):
            live_sig = self.live_probe.probe(raw, include_baidu=True)

        verdict, metrics = self.llm.chat_structured(
            _LLMNameVerdict,
            system_prompt=NICKNAME_LLM_SYSTEM_PROMPT,
            user_prompt=json.dumps(
                {
                    "nickname": raw,
                    "toneless_pinyin": pinyin_str,
                    "local_corpus_hints": hint_lines,
                    "live_search_suggestions": live_sig.format_for_llm() if live_sig else "",
                },
                ensure_ascii=False,
            ),
            temperature=0.1,
            max_tokens=140,
            disable_thinking=True,
        )

        ev = ([*live_sig.meme_evidence_tags, *live_sig.celebrity_evidence_tags][:4]) if live_sig else []
        total_lat = round(metrics.latency_ms + (live_sig.latency_ms if live_sig else 0.0), 1)

        if verdict.verdict == "reject" and verdict.confidence >= 0.7:
            return self._apply_rejection(
                raw,
                verdict.category,
                st,
                via="llm_vetted",
                live_evidence=ev,
                reason=verdict.reason or "模型判定不合沉浸规范",
                latency_ms=total_lat,
                confidence=verdict.confidence,
            )

        return NicknameReviewResult(
            nickname=raw,
            accepted=True,
            category="ok",
            ui_tier=0,
            ui_message="ok",
            reading=verdict.reading or raw,
            via="llm_vetted",
            live_evidence=ev,
            reason=verdict.reason,
            latency_ms=total_lat,
            confidence=verdict.confidence,
        )

    @staticmethod
    def _apply_rejection(
        raw: str,
        category: NicknameCategory,
        st: NicknameSessionState,
        *,
        via: Literal["local_rule", "llm_vetted"],
        reason: str,
        live_evidence: list[str] | None = None,
        latency_ms: float = 0.0,
        confidence: float = 1.0,
    ) -> NicknameReviewResult:
        st.reject_strikes += 1
        if len(st.rejected_history) < 20:
            st.rejected_history.append((raw, category))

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
            live_evidence=live_evidence or [],
            reason=reason,
            latency_ms=latency_ms,
            confidence=confidence,
        )

@lru_cache(maxsize=1)
def _local_gate() -> NicknameGatekeeper:
    return NicknameGatekeeper(enable_live_probe=False)


def check_local_name(name: str) -> tuple[bool, str]:
    """Revalidate stored leaderboard entries without running the model or changing strikes."""
    category, _ = _local_gate().local_check(name.strip())
    return category is None, category or ""
