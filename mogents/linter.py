"""Deterministic Chinese Surface Linter & Spoiler Guard driven by `Monet` `VoiceLinterSpec`.

Enforces three hard guarantees at sub-millisecond cost before any LLM line reaches UI or TTS:
1. Syntactic & anti-AI-ese / anti-Tieba-'大肥鱼' / anti-preachy-coach check.
2. True Chinese spoken punctuation & grammar:
   - Never turns grammatical Chinese commas `，` into ASCII spaces (space-for-comma is ungrammatical
     and reserved exclusively for Day 655 Era-C historical VOD clues).
   - Repairs stray LLM space-for-comma between Chinese characters into `，`, strips trailing stiff `。`,
     and enforces character-specific traits (`芝士焗饭` halfwidth `?` & stress-stripped `w`, `27` lone `。`).
3. Lore & Ending C/纯白终章 anti-spoiler blocking.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any

from .personas import PunctuationPolicy, get_persona_spec, policy_from_monet_voice


AI_FLAVOR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("nominalization", re.compile(r"(进行了一个?|进行了|予以|加以|产生了一种|给人一种.{1,10}的感觉|完成了.{1,6}的)")),
    ("ai_service_host", re.compile(r"(欢迎来到|很高兴认识|有什么可以帮|作为(一个|一名)?(主播|AI|助手)|祝你好梦|元气满满|最大的动力)")),
    ("literary_aphorism", re.compile(r"(某种意义上|仿佛在|一丝|不禁|手在想事情|灵魂深处|宿命|在这一刻|总而言之|综上所述)")),
    ("therapy_cliche", re.compile(r"(听起来你(很|现在)|我能理解你的感受|每个人都有自己的节奏|身体是革命的本钱)")),
    ("study_coach_preach", re.compile(r"(先啃真题|先刷真题|别贪多|打牢基础|打好基础|循序渐进|劳逸结合)")),
    ("echo_question_prefix", re.compile(r"^(关于你问的|针对你的问题|对于这个问题)")),
)

TIEBA_CLICHE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("dafeiyu_slang", re.compile(r"(家人们谁懂|家人们|太有画面感了?|深深打动了我|狠狠共情|属于是|一整个.{1,6}住|绝绝子|泰裤辣|尊嘟假嘟)")),
)

DEFAULT_FORBIDDEN_FAREWELL_RE = re.compile(r"(拜拜|再见|886|下次再来|先下了)")
BLUNT_SPOILER_RE = re.compile(
    r"(笔仙|两个人一起送|一起送(她|它|走)|我帮你送|通关|攻略|隐藏结局|A结局|B结局|C结局|Ω结局|纯白终章|第一步你应该|系统提示)"
)

STAGE_BRACKET_RE = re.compile(r"[（(](?!小声[）)])[^）)]{1,120}[）)]")
EMOJI_OR_KAOMOJI_RE = re.compile(r"[~～✨🌟😊😂😭🥺🙏💪❤️]|(\^\^)|(>_<)|(T_T)", re.UNICODE)
MULTI_COMMA_RE = re.compile(r"[，,][^！？!?。]{1,14}[，,][^！？!?。]{1,14}[，,]")
CHOPPY_PERIOD_RE = re.compile(r"[^。]{1,8}。[^。]{1,8}。")
MID_ZH_SPACE_RE = re.compile(r"(?<=[\u4e00-\u9fff]{2}) +(?=[\u4e00-\u9fff]{2})|(?<=[\u4e00-\u9fff]) +(?=[\u4e00-\u9fff]{3})")
ASCII_COMMA_BETWEEN_ZH_RE = re.compile(r"(?<=[\u4e00-\u9fff])\s*[,;；、]\s*(?=[\u4e00-\u9fff])")


def _build_taboo_re(policy: PunctuationPolicy) -> re.Pattern[str]:
    if not policy.taboo_words:
        return DEFAULT_FORBIDDEN_FAREWELL_RE
    escaped = [re.escape(w) for w in (*policy.taboo_words, "下次再来") if w]
    return re.compile("(" + "|".join(dict.fromkeys(escaped)) + ")")


@dataclass
class LintDiagnostics:
    original: str
    cleaned: str
    violations: list[str] = field(default_factory=list)
    hard_rejected: bool = False


def audit_chinese_naturalness(
    text: str,
    actor_name: str = "寞寞",
    *,
    policy_override: PunctuationPolicy | None = None,
) -> list[str]:
    """Pure diagnostic check against human Chinese grammar & Monet's registered VoiceLinterSpec."""
    issues: list[str] = []
    s = (text or "").strip()
    if not s:
        return issues

    policy = policy_override or get_persona_spec(actor_name).policy
    taboo_re = _build_taboo_re(policy)

    for tag, pat in AI_FLAVOR_PATTERNS:
        if pat.search(s):
            issues.append(f"ai_flavor:{tag}")
    for tag, pat in TIEBA_CLICHE_PATTERNS:
        if pat.search(s):
            issues.append(f"tieba_cliche:{tag}")
    if MULTI_COMMA_RE.search(s):
        issues.append("punctuation:multi_comma_splice")
    if CHOPPY_PERIOD_RE.search(s):
        issues.append("punctuation:choppy_periods")
    if MID_ZH_SPACE_RE.search(s):
        issues.append("punctuation:space_for_comma")
    if not policy.allow_comma and ("，" in s or "," in s):
        issues.append("punctuation:forbidden_comma")
    if not policy.allow_period and "。" in s and not (policy.allow_lone_period and s == "。"):
        issues.append("punctuation:forbidden_period")
    if EMOJI_OR_KAOMOJI_RE.search(s):
        issues.append("style:tilde_or_emoji")
    if STAGE_BRACKET_RE.search(s):
        issues.append("style:stage_direction_brackets")
    if taboo_re.search(s):
        issues.append("lore:forbidden_farewell")
    if BLUNT_SPOILER_RE.search(s):
        issues.append("lore:blunt_spoiler")
    if len(s) > policy.max_chars + 6:
        issues.append(f"length:exceeds_{policy.max_chars}")
    return issues


