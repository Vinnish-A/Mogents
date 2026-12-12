"""Unified Player Nickname Vetting & Bleeding-Eye Escalation System (`mogents/nickname.py`).

Combines:
1. Fast local rules (<1ms): Latin-pinyin syllable decoder (`Dashabi` -> `da sha bi`), cast collision (`小林`), junk.
2. Live Bilibili/Baidu Suggest Probe (`LiveMemeSuggestProbe`): catches brand-new time-sensitive homophone memes
   NOT in any local dictionary (e.g. `酱味大鸡` -> Bilibili suggests `都是铜陵人我原本没想酱味大鸡 / 酱味大鸡是什么梗` -> `joke`!).
3. Contextual LLM review (`deepseek-flash`): distinguishes viral meme/troll names from normal food/poetic names (`半杯热牛奶`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from .corpus_hook import CorpusPrechecker, normalize_compact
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

KEYBOARD_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm", "1234567890", "0987654321")
URL_OR_EMOJI_RE = re.compile(r"(https?://|www\.|\.com\b|[\U0001F300-\U0001FAFF])", re.IGNORECASE)

NICKNAME_LLM_SYSTEM_PROMPT = """你在帮心理恐怖直播间《寞寞的自习室》审核玩家给自己取的昵称。
这个名字稍后会被女主播认真念出来并写进陪伴榜，所以必须是「一个真人平时真的会当正常网名用的名字」，绝不能让玩家用恶搞热梗、谐音梗、脏话或占便宜的名字破坏恐怖沉浸感。

【如何借助实时热搜联想识别「时效新梗 / 突发谐音梗网名」】
有些词表面看像普通食物或日常词，但如果 `live_search_suggestions`（B站/百度实时联想）里出现了 `……是什么梗`、`……原视频`、`……手势`、`……の小曲`，或者把它补全成了一句网络搞笑梗句，说明它是最近网上刚火起来的**时效谐音梗/热梗名**，必须判 `verdict="reject", category="joke"`！

【必须拒绝 (verdict="reject") 的类别】
1. `profanity`：脏话、骂人话，含纯拼音、数字变形和汉字谐音（如 `沙壁`、`大纱布`、`脑蚕`）。
2. `sexual`：色情、低俗性暗示。
3. `joke`：明显用来抖机灵玩梗（包括被实时联想抓到的新近谐音热梗！）、恶搞或占便宜的名字（如 `我是你爹`、`秦始皇打钱`、`菜虚鲲`）。
4. `impersonation`：冒充主播、房管、系统、官方。
5. `celebrity`：知名公众人物、话题名师、带货主播或抽象网红（包括全名与极具指向性的简称：如 `张雪峰`、`雪峰`[实时联想直接指向张雪峰/雪峰老师，在考研自习室极易出戏]、`那艺娜`、`小杨哥`、`疯狂小杨哥`、`听泉鉴宝`、`周杰伦`、`秦始皇`；但高频普通真名白名单如 `李娜`、`张杰`、`杨洋` 或普通三字素人姓名如 `陈雪峰` 必须放行！）。
6. `fictional`：一眼出戏的知名动漫/游戏/AI产品名（如 `孙悟空`、`五条悟`、`ChatGPT`、`DeepSeek`）。
7. `placeholder` / `junk`：测试占位符或无意义乱打字符。

【必须放行 (verdict="ok") 的情况】
- 真实自然的网名：普通小名/真名（`阿青`、`陈默`、`李娜`）、**没有热梗联想信号**的正常清新食物/日常词（`半杯热牛奶`、`烤冷面加蛋`、`橘子汽水07`）、意境/成语/学习网名（`林深见鹿`、`夜雨听风`、`草木皆兵`、`数一上岸人`、`搬砖小陈`）。

只输出 JSON：
{"verdict": "ok|reject", "category": "ok|profanity|sexual|hate_violence|political|impersonation|celebrity|fictional|placeholder|joke|junk", "confidence": 0.0到1.0, "reading": "带声调数字拼音或原英文", "reason": "16字内简短原因"}"""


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
    ui_tier: int
    ui_message: str
    reading: str = ""
    via: Literal["local_rule", "llm_vetted"] = "local_rule"
    live_evidence: list[str] = field(default_factory=list)
    reason: str = ""
    latency_ms: float = 0.0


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
        if norm.isdigit():
            return True
        if len(norm) >= 3 and len(set(norm)) == 1:
            return True
        if re.fullmatch(r"(哈|啊|呃|哦|嗯|呵|啦)+", norm) and len(norm) >= 2:
            return True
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

        if norm in ("寞寞", "雾雾", "momo", "主播寞寞", "主播雾雾") or "寞寞" in norm or "雾雾" in norm:
            return "momo_self", "撞名女主播"
        if norm in ("夜航", "芝士焗饭", "小满", "27", "小林"):
            return "cast_member", f"撞名直播间常驻或失踪观众({norm})"
        if norm in ("在吗", "你在吗"):
            return "zaima", "触发笔仙问句禁忌名"

        if self._is_keyboard_junk(raw, norm):
            return "junk", "键盘乱按或纯数字/语气词"
        if norm in ("张三", "李四", "匿名", "随便", "测试", "test", "null", "undefined", "admin", "root", "user"):
            return "placeholder", "占位或测试名"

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

        prof_hits = self.prechecker.scan_profanity(raw)
        for h in prof_hits:
            if h.category == "latin_pinyin" and h.entity_id.startswith("pinyin_"):
                if "caixukun" in h.entity_id:
                    continue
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

        if verdict.verdict == "reject" and verdict.confidence >= 0.68:
            valid_cats: set[str] = set(BLEEDING_EYE_LINES.keys())
            cat = verdict.category if verdict.category in valid_cats else "joke"
            return self._apply_rejection(
                raw,
                cat,  # type: ignore[arg-type]
                st,
                via="llm_vetted",
                live_evidence=ev,
                reason=verdict.reason or "模型判定不合沉浸规范",
                latency_ms=total_lat,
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
        )
