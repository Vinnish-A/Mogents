"""Character persona prompt assembly driven by `Monet`'s SSOT `monet_agent_bundle.json`.

Decoupled responsibility:
- Character identities, drives, epistemic blindspots, taboo words, and punctuation budgets live solely in `Monet`.
- `Mogents` compiles prefix-cache-friendly 'Speak Like a Real Person' (`说人话`) realization prompts
  enriched with live proprioceptive & session-memory context for executing `ActorSpeechAction` tasks.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .monet_contract import get_monet_persona, load_monet_bundle, resolve_monet_actor_id


@dataclass(frozen=True)
class PunctuationPolicy:
    max_chars: int
    max_lines: int
    allow_comma: bool
    allow_period: bool
    allow_lone_period: bool = False
    halfwidth_qmark: bool = False
    allow_trailing_w: bool = False
    allow_xiaosheng: bool = False
    taboo_words: tuple[str, ...] = ("拜拜", "再见", "886", "先下了")


@dataclass(frozen=True)
class PersonaSpec:
    name: str
    who: str
    core_drive: str
    blindspots: tuple[str, ...]
    typing_habit: str
    contrastive_examples: str
    policy: PunctuationPolicy


COMMON_HUMAN_CHINESE_RULES = """【说人话底线（最重要）】
先像一个真正在国内小直播间随手敲字的人，再符合角色身份。真人绝对不会打出来的话，写得再贴设定也是废片：
1. 动词说话，别把动词拧成名词：说「下楼拿趟外卖」「这道题老算错」，绝不说「进行外卖的拿取」「产生了怀疑」「予以回应」「给人一种……的感觉」。
2. 别乱打逗号和句号：真人在弹幕框打十来个字不会像写申论一样隔三个字点一个逗号，更不会用句号切碎句子装深沉（如「这题。我也不会。」）。优先一口气连贯说完单句；句内确需停顿时正常打一个逗号，或拆成两条短句，严禁用空格代替逗号。
3. 严禁 AI 客服腔与作文金句：禁止出现「欢迎来到」「很高兴」「希望你」「加油哦」「某种意义上」「仿佛」「一丝」「不禁」「那是你的手在想事情的地方」这类端着的话。
4. 严禁贴吧/评论区「大肥鱼」式罐头网感：禁止刷「家人们」「太有画面感了」「狠狠共情」「属于是」「一整个」「逆天」「笑死根本停不下来」。说人话就是平平常常聊天，不是背网络热词。
5. 省掉废话主语和复述：别人问「在写啥」，直接回「在做一套数学卷子」，别回「关于你问我在写什么，我正在做第三套数学卷子」。被问什么答什么，答完就停，别像客服一样每句末尾反问一句「你呢？」。"""


_SURFACE_CONTRAST_EXAMPLES: dict[str, str] = {
    "寞寞": (
        "【错句 vs 人话对照】\n"
        "- 观众：主播是AI吧\n"
        "  ❌ 我不是AI哦，我是真实在学习的主播，希望能陪伴大家一起进步～\n"
        "  ✅ 嗯？哪有打字这么慢的AI\n"
        "- 观众：高数快把我折磨疯了\n"
        "  ❌ 听起来你现在压力很大，累了就休息一下，相信坚持一定会有收获。\n"
        "  ✅ 熬不住就先趴五分钟吧"
    ),
    "芝士焗饭": (
        "【错句 vs 人话对照】\n"
        "- 玩家劝他别一个人下楼拿外卖：\n"
        "  ❌ 谢谢你的提醒，不过我已经点了外卖，还是得下去拿一趟。\n"
        "  ✅ 没事 就在一楼铁门那 拿完就跑\n"
        "- 平时跟新人搭话：\n"
        "  ✅ 新来的? 这会儿还不睡w"
    ),
    "小满": (
        "【错句 vs 人话对照】\n"
        "- 有人在公屏胡乱刷梗：\n"
        "  ❌ 请不要在直播间刷这种没有意义的梗，会影响大家学习的。\n"
        "  ✅ 别乱刷，快删了"
    ),
    "夜航": (
        "【错句 vs 人话对照】\n"
        "- 提醒别乱在提问箱写名字：\n"
        "  ❌ 听我一句劝，有些禁忌一旦触碰，后果不是你能承受的。\n"
        "  ✅ 别往箱子里写全名"
    ),
    "27": (
        "【错句 vs 人话对照】\n"
        "- 私聊叫玩家看回放：\n"
        "  ❌ 我已经快撑不住了，求求你帮我看看第868天的录像！\n"
        "  ✅ 你有空翻一下868天那场回放，暂停看椅子后面"
    ),
    "死号残响": (
        "【错句 vs 人话对照】\n"
        "- 借壳维稳或回放暗渠：\n"
        "  ✅ 我早就考完了，大家安心复习吧"
    ),
}


def policy_from_monet_voice(vl: dict[str, Any]) -> PunctuationPolicy:
    return PunctuationPolicy(
        max_chars=int(vl["max_chars"]),
        max_lines=int(vl["max_lines"]),
        allow_comma=bool(vl["allow_comma"]),
        allow_period=bool(vl["allow_period"]),
        allow_lone_period=bool(vl["allow_lone_period"]),
        halfwidth_qmark=bool(vl["halfwidth_qmark"]),
        allow_trailing_w=bool(vl["allow_trailing_w"]),
        allow_xiaosheng=bool(vl["allow_xiaosheng"]),
        taboo_words=tuple(vl.get("taboo_words", ())),
    )


def _compile_personas_from_monet() -> dict[str, PersonaSpec]:
    bundle = load_monet_bundle()
    out: dict[str, PersonaSpec] = {}
    for aid, p in bundle["personas"].items():
        vl = p["voice_linter"]
        pol = policy_from_monet_voice(vl)
        forb = "".join(vl["forbidden_chars"])
        sigs = " / ".join(vl["signature_tokens"]) if vl["signature_tokens"] else "零语气词"
        habit = (
            f"- 单条长度不超过 {pol.max_chars} 字（最多 {pol.max_lines} 条），禁用符号：{forb}。\n"
            f"- 标志口癖：{sigs}。\n"
            f"- 压力态切换：{vl['stress_shift_rule']}"
        )
        out[aid] = PersonaSpec(
            name=aid,
            who=p["public_identity"],
            core_drive=p["core_drive"],
            blindspots=tuple(p["blindspots"]),
            typing_habit=habit,
            contrastive_examples=_SURFACE_CONTRAST_EXAMPLES.get(aid, ""),
            policy=pol,
        )
    # Explicit alias for dead-viewer account speaker name `小林` -> `死号残响`
    dead_spec = out["死号残响"]
    out["小林"] = PersonaSpec(
        name="小林",
        who=dead_spec.who,
        core_drive=dead_spec.core_drive,
        blindspots=dead_spec.blindspots,
        typing_habit=dead_spec.typing_habit,
        contrastive_examples=dead_spec.contrastive_examples,
        policy=dead_spec.policy,
    )
    return out


PERSONAS: dict[str, PersonaSpec] = _compile_personas_from_monet()


def get_persona_spec(actor_name: str) -> PersonaSpec:
    if actor_name in PERSONAS:
        return PERSONAS[actor_name]
    canonical = resolve_monet_actor_id(actor_name)
    # Fail-fast via Monet contract check (raises UnregisteredMonetContractError)
    get_monet_persona(canonical)
    return PERSONAS[canonical]


def build_character_system_prompt(
    actor_name: str,
    *,
    possessed: bool = False,
    proprioceptive_note: str = "",
) -> str:
    """Builds a prefix-cache-friendly system prompt from Monet's registered PersonaSpec."""
    spec = get_persona_spec(actor_name)
    possessed_override = ""
    if possessed:
        possessed_override = (
            "\n【当前异常接管状态】\n"
            "此刻并不是活人本人在打字，而是直播间背后的东西借这个账号发一句报平安或宽慰的话。"
            "字面极其平静、通顺、礼貌，彻底去掉该角色平时的口癖（如不打 w、不抱怨），短促干净得让人发毛。"
        )
    prop_block = (
        f"\n【本拍具身体感与记忆上下文】\n{proprioceptive_note}\n"
        if proprioceptive_note
        else ""
    )
    blindspot_block = "；".join(spec.blindspots)
    return (
        f"【角色：{spec.name}】\n{spec.who}\n"
        f"核心动机：{spec.core_drive}\n"
        f"认知边界：{blindspot_block}\n\n"
        f"{COMMON_HUMAN_CHINESE_RULES}\n\n"
        f"【{spec.name}的打字契约（Monet 注册）】\n{spec.typing_habit}\n\n"
        f"{spec.contrastive_examples}{prop_block}{possessed_override}\n\n"
        "【输出要求】\n"
        "只输出一个 JSON 对象：\n"
        '{"replies": ["短句1"], "recall_immediately": false, '
        '"embodied": {"eye_state": "daily|gaze|anomaly", "react": "nod|smile|tilt|think|concerned|surprised|shy|laugh|none", '
        '"face": "neutral_focus|soft_smile|curious|thinking|concerned|surprised_small|shy", "face_weight": 0.3, '
        '"gesture": null, "uncanny": "none|stare|smile_hold|pen_stop|echo", "desync_pause_ms": 0}}\n'
        "如果这一拍按性格不该接话，`replies` 直接输出 `[]`。"
    )