class ChineseSurfaceLinter:
    """Deterministic sanitizer shaping punctuation fingerprints from Monet's `VoiceLinterSpec`."""

    def clean_with_policy(
        self,
        text: str,
        policy: PunctuationPolicy,
        *,
        actor_name: str = "寞寞",
        serious_context: bool = False,
        fallback_line: str = "",
    ) -> LintDiagnostics:
        raw = (text or "").strip()
        if not raw:
            return LintDiagnostics(original="", cleaned="")

        violations = audit_chinese_naturalness(raw, actor_name=actor_name, policy_override=policy)
        s = raw

        hard_triggers = {
            "lore:blunt_spoiler",
            "ai_flavor:ai_service_host",
            "ai_flavor:literary_aphorism",
            "ai_flavor:therapy_cliche",
            "ai_flavor:study_coach_preach",
            "tieba_cliche:dafeiyu_slang",
        }
        if any(v in hard_triggers for v in violations):
            return LintDiagnostics(
                original=raw,
                cleaned=fallback_line,
                violations=violations,
                hard_rejected=True,
            )

        s = STAGE_BRACKET_RE.sub("", s)
        s = EMOJI_OR_KAOMOJI_RE.sub("", s)
        s = s.replace("**", "").replace("*", "").replace("`", "")

        taboo_re = _build_taboo_re(policy)
        if taboo_re.search(s):
            s = taboo_re.sub("早点睡", s)

        s = re.sub(r"^(关于你问的[^，, ]*[，, ]*|针对你的问题[，, ]*)", "", s)
        s = re.sub(r"进行了一个?([^，,。！？\s]{2,4})", r"\1了一下", s)

        if policy.allow_lone_period and s == "。":
            return LintDiagnostics(original=raw, cleaned="。", violations=violations)

        s = ASCII_COMMA_BETWEEN_ZH_RE.sub("，", s)
        if MID_ZH_SPACE_RE.search(s):
            s = MID_ZH_SPACE_RE.sub("，", s)

        if policy.halfwidth_qmark:
            s = s.replace("？", "?")
            s = re.sub(r"\?\s+(?=[\u4e00-\u9fff])", "?", s)
        else:
            s = s.replace("?", "？")

        if not policy.allow_comma:
            s = re.sub(r"[，,、；;]+", "", s)
        if not policy.allow_period:
            s = re.sub(r"(?<=.)[。！!]+(?=.)", "，", s)
            s = re.sub(r"[。！!]+$", "", s)

        if serious_context or not policy.allow_trailing_w:
            s = re.sub(r"(?<=[0-9\u4e00-\u9fff\?…\s])w{1,4}$", "", s, flags=re.IGNORECASE)

        s = re.sub(r"^[，,、；;]+|[，,、；;]+$", "", s)
        s = re.sub(r" {2,}", " ", s).strip()
        if len(s) > policy.max_chars:
            parts = s.split("，")
            acc = ""
            for part in parts:
                cand = f"{acc}，{part}" if acc else part
                if len(cand) <= policy.max_chars:
                    acc = cand
                else:
                    break
            s = acc if len(acc) >= 4 else s[: policy.max_chars].rstrip("，, ")

        return LintDiagnostics(original=raw, cleaned=s, violations=violations, hard_rejected=False)

    def clean_with_voice_contract(
        self,
        text: str,
        voice_linter: dict[str, Any],
        *,
        serious_context: bool = False,
        fallback_line: str = "",
    ) -> LintDiagnostics:
        """Executes surface linting directly from a Monet `VoiceLinterSpec` payload (zero local persona lookup)."""
        pol = policy_from_monet_voice(voice_linter)
        return self.clean_with_policy(
            text,
            pol,
            actor_name=str(voice_linter.get("actor_id", "寞寞")),
            serious_context=serious_context,
            fallback_line=fallback_line,
        )

    def clean_line(
        self,
        text: str,
        *,
        actor_name: str = "寞寞",
        serious_context: bool = False,
        fallback_line: str = "",
    ) -> LintDiagnostics:
        policy = get_persona_spec(actor_name).policy
        return self.clean_with_policy(
            text,
            policy,
            actor_name=actor_name,
            serious_context=serious_context,
            fallback_line=fallback_line,
        )
