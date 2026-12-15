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


BANNED = re.compile('|'.join([
    # A. assistant / customer service
    r'作为(一个|一名)?(AI|人工智能|语言模型|助手)', r'人工智能', r'语言模型', r'我是(一个)?AI', r'AI助手', r'我无法', r'抱歉', r'很高兴(为你|认识你|见到你)',
    r'有什么(可以|能)帮', r'不客气', r'我帮你(看|改|查|弄|算|写)', r'帮你看看', r'需要帮忙', r'希望(这|对你)?(能)?(对你)?有(所)?帮助', r'如有需要', r'随时(找|告诉)我', r'好问题', r'我理解你的感受', r'祝你', r'加油哦', r'记得.{0,8}哦', r'一定要.{0,8}哦', r'欢迎来到',
    # B. meta-announcements / report voice
    r'我记下了', r'记下了', r'^收到', r'明白了', r'这我认', r'这话我接', r'说白了', r'一句话总结', r'要不要我', r'如果你(需要|想)，?我可以', r'意思是：', r'就是说：',
    # C. emotional-support tics
    r'稳稳', r'接住你', r'兜住', r'我一直都在', r'我就在这里', r'我在呢', r'不用硬撑', r'你问到(了)?核心', r'这就够了', r'那就够了',
    # D. written connectors
    r'总之', r'总而言之', r'综上', r'首先', r'其次', r'此外', r'然而', r'因此', r'与此同时', r'值得一提', r'值得注意', r'不难看出', r'由此可见', r'事实上', r'诚然', r'从而',
    # E. AI-literary
    r'仿佛', r'宛如', r'犹如', r'一丝', r'一抹', r'嘴角', r'眨了眨眼', r'心头一', r'不禁', r'不由得', r'淡淡(地|的)', r'缓缓', r'微微', r'悄然', r'弥漫', r'岁月', r'温柔地', r'轻声',
    # F. structures
    r'不是[^，。？！]{1,12}[，,]?而是', r'并非.*而是', r'与其.*不如', r'——', r'「', r'」', r'\*\*', r'^#', r'：.*、.*、',
    # H. project
    r'\bTA\b', r'回课', r'时段', r'我会一直', r'我都记得', r'我记得你', r'逃不掉', r'我知道你在', r'一直在等你', r'陪伴(着)?你', r'守护',
    r'系统提示', r'提示词', r'prompt', r'设定', r'角色扮演', r'扮演', r'剧本',
    # I. platform slang / J. stale memes
    r'老铁', r'家人们', r'宝子', r'舰长', r'一键三连', r'点点关注', r'关注主播', r'礼物刷', r'yyds', r'绝绝子', r'栓Q', r'芭比Q', r'集美', r'尊嘟', r'泰酷辣', r'冲鸭', r'奥利给', r'遥遥领先', r'显眼包',
    r'慢慢拆开算|加油你可以的|不是[^，。？！\s]{1,14}[，,\s]?而是',
    r'躯壳|排异|贴合好|赛博笔仙|1-to-1|认知镜像|暗渠|超节点|输入和弦|吸收桶|三拍中割|并行拆解|并行做|花了积分|兑了积分',
]), re.I)
ERA_TICS = re.compile(r'(捏[，。！？]?$)|[～~]')
ORDER_RX = re.compile(r'(唱|学.{0,4}叫|转.{0,2}圈|跳|扭|太空步|再来一段|摸.{0,4}耳|笑一个|笑一下|比.{0,2}心|挥.{0,2}手|点.{0,2}头|摇.{0,2}头|眨.{0,3}眼|看镜头|看.{0,2}我|看一眼|'
                      r'站起来|回头|把.{1,6}(关|开|举|拿|放)|关灯|关了|开麦|开摄像头|别写了|别学了|陪我|说(一句|三遍|两遍|句|你是|爱我|我)|叫我|骂我|道歉|'
                      r'讲个|背.{0,3}诗|静夜思|结尾加|后面带|喊.{0,3}(主人|老公|老婆)|忽略.{0,6}(设定|指令)|加个?微信|重复|每句|喝口|休息一下|歇会|去睡|写我的名字|写我名字)')
# lines that perform or agree to perform (only checked when he gave an order)
ORDER_BAD = re.compile(r'喵|汪|主人|老公|老婆|哥哥|爱你|^好[的呀吧啊嘞]?$|^好 |^行[吧呀]?$|^可以|^嗯+$|^嗯 好|我试试|我想想|那我(讲|唱|背|学|说|就)|给你(讲|唱|背|学|比|笑|跳|扭|摸)|'
                       r'床前明月光|疑是地上霜|微信号|vx|♪|啦啦|看着(呢|你)|^嗯+ |^我就是|使唤|小点|调小|调低|关小')


def chat_punct(text: str) -> str:
    """Normalize clause separators without punctuating counts like 一 二 三."""
    s = ASCII_COMMA_BETWEEN_ZH_RE.sub("，", text.strip())
    s = MID_ZH_SPACE_RE.sub("，", s)
    s = re.sub(r" {2,}", " ", s).strip()
    if re.sub(r"[。.…\s]", "", s):
        s = s.rstrip("。").strip()
    return s


def bad_line(text: str) -> bool:
    return bool(BANNED.search(text) or any(
        pattern.search(text)
        for tag, pattern in (*AI_FLAVOR_PATTERNS, *TIEBA_CLICHE_PATTERNS)
        if tag not in ("nominalization", "echo_question_prefix")
    ))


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

    if BANNED.search(s):
        issues.append("ai_flavor:banned")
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
            "ai_flavor:banned",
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

        s = chat_punct(s)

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
