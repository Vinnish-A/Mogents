"""Deterministic Chinese Surface Linter & Spoiler Guard.

Enforces three hard guarantees at <0.3 ms cost before any LLM line reaches UI or TTS:
1. Syntactic & anti-AI-ese / anti-Tieba-'大肥鱼' check (nominalizations, literary clichés, comment-bot slang).
2. Per-character punctuation & length fingerprint shaping (no comma-splicing, serious-mode `w` stripping).
3. Lore & Ending C/Ω anti-spoiler blocking (aligned with Momo's `regs.py` BLUNT / SENDOFF rules).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re

from .personas import PERSONAS, PunctuationPolicy


# 1. AI assistant / translationese / literary aphorism patterns (from Momo immersion-rules.md & Chinese grammar audit)
AI_FLAVOR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("nominalization", re.compile(r"(进行了一个?|进行了|予以|加以|产生了一种|给人一种.{1,10}的感觉|完成了.{1,6}的)")),
    ("ai_service_host", re.compile(r"(欢迎来到|很高兴认识|有什么可以帮|作为(一个|一名)?(主播|AI|助手)|祝你好梦|元气满满|最大的动力)")),
    ("literary_aphorism", re.compile(r"(某种意义上|仿佛在|一丝|不禁|手在想事情|灵魂深处|宿命|在这一刻|总而言之|综上所述)")),
    ("therapy_cliche", re.compile(r"(听起来你(很|现在)|我能理解你的感受|每个人都有自己的节奏|身体是革命的本钱)")),
    ("echo_question_prefix", re.compile(r"^(关于你问的|针对你的问题|对于这个问题)")),
)

# 2. Tieba / Bilibili '大肥鱼' comment-bot clichés
TIEBA_CLICHE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("dafeiyu_slang", re.compile(r"(家人们谁懂|家人们|太有画面感了?|深深打动了我|狠狠共情|属于是|一整个.{1,6}住|绝绝子|泰裤辣|尊嘟假嘟)")),
)

# 3. Lore-breaking blunt spoilers / forbidden farewells (from Momo v5/server/regs.py & persona.md)
MOMO_FORBIDDEN_FAREWELL_RE = re.compile(r"(拜拜|再见|886|下次再来)")
BLUNT_SPOILER_RE = re.compile(
    r"(笔仙|两个人一起送|一起送(她|它|走)|我帮你送|通关|攻略|隐藏结局|A结局|B结局|C结局|Ω结局|第一步你应该|系统提示)"
)

# Bracketed stage action descriptions (except Momo's occasional （小声）)
STAGE_BRACKET_RE = re.compile(r"[（(](?!小声[）)])[^）)]{1,16}[）)]")
EMOJI_OR_KAOMOJI_RE = re.compile(r"[~～✨🌟😊😂😭🥺🙏💪❤️]|(\^\^)|(>_<)|(T_T)", re.UNICODE)
MULTI_COMMA_RE = re.compile(r"[，,][^！？!?。]{1,12}[，,]")
CHOPPY_PERIOD_RE = re.compile(r"[^。]{1,8}。[^。]{1,8}。")


@dataclass
class LintDiagnostics:
    original: str
    cleaned: str
    violations: list[str] = field(default_factory=list)
    hard_rejected: bool = False


def audit_chinese_naturalness(text: str, actor_name: str = "寞寞") -> list[str]:
    """Pure diagnostic check (used both at runtime and in Benchmark Experiment 2 to score raw outputs)."""
    issues: list[str] = []
    s = (text or "").strip()
    if not s:
        return issues

    policy = PERSONAS.get(actor_name, PERSONAS["寞寞"]).policy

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
    if not policy.allow_comma and ("，" in s or "," in s):
        issues.append("punctuation:forbidden_comma")
    if not policy.allow_period and "。" in s and not (policy.allow_lone_period and s == "。"):
        issues.append("punctuation:forbidden_period")
    if EMOJI_OR_KAOMOJI_RE.search(s):
        issues.append("style:tilde_or_emoji")
    if STAGE_BRACKET_RE.search(s):
        issues.append("style:stage_direction_brackets")
    if actor_name in ("寞寞", "夜航", "芝士焗饭", "小满", "27") and MOMO_FORBIDDEN_FAREWELL_RE.search(s):
        issues.append("lore:forbidden_farewell")
    if BLUNT_SPOILER_RE.search(s):
        issues.append("lore:blunt_spoiler")
    if len(s) > policy.max_chars + 6:
        issues.append(f"length:exceeds_{policy.max_chars}")
    return issues


class ChineseSurfaceLinter:
    """Deterministic sanitizer that shapes punctuation fingerprints and blocks immersion-breaking lines."""

    def clean_line(
        self,
        text: str,
        *,
        actor_name: str = "寞寞",
        serious_context: bool = False,
        fallback_line: str = "",
    ) -> LintDiagnostics:
        raw = (text or "").strip()
        if not raw:
            return LintDiagnostics(original="", cleaned="")

        policy: PunctuationPolicy = PERSONAS.get(actor_name, PERSONAS["寞寞"]).policy
        violations = audit_chinese_naturalness(raw, actor_name=actor_name)
        s = raw

        # Hard reject on blunt spoilers or severe AI host / Tieba bot clichés
        hard_triggers = {
            "lore:blunt_spoiler",
            "ai_flavor:ai_service_host",
            "ai_flavor:literary_aphorism",
            "ai_flavor:therapy_cliche",
            "tieba_cliche:dafeiyu_slang",
        }
        if any(v in hard_triggers for v in violations):
            return LintDiagnostics(
                original=raw,
                cleaned=fallback_line,
                violations=violations,
                hard_rejected=True,
            )

        # Strip disallowed stage brackets, emojis, tildes, markdown emphasis
        s = STAGE_BRACKET_RE.sub("", s)
        s = EMOJI_OR_KAOMOJI_RE.sub("", s)
        s = s.replace("**", "").replace("*", "").replace("`", "")

        # Replace forbidden farewells for stream regulars & Momo
        if MOMO_FORBIDDEN_FAREWELL_RE.search(s):
            s = MOMO_FORBIDDEN_FAREWELL_RE.sub("早点睡", s)

        # Strip leading echo-question prefix ("关于你问的……，")
        s = re.sub(r"^(关于你问的[^，, ]*[，, ]*|针对你的问题[，, ]*)", "", s)

        # Simplify light nominalizations deterministically where safe
        s = re.sub(r"进行了一个?([^，,。！？\s]{2,4})", r"\1了一下", s)

        # Lone period exception for 27
        if policy.allow_lone_period and s == "。":
            return LintDiagnostics(original=raw, cleaned="。", violations=violations)

        # Punctuation fingerprint shaping
        if policy.halfwidth_qmark:
            s = s.replace("？", "?")
            s = re.sub(r"\?(?=[\u4e00-\u9fff])", "? ", s)
        else:
            s = s.replace("?", "？")

        if not policy.allow_comma:
            s = re.sub(r"[，,、；;]+", " ", s)
        if not policy.allow_period:
            s = re.sub(r"[。！!]+", " ", s)

        # Serious-context rule: strip trailing `w`/`ww` from 芝士焗饭 during danger/anomalies
        if serious_context or not policy.allow_trailing_w:
            s = re.sub(r"(?<=[0-9\u4e00-\u9fff\?…\s])w{1,4}$", "", s, flags=re.IGNORECASE)

        # Collapse multiple spaces and clip gracefully on clause boundary if over max_chars
        s = re.sub(r"\s{2,}", " ", s).strip()
        if len(s) > policy.max_chars:
            parts = s.split(" ")
            acc = ""
            for part in parts:
                cand = f"{acc} {part}".strip() if acc else part
                if len(cand) <= policy.max_chars:
                    acc = cand
                else:
                    break
            s = acc if len(acc) >= 4 else s[: policy.max_chars].rstrip()

        return LintDiagnostics(original=raw, cleaned=s, violations=violations, hard_rejected=False)