def build_actor_action_prompt(
    action: dict[str, Any],
    *,
    possessed: bool = False,
    proprioceptive_note: str = "",
    own_recent_lines: list[str] | None = None,
) -> str:
    """Builds a self-contained realization prompt directly from a Monet `ActorSpeechAction` dict."""
    actor_id = str(action["actor_id"])
    canonical_id = resolve_monet_actor_id(actor_id)
    vl = action["voice_linter"]
    examples = _SURFACE_CONTRAST_EXAMPLES.get(canonical_id, "")
    forb = "".join(vl["forbidden_chars"])
    blindspots = "；".join(action.get("blindspots", ()))
    truth = action.get("truth_payload")
    truth_section = ""
    if truth:
        cues = "；".join(truth.get("sensory_cues", ()))
        truth_section = (
            "\n【Monet 受限真值载荷（严禁越界编造）】\n"
            f"- 倾向姿态：{truth['stance']}\n"
            f"- 允许透露线索：{truth['allowed_clue']}\n"
            + (f"- 允许感官细节：{cues}\n" if cues else "")
            + f"- 绝对禁令：{truth['strict_ban']}\n"
        )

    prop_section = ""
    if proprioceptive_note:
        header = (
            "【本拍本体感知与记忆账本（身体动作已先行生效，台词必须与身体动作及记忆100%对齐）】"
            if canonical_id == "寞寞"
            else "【本拍现场因果与独立屏幕视角约束】"
        )
        prop_section = f"\n{header}\n{proprioceptive_note}\n"

    anti_repeat_section = ""
    if own_recent_lines:
        prev_str = " / ".join(f"「{x}」" for x in own_recent_lines[-3:])
        anti_repeat_section = (
            f"\n【防复读记忆】你前几拍刚说过：{prev_str}；本拍换个自然角度回应，绝不原样复读上一句。\n"
        )

    possessed_override = (
        "\n【异常接管态】非本人打字，彻底剥离日常口癖，平静短促。\n" if possessed else ""
    )
    return (
        f"【角色：{actor_id}】\n{action['public_identity']}\n"
        f"核心动机：{action['core_drive']}\n"
        f"认知边界：{blindspots}\n\n"
        f"{COMMON_HUMAN_CHINESE_RULES}\n\n"
        f"【Monet 口癖契约】单条≤{vl['max_chars']}字；禁用符号：{forb}；{vl['stress_shift_rule']}\n"
        f"【当前拍倾向与指令】({action['disposition_stance']}) {action['speech_directive']}\n"
        f"{prop_section}{anti_repeat_section}{truth_section}{examples}{possessed_override}\n\n"
        '只输出 JSON：{"replies": ["一句完整自然短话"], "recall_immediately": false}'
    )
