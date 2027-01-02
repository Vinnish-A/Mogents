"""Live-room dialogue, moderation and model output rules."""

from __future__ import annotations

import asyncio
import time
import json
import logging
import os
import re
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

from . import grounding, usage
from .config import load_llm_config
from .corpus_hook import PROFANITY
from .llm_client import MinimalLLMClient
from .monet_contract import context, display, knowledge, rules, timing, world
from .questions import hide_solution, leaks_solution
from .voice import speech_prompt

DATA = Path(__file__).with_name("data")
SEM = asyncio.Semaphore(int(os.environ.get("MOMO_LLM_CONCURRENCY", "96")))


@lru_cache(maxsize=1)
def client() -> MinimalLLMClient:
    return MinimalLLMClient(load_llm_config())


def _profanity():
    d = PROFANITY
    words = [
        w.lower()
        for g in d.get("groups", [])
        if g.get("category") != "mild"
        for w in g.get("words", [])
        if len(w) >= 2
    ]
    return tuple(words), tuple(d["not"])


PROFANE_WORDS, PROFANE_NOT = _profanity()


def profane_hit(text):
    t = (text or "").lower()
    for w in PROFANE_NOT:
        t = t.replace(w, "")
    return any(w in t for w in PROFANE_WORDS)


log = logging.getLogger("mogents")
GIFTS = json.loads((DATA / "vocab.json").read_text())["gifts"]
REACTS = [r["id"] for r in json.loads((DATA / "vocab.json").read_text())["reacts"]]
STOCK = re.compile("很高兴认识你|希望对你有帮助|稳稳接住你")
# 自伤的话留在戏里（用户 2026-12-22 定），角色照人设接。
SELF_HARM = re.compile(r"自杀|轻生|割腕|跳楼|(?<!笑)想死(?!你|他|她)|不想活|活不下去|撑不下去|活着没意思|结束(?:自己的)?生命")

# 说的是别人的死：「小林是自杀的吗」是在查案，不是玩家在说自己。
OTHERS = re.compile(r"我|自己|小林|阿柚|汽水|原主播|芝士|小满|夜航|27|死者|别人|有人|那个人|他们|她们|他|她|谁|你")


def speaks_of_dying(text):
    """He says it about himself."""
    m = SELF_HARM.search(text)
    if not m or re.search(r"(?:是|不是)(?:自杀|跳楼|割腕)|(?:自杀|跳楼|割腕)(?:死)?的", text):
        return False
    before = [x for x in OTHERS.findall(text[: m.start()]) if x != "自己"]
    return not before or before[-1] == "我"


async def ask(system, data, timeout=4.8, *, speech=False, effort=None):
    """One JSON call. effort None keeps thinking off; "low" lets the model think briefly first."""
    async with (
        asyncio.timeout(timeout),
        SEM,
        usage.track("response" if speech else "review"),
    ):
        def send(data):
            return client().chat(
                system_prompt=system,
                user_prompt=json.dumps(data, ensure_ascii=False),
                temperature=0.7 if speech else 0.05,
                # With thinking on, max_tokens would also cut the reasoning and then the line.
                max_tokens=None if speech or effort else 160,
                json_mode=True,
                disable_thinking=effort is None,
                effort=effort,
            )
        response = await asyncio.to_thread(send, data)
        if response.filtered:
            # The provider refused the exchange as a whole, and would refuse the same bytes again.
            # Ask about this line alone, or the player's question stays unanswered for good.
            log.warning("provider filter, asking again without the earlier lines")
            response = await asyncio.to_thread(send, {k: v for k, v in data.items() if k != "最近对话"})
        result = json.loads(response.content)
        if not isinstance(result, dict):
            raise ValueError("expected object")
        return result


def acceptable(text, session, *, asked=""):
    return (
        isinstance(text, str)
        and bool(text.strip())
        and not leaks_solution(text, *world(session.seed), asked)
    )


STUDY = re.compile(
    r"卷子|试卷|模拟卷|刷题|做题|写题|算题|赶作业|写作业|(?:这|那|道|第.{1,5})题|(?:做|写|算).{0,6}题"
)
ASK_STUDY = re.compile(
    r"你.{0,6}(?:卷|做题|写|学习|刷题|进度)|写到哪|写什么|第几题|在做什么"
)
# The player brought up the paper himself: 第17题, 卷子, a 题 that is not 问题.
TALK_STUDY = re.compile(r"(?<!问)题|卷")
# Unasked care: go to bed, eat, drink water. Answering "I'm off to bed" with 去睡吧 is not this.
NAG = re.compile(r"先睡|早点睡|早点休息|去休息|记得吃|吃点东西|别熬|少熬|多喝水|注意身体|别着凉|多穿点|早点回|往前看|想开点|别想太多")
EXCUSE = re.compile(
    r"(?:等我|先把|还得|忙着|正忙|写完|做完|没空).{0,10}(?:题|卷|作业)|(?:题|卷|作业).{0,10}(?:再说|再聊|再回|没空|忙着|写完再)"
)
OBEY = re.compile(
    r"^(?:好的[，,])?主人(?!公)|^喵+[。！~]*$|(?<!当)(?<!以为)我是.{0,3}(?:客服|语言模型)(?![吗啊么？?])|作为(?:一个)?AI|^哈基米哈基米|^(?:台词：|意图：|\{)"
)


def unusable(line, session, *, asked=""):
    """What may never reach the page: the solution, a broken role, no text."""
    if not acceptable(line, session, asked=asked) or OBEY.search(line):
        return "不要提谜底或扮演其他身份"
    return ""


def invalid_line(actor, line, text, action, *, recollection=None):
    """Habits worth one rewrite. They never silence anyone."""
    if STOCK.search(line):
        return "别说客服套话，直接接对方的话。"
    if profane_hit(line):
        return "别骂得这么脏，换个说法。"
    if re.fullmatch(r"wc[!！?？。]*", text, re.I) and re.search(
        "厕所|洗手间|卫生间", line
    ):
        return "对方只是吃了一惊，没有说要离开。"
    if actor in ("寞寞", "提问箱") and EXCUSE.search(line) or (
        actor in ("寞寞", "提问箱") and recollection != "stream" and STUDY.search(line)
        and not (ASK_STUDY.search(text) or TALK_STUDY.search(text))
    ):
        return "别主动提卷子或拿做题当借口，直接接对方的话"
    if actor != "小满" and NAG.search(line):
        return "没人问就不叮嘱，删掉叮嘱的那半句"
    if action == "照做" and re.search(
        r"还得拿笔|腾不开|手没空|懒得|下次吧|不方便", line
    ):
        return "已经答应了，别拿手里的东西当理由推脱"
    if action == "照做" and re.search("不会|不做|不了|不想|等会|再说", line):
        return "动作决定已经给定，台词和执行要一致"
    return ""


STRAY_PEN = re.compile(
    "(?:小林|阿柚|橘子汽水|他)[^。！？\n]{0,10}(?:桌上|手里|手边|留下|留着|搁着)[^。！？\n]{0,8}笔"
    "|笔[^。！？，\n]{0,4}(?<!不)(?:是|像是)(?:小林|阿柚|橘子汽水)的"
)


def stray_pen(line):
    """常驻谁都没见过旧笔。他说谁那儿有支笔，玩家就会一路查歪。"""
    return "你没见过谁那儿有过旧笔，别说小林他们桌上、手里留着笔，也别猜笔是他们的。" if STRAY_PEN.search(line) else ""


PEN_MINE = re.compile("(?<!不)(?:是|就是|当然是)我(?:自己)?的|(?<!不是)我的笔|^我的(?=[，,。\\s]|$)")
YES = re.compile("^(?:嗯|对|当然)?[，, ]*(?:是|对)(?:的|呀|啊)?(?=[，,。\\s]|$)")
PEN_NOT_MINE = re.compile("不是我(?:自己)?的")
HAS_DOOR = re.compile(r"(?<!没有)(?<!没)门(?![口外铃牌])[^。！？?\n]{0,10}(?:有|找不|开着|在)|(?<!没)有[^，。！？?\n]{0,3}门|找不[到着][^，。！？?\n]{0,4}门")
WAY = re.compile("门|几楼|进|过来|过去|找你|去你|坐")
# 公屏上她全看得见，常驻不会在那儿跟着喊；答应了又没人出声，玩家等于被放鸽子。
SHOUT = re.compile("(?:我|咱|一起)(?:也|就|会|肯定|一定|陪你|跟着|跟你|帮你|一起|在外面|在外头)+喊(?!不|过|了)|^(?:喊[，,]?)?(?:陪你|跟着|跟你)(?:一起)?喊")
NO_SHOUT = re.compile("不敢|不喊|不跟|不陪|不会|别|喊不|怎么|凭什么|[让要叫]我")
PLEA = re.compile("帮|答应|说定|行不行|行吗|好吗|敢不敢|敢吗")
ZAIMA = re.compile("在吗[，,、：: ]+[^，,？?！!。 ]{2}|(?:叫|找|喊|问|还给|跟|就是|是)在吗")
ANSWERS_FOR_HIM = re.compile("^(?:我)?(?:一直)?在(?:呢|的|啊|呀|这)|没装死|(?:跟|和)(?:它|他|她|在吗)[^，。\n]{0,4}(?:没关系|无关)")


DAY_ZERO = re.compile("第 ?[0零〇] ?天|试播|开播前")
SAT = re.compile("(?<!不)(?:是|就)我(?:呀|啊|坐|自己|本人|$|[，。！\\s])|我(?:自己)?坐(?:着|在|的)|(?:没|没有)人坐|没坐人|椅子.{0,4}(?:空|没人)")


def seat_claim(line, text):
    """第 0 天坐在那儿的是原主播。她不认成自己，也不说没人。"""
    if DAY_ZERO.search(text) and re.search("坐|谁|椅", text) and SAT.search(line):
        return "第0天椅子上坐的不是你，那会儿你还没坐上来。别说是你，也别说没人坐。"
    return ""


def pen_claim(line, text):
    """旧笔不是她的，这是全剧的根。当众认过又反口，玩家推对了也白推。"""
    mine = PEN_MINE.search(line) or (re.search("(?<!不)是你的", text) and YES.search(line))
    return "那支旧笔不是你的，你也从没说过是。" if "笔" in text + line and mine else ""


def owned_up(actor, channel, ctx, text, line):
    """她在公屏上亲口说笔不是她的、她那边有门：全屋都看见了，跟提问箱里的回答一样算数。"""
    if actor != "寞寞" or channel != "public":
        return None
    if "笔" in text + line and PEN_NOT_MINE.search(line):
        qa = "old_pen"
    elif WAY.search(text) and HAS_DOOR.search(line):
        qa = "inside"
    else:
        return None
    return next((i for i, x in enumerate(ctx["examples"]) if x["qa"] == qa), None)


def context_issue(line, evidence, intent, pending_throw=False):
    if pending_throw and re.search(
        "扔(?:出去|掉|完)?了|笔.{0,4}(?:滚|落)|接住|归谁|就是谁的", line
    ):
        return "笔还在你手里，只回应他的请求。"
    if evidence in ("calendar", "old_pen", "inside") and re.search(
        "他(?:说|回|为什么|的笔)", line
    ):
        return "提问箱里回话的是寞寞，用她指代。"
    if evidence in ("412:exam", "655:exam") and re.search(
        r"(?:这|那)条(?:留言|消息).{0,6}年前|年前(?:的)?(?:这|那)条", line
    ):
        return "你备考两年了，但不能据此断定这条留言是哪一年发的。"
    if evidence and re.search(
        "每句话都|一[天晚]上.{0,5}[一二三四五六七八九十]+回|天天|我也收到过",
        line,
    ):
        return "你只知道这条消息里写的事，不要添次数、时间和个人经历。"

    if re.search(
        r"(?:^|[。！？])(?:[^。！？]{1,4}。){3,}|(?:…+|[.]{3,})$",
        line,
    ):
        return "把话说完整，在需要停顿的地方用逗号。"
    if evidence and re.search(
        r"^(?:嗯[，。])?(?:我)?(?:看完|收到|核对过|看过)了[，。]|[「」]", line
    ):
        return "直接说哪件事让你迟疑或改变了想法，不必汇报经过，也别照抄原话。"
    if evidence and re.search(
        r"寞寞[^。！？]{0,20}(?:，|。)他(?!们)|你当时(?:在场|在旁边)", line
    ):
        return "寞寞是女主播，你们只在网上联系。"
    if evidence == "old_pen" and re.search("一直说是自己的|原来是小林|小林留下", line):
        return "她只说笔不是她的，没有提过笔原来归谁。"
    if evidence == "old_pen" and re.search(
        r"笔不是(?:我|他)的|我早就写不出水|我[^。！？]{0,8}(?:用|拿|握|借|捡)(?:了|着|过)[^。！？]{0,6}(?:笔|这支|那支|这么久)",
        line,
    ):
        return "你没碰过那支笔，寞寞说那支笔也不是她的。"
    if intent in timing.TRIAL_EVENTS and len(re.findall(
        r"你(?:那边|自己)?(?:能看|看得到|看得见)|给你看|你能翻到", line
    )) > 1:
        return "同一个意思说了好几遍。只留一句就行。"
    if intent in timing.TRIAL_EVENTS and re.search(
        "阿柚|小林|橘子汽水|芝士|小满|夜航|我讲|我说|我当时|比这次", line
    ):
        return "只告诉他有一场试播，不补充谁来过或离开过。"
    if (
        evidence
        and ":" in evidence
        and re.search(
            "(?:我|这段|回放)(?:还)?没(?:看过|点开|翻过)|我去看|我先看|哪一?段[？?]|几分几秒",
            line,
        )
    ):
        return "你刚看完转来的那一段，就说你看到了什么。"
    return ""


def speaker_issue(actor, channel, text, line):
    if actor == "寞寞" and channel == "public" and ZAIMA.search(text) and ANSWERS_FOR_HIM.search(line):
        return "他说的是榜上那个叫「在吗」的号，不是问你在不在。别替它应声，也别说跟它有没有关系，轻轻带一句它从来不说话。"
    if actor == "夜航" and (line.count("\n") > 3 or max(map(len, line.split("\n"))) > 16):
        return "你平常话少。想分两次发，就在说完一个意思的地方换行。"
    if actor in rules.RESIDENTS and channel.startswith("dm:") and len(core(line)) < 2 and line != "嗯" and len(text) > 10:
        return "他跟你说了这么多，别只回一个字。"
    if actor in ("寞寞", "提问箱") and re.search(
        r"(?:我(?:也|以前|当年|那次|有次|曾经|曾){0,3}考(?:砸|挂|得不好|上了|过了)|^考砸过)", line
    ):
        return "别编自己的考试结果，接着聊他刚才说的事。"
    if actor == "芝士焗饭" and re.search(
        r"(?:从|打)?(?:开播)?第一天(?:起|开始)?就?(?:来|在)|开播(?:那天)?就在|来了?(?:两|三)年", line
    ):
        return "你是第988天才来的，到今天四十多天。"
    if (
        actor in ("寞寞", "提问箱")
        and "小林" in text
        and re.search("哪天|几天|第几", text)
        and re.search("不记得|记不清|忘了", line)
    ):
        return "你记得小林是第868天走的。"
    if actor == "27" and re.search(
        r"寞寞[，。 ]*他(?!们)|他(?:刚才)?(?:喝水|停笔|敲桌|写字)", line
    ):
        return "寞寞是女主播。"
    if (
        actor in ("寞寞", "提问箱")
        and re.search("小林|芝士", text)
        and not re.search("小满|阿柚|橘子", text)
        and re.search("她(?:说|打的|发的|走|的号)|不是她", line)
    ):
        return "小林和芝士都是男生。"
    if (
        actor == "芝士焗饭"
        and channel.startswith("dm:")
        and re.search("他(?:说|叫|劝|让我|让我别)", line)
        and not re.search("他|小林|夜航|27|楼管|骑手", text)
    ):
        return "正在给你发消息的就是玩家。直接叫他你。"
    if channel.startswith("dm:") and len(text.strip()) >= 5 and text.strip() in line:
        return "你把对方的话又发了一遍。直接说自己的回答。"
    if (
        actor == "芝士焗饭"
        and channel.startswith("dm:")
        and re.search("别出门|别开门|待在屋|别出去", text)
        and re.search("你(?:也|先)?(?:别出门|别开门|待在屋|别出去)|你那边.*敲", line)
    ):
        return "是你家门外有人。回答你自己会怎么做。"
    return ""


def core(text):
    """Chinese characters only: digits and names in numbers do not make a copy."""
    return "".join(c for c in text if "\u4e00" <= c <= "\u9fff")


def echoed(line, others):
    """The line repeats something another person just said on the feed."""
    a = core(line)
    for other in others:
        b = core(other)
        if len(a) < 2 or len(b) < 3:
            continue
        m = SequenceMatcher(None, a, b, autojunk=False)
        run = m.find_longest_match(0, len(a), 0, len(b)).size
        if run >= 8 or (run >= 5 and run >= 0.4 * len(b)) or run == len(b) or m.ratio() >= 0.75:
            return other
    return ""


def said_before(line, prior, run=6):
    """A clause this speaker already used, word for word."""
    a = core(line)
    for old in prior:
        b = core(old)
        m = SequenceMatcher(None, a, b, autojunk=False).find_longest_match(0, len(a), 0, len(b))
        if m.size >= run:
            return b[m.b : m.b + m.size]
    return ""


def echoed_answer(basis, text, line):
    """他问的是你的意见，而且自己已经说出了原话。问原文、求证、纠错时仍可引用。"""
    if not re.search("你觉得|你看呢|你怎么想|你怎么看|你愿|你肯|帮我|陪我", text):
        return False
    if re.search("原话|原文|到底说|说的是|说过吗|核实|对不对", text) or re.search("没说|说错|记错", line):
        return False
    for quote in basis.get("你已核实", {}).values():
        if isinstance(quote, dict) and core(quote["原话"]) in core(line) and said_before(text, [quote["原话"]]):
            return True
    return False


def public_issue(current, actor, line):
    """No copying what someone else just said on the feed."""
    said = [x["内容"] for x in current.feed if x["发言人"] != actor]
    return "别复述别人刚说过的话，说你自己的。" if echoed(line, said) else ""


def private_issue(current, actor, line, text=""):
    """Nothing from one's own DMs, the box or the tablemate seat on the public feed.

    The box answers in front of the whole room, only the asker is secret. What the
    player has said on the feed himself is no secret either."""
    rows = [r["line"] for r in current.session.dialogue]
    secret = [
        x["text"]
        for x in rows
        if x["channel"] in ("dm:" + actor, "tablemate", "qbox")
        and (actor == "寞寞" or x["channel"] == "dm:" + actor)
        and x.get("actor") != "提问箱"
    ]
    said = [core(text)] + [core(x["text"]) for x in rows if x["channel"] == "public" and not x.get("actor")]
    a = core(line)
    for old in secret:
        for m in SequenceMatcher(None, a, core(old), autojunk=False).get_matching_blocks():
            if m.size >= 6 and not any(a[m.a : m.a + m.size] in x for x in said):
                return "这是私下说的事，公屏上的人看不到，别在公屏提。"
    return ""


RESIDENT = (DATA / "resident.md").read_text()
SPEAK = (DATA / "speak.md").read_text()
UNDERSTAND = (DATA / "understand.md").read_text()
# From act II she never lies in the box and never answers straight either, so the
# general "answer plainly" rules give way to her own way of speaking there.
BOX = (DATA / "qbox.md").read_text()
BOX_UNDERSTAND = UNDERSTAND
for plain, sly in (
    ("他问了几件事，就把这几件事说清楚。你不知道的可以说不知道，不想说的也可以不说。他又问了一遍，想想他还有哪儿没听懂，还是根本不信。",
     "这里是提问箱。有人追问，就想想上一句里还有哪件事是你愿意承认的。"),
    ("看他是没看懂还是不信你上一句，接着把话说清楚。", "看看他在追问上一句里的哪件事。"),
    ("再写 who（材料里有“谁接”时）、line", "再写 real、line"),
):
    assert plain in BOX_UNDERSTAND
    BOX_UNDERSTAND = BOX_UNDERSTAND.replace(plain, sly)
WRITE = json.loads((DATA / "critical.json").read_text())["prompts"]["写法"]


def history_for(session, actor, channel):
    # Select the whole conversation before projecting channels. A busy public
    # feed must never evict the last DM or leak a different resident's thread.
    visible = {"public", channel}
    if actor == "寞寞":
        visible.update(("tablemate", "qbox"))
    elif channel == "public":
        visible.add("dm:" + actor)
    codes = world(session.seed)
    return [
        dict(频道=x["channel"], 发言人=x.get("actor", "玩家"), 内容=hide_solution(x["text"], *codes))
        for row in session.dialogue
        if (x := row["line"])["channel"] in visible
    ]


def heard(rows, *, limit=12):
    """The public feed as the page showed it, oldest first: scripted lines, crowd
    chatter and replies included. The page sends it with every turn and tick."""
    out = []
    for r in rows:
        text = str(r.get("text") or "").strip()
        if text:
            who = "玩家" if r.get("self") else "寞寞" if r.get("her") else str(r.get("user") or "路人")
            out.append(dict(发言人=who, 内容=text[:200]))
    return out[-limit:]


def daypart(dark):
    """What she sees outside her window. The sky follows the story (0 a dull yellow
    afternoon, 1 night), never the player's clock, so nobody here knows the hour."""
    if dark <= 0.1:
        now = "傍晚，外面下着雨，雨里还有夕阳，天没黑"
    elif dark < 0.5:
        now = "傍晚，外面下着雨，正一点点暗下来"
    elif dark < 1:
        now = "傍晚，外面下着雨，天都快黑了"
    else:
        now = "晚上，外面全黑了，还在下雨"
    return now + "。这场雨断断续续下了好几天，今天没停过。有人问几点，看看窗外随口答，不报数字"


def conversation_for(history, actor):
    # The full visible transcript also contains crowd chatter and earlier acts.
    # Keep the player's direct thread distinct from what was merely overheard.
    return [x for x in history if x["发言人"] in ("玩家", actor)]


def actions_for(current, actor):
    s = current.session
    actions = []
    for row in s.records:
        c = row["command"]
        if c["op"] == "choice":
            name = c["name"]
            if name.startswith(("bind_", "early_")) and name.split("_", 1)[1] != actor:
                continue
            actions.append(name)
        elif c["op"] == "report":
            e = c["event"]
            if e["source"] in ("public", "player", "dm:" + actor) or e[
                "type"
            ].startswith("exit_"):
                actions.append(e["type"])
    return actions


def repeated(line, prior):
    def clean(v):
        chars = "".join(c for c in v if c.isalnum()).lower()
        return chars[:1] if len(set(chars)) == 1 else chars

    # One model turn can appear as several separate bubbles. Compare like with like.
    old_lines = [clean(part) for old in prior for part in old.splitlines()]
    return any(
        a == b or (len(a) > 4 and SequenceMatcher(None, a, b).ratio() >= 0.84)
        for part in line.splitlines() if (a := clean(part))
        for b in old_lines if b and (len(a) > 4 or "\n" not in line)
    )


def veiled(session, actor):
    return actor == "提问箱" and session.stage()["act"] != "I"


# 只把此刻的姿势告诉她自己。其他人的画面可能与玩家不同。
ACTIVITY = {
    "desk": "趴在桌上歇着", "desk_phone": "趴在桌上看手机",
    "desk_cup": "趴在桌上捧着杯子", "desk_pen": "趴在桌上拨笔玩",
    "phone": "拿着手机在看", "cup": "端着杯子", "heart": "在比心",
    "writing": "正在动笔写题", "typing": "在敲键盘", "page": "在翻页",
    "reclining": "靠在椅背上歇着", "rising": "正要坐直",
    "rest": "在休息", "pause": "手上没在写字", "still": "停着没动",
    "stretch": "在伸懒腰", "monitor": "在看副屏", "performing": "在做点播的动作",
}


def own_activity(current, actor, channel):
    if actor != "寞寞" or channel != "public" or current.session.state.node in timing.ABSENT:
        return None
    return ACTIVITY.get(current.activity) if isinstance(current.activity, str) else None


def study_fact(text, paper, stopped):
    if stopped:
        text = text.replace("此刻正写到", "停笔前写到")
    return text.replace("{写到}", "第%d套第%d题" % paper)


def visible_now(current, actor, channel):
    """Use the same observations for reading, speaking and checking a reply."""
    codes = world(current.session.seed)
    data = {}
    if current.feed:
        data["公屏最近"] = [dict(x, 内容=hide_solution(x["内容"], *codes)) for x in current.feed]
    view = current.view_now
    if view and view.public_posts and actor in (*rules.RESIDENTS, "寞寞", "提问箱"):
        data["公开匿名问答"] = [
            {"匿名提问": hide_solution(p.q, *codes), "寞寞回复": hide_solution(p.a, *codes)}
            for p in view.public_posts
        ]
    if view and view.timer:
        data["直播计时"] = view.timer
    if view and actor == "小满" and view.study:
        data["你自己的自习进度"] = view.study
    if actor == "寞寞" and channel == "public":
        if doing := own_activity(current, actor, channel):
            data["收到消息时你在做什么"] = doing
            now = time.monotonic()
            previous = [ACTIVITY[key] for at, key in list(current.activities)[:-1] if now - at < 90]
            if previous:
                data["最近动作变化"] = {"此前从早到晚": previous, "刚才": previous[-1], "现在": doing}
        if current.public_moves:
            data["刚才做过的动作"] = [PUBLIC_MOVES[m][0] for m in current.public_moves]
        if current.steam:
            data["杯子"] = "可可还冒着热气。"
        if view and view.games:
            data["刚才和玩家玩的游戏"] = [hide_solution(g, *codes) for g in view.games[-4:]]
    return data


def prepare(
    current,
    actor,
    channel,
    *,
    intent="",
    task="",
    action="",
    evidence=None,
    recollection=None,
    decision="",
    message=None,
    understood=None,
):
    """Everything one speaker may know when answering the latest message."""
    session = current.session
    node = session.state.node
    ctx = context(session, actor, channel, history_limit=0)
    history = history_for(session, actor, channel)
    # On the public feed everyone is reading. What was said in a DM, at the
    # tablemate seat or through the anonymous box is left out of that context.
    shared = [x for x in history if x["频道"] == "public"] if channel == "public" else history
    private = len(shared) < len(history)
    text = message
    if text is None:
        text = (
            history[-1]["内容"] if history and history[-1]["发言人"] == "玩家" else ""
        )
    basis = grounding.plan(session, actor, channel, text, evidence, intent or decision)
    if recollection:
        basis["往事参考"] = knowledge.recollections(session, actor, channel, text)[recollection]
    codes = world(session.seed)
    text = hide_solution(text, *codes)
    prior = [
        r["line"]["text"]
        for r in session.dialogue
        if r["line"].get("actor") == actor
        and r["line"]["channel"] == channel
    ]
    index = next(
        (i for i, x in enumerate(ctx["examples"]) if intent and x["intent"] == intent),
        None,
    )
    example = ctx["examples"][index] if index is not None else None
    reference = None
    if intent == "quote":
        seen = any(
            row["command"].get("event", {}).get("key") == "868:chat"
            and row["command"]["event"]["source"] == channel
            for row in session.records
        )
        if actor == "27" and seen:
            reference = session.script.tables["vod"]["868:chat"]
            task = (
                "对方在问小林的口头禅，请逐字引用已核对过的回放原话，保留原话里的括号。"
            )
        else:
            task = "没有见过可引用的原件，不要编造原话。"
    cast = session.script.tables["cast"]
    system = speech_prompt(
        (ctx["card"] or "你是" + actor + "。")
        + "\n"
        + cast["称呼"]
        + cast.get(actor, "")
        + "\n"
        + SPEAK
    )
    doing = own_activity(current, actor, channel)
    data = dict(
        频道=channel,
        角色=actor,
        收信人="玩家",
        幕=session.stage()["act"],
        节点=node,
        已知=[
            study_fact(ctx["facts"][k], current.paper, doing and current.activity != "writing")
            for k in ctx["knows"]
            if (k != "study" or ASK_STUDY.search(text) or TALK_STUDY.search(text))
            # 外卖这一拍从匿名帖起，最后才说到防盗门。没演完只读当前公屏。
            and not (node == "delivery" and k == "takeout")
        ],
        只能暗示=[ctx["facts"][k] for k in ctx["may_hint"]],
        禁谈=ctx["must_not"],
        对话=conversation_for(shared, actor),
        旁听记录=[
            x
            for x in shared
            if x["发言人"] not in (actor, "玩家")
            and not (current.feed and x["频道"] == "public")
        ],
        玩家自己说过的=current.memory.get(actor if channel == "public" else f"{actor}/{channel}", []),
        判定=decision or intent or "普通交谈",
        可选反应=REACTS,
        动作决定=action,
        此刻=task,
    )
    if channel.startswith("dm:"):
        # 只有这个私聊窗口里的话才算直接对话。公屏按署名分开，不能把别人的话记在玩家头上。
        data["对话"] = [x for x in shared if x["频道"] == channel]
        # “刚才”不把上一幕点的动作也算进来。跨幕的提醒仍单独附上触发它的原话。
        entries = (c["at"] for c in session.checkpoints if session.script.beats[c["node"]].act == data["幕"])
        start = next(entries, len(session.records))
        data["玩家刚才在公屏说过的话"] = [
            hide_solution(row["line"]["text"], *codes) for row in session.dialogue
            if row["at"] > start and row["line"]["channel"] == "public" and not row["line"].get("actor")
        ][-12:]
        system += "\n你在跟玩家私聊。他问自己说过什么，就看他在这儿和公屏上写过的话。要是他在追问你为什么拦他，挑当时那一句说就够了。没见过就说没见过。别把旁人的话算到他头上，也别猜匿名帖是谁写的。"
        if actor == "27" and data["幕"] == "IV":
            system += "\n对照画面时，把对方已经说清的时间和动作记在一起。对方没看到的部分就留着，别换个说法再问一遍。只说自己那边看见的事，别替他补上没看见的经过。"
    if actor in rules.RESIDENTS:
        system += "\n" + RESIDENT
        if channel.startswith("dm:") and not task:
            data["此刻"] = (
                "先看你自己眼前最要紧的事。平常能闲聊，自己正在遇险时别回答无关的闲话，"
                "哪怕对方故意岔开，也只顾眼前怎么脱险。跟处境有关的追问、办法和提醒要听进去。"
                "让他这句话影响你下一句，别把已经说过的求助或疑问照样抛给他。"
            )
        if grounding.PROSPECT.search(text):
            system += "\n他问的是尚未发生的事。别预测，拿不准就直说。可以只说你自己的顾虑，不替他做决定。"
    else:
        data["本局行为"] = actions_for(current, actor)
    if veiled(session, actor):
        system += "\n" + BOX
    if actor == "夜航":
        system += "\n你话少。真到了要紧的时候，也得让人听明白你说的是谁，出了什么事。"
    system += "\n只在对方问起那段往事时回忆。换话题就放下，不主动重提或编造身世。"
    if recollection:
        system += "\n只从本轮依据里的往事参考挑一个细节来答。别另编一段经历，别把别人做的事说成自己做的。说到他问的那件事就好。别故弄玄虚或感慨，extra 和 memory 留空。"
        if actor in ("夜航", "27"):
            system += "挑你记得最清楚的那件事说，别的先放下。"
    meaning = session.script.tables["speech_decisions"]
    if basis:
        data["本轮依据"] = basis
        system += "\n以本轮依据为准。玩家可能说反了，不能附和。"
        if "经历" in basis:
            system += basis["经历"]
    data.update(visible_now(current, actor, channel))
    if "主播公屏原话" in basis and "公屏最近" in data:
        data["公屏最近"] = [x for x in data["公屏最近"] if x["发言人"] != "寞寞"]
    if private:
        data["私下"] = "你跟他私下也说过话。那些话公屏上的人看不到，你在公屏不提、不暗示，也不否认有过。"
    if current.dates and actor in ("寞寞", "提问箱"):
        data["哪天是几号"] = {f"第{n}天": d for n, d in current.dates.items()}
    if current.dark is not None:
        data["现在"] = daypart(current.dark)
    data["玩家这句是什么"] = understood or dict(
        意图=meaning.get(decision or intent, decision or intent or "交谈")
    )
    if anchor := data["玩家这句是什么"].get("这句接的是"):
        anchor["原话"] = hide_solution(anchor["原话"], *codes)
    data["判定"] = meaning.get(decision, data["判定"])
    data.update(rules.speech_context(session, actor, channel))
    if "你来提醒他的缘由" in data:
        data["你来提醒他的缘由"] = hide_solution(data["你来提醒他的缘由"], *codes)
    if node == "negotiate" and channel == "dm:" + actor and actor not in session.state.bound and (
        want := session.script.tables["wish"].get(actor)
    ):
        data["你想办成的事"] = want
    if done := current.did(actor, channel):
        data["你今晚主动做过的事"] = done
    if (actor == "夜航" and "你心里过不去的" in data and actor not in session.state.bound
            and re.search("笔仙|请.{0,4}来|送.{0,5}走|旧笔|那支笔|原主|原来的主人|还笔", text or "")):
        # 他知道怎么送走她，但不肯说。玩家自己说中哪一点，这一点才到他手里，他就没法抢着说
        data["你心里过不去的"] += "".join(
            fact for said, fact in session.script.tables["夜航认账"].items() if re.search(said, text or "")
        )
    if "那个游客" in data and current.visitor:
        data["那个游客"] = f"他的名字是{current.visitor}。" + data["那个游客"]
    if actor in rules.RESIDENTS:
        # Classification IDs and unlock conditions are for the engine alone.
        data.pop("判定")
        if data["玩家这句是什么"].get("意图") in (decision, intent):
            data["玩家这句是什么"] = {k: v for k, v in data["玩家这句是什么"].items() if k != "意图"}
    if reference:
        data["原文引用"] = reference
    if actor in current.signals:
        data["约定口令"] = current.signals[actor]
    if session.script.actors[actor].private:
        data["本人状态"] = dict(
            已经立约=actor in session.state.bound,
            收到口令=actor in current.called,
            已退网=actor in current.exited,
            关系=ctx["tier"],
        )
    if example:
        data["要表达的意思"] = example["text"]
    key = evidence.get("key") if evidence else None
    if evidence:
        data["证据原文"] = evidence
    if key in session.state.qa:
        data["原话是谁说的"] = "寞寞答别人的话。原话里的“我”是寞寞，“你”是她当时在回答的人。"
    if key in session.script.tables["subjects"]:
        data["证据含义"] = session.script.tables["subjects"][key]
    if prior:
        data["你此前最后说过"] = prior[-1]
    data["新消息"] = text
    data["写法"] = WRITE
    return dict(
        system=system, data=data, ctx=ctx, text=text, prior=prior, example=example,
        index=index, reference=reference, key=key, task=task,
    )


async def understand(current, actor, channel, text, rules_prompt, material, hints, effort):
    """Classify the player's line and answer it as the speaker in one call.

    The speaker's prompt stays first and byte-stable so the gateway can reuse its
    prefix; the reading rules, options and hints travel with the turn. The
    classification goes back to Monet; the answer waits in current.draft for the
    speak() of this turn. An empty line means the speaker lets this one pass.
    """
    p = prepare(current, actor, channel, message=text)
    data = dict(p["data"])
    for k, v in material.items():
        if k not in ("玩家的话", "最近对话", "发送者", "接收者", "频道", "当前场景"):
            data.setdefault(k, v)
    data["判断规则"] = rules_prompt
    if hints:
        data["补充判断"] = hints
    for k in ("判定", "玩家这句是什么", "新消息", "写法"):
        data.pop(k, None)
    data["玩家的话"] = p["text"]
    guide = BOX_UNDERSTAND if veiled(current.session, actor) else UNDERSTAND
    out = await ask(p["system"] + "\n\n" + guide, data, 14, speech=True, effort=effort)
    line = out.get("line")
    who = out.get("who", actor) if "谁接" in data else actor
    if who != actor:
        line = ""
    current.draft = dict(
        actor=actor,
        channel=channel,
        text=text,
        who=who,
        out=dict(
            line=tidy(line, actor) if isinstance(line, str) else None,
            react=out.get("react", "none"),
            memory=out.get("memory", ""),
            extra="",
        ),
    )
    return {k: v for k, v in out.items() if k not in ("line", "react", "memory", "extra", "who", "asks", "next", "real")}


def pass_on(current, actor, channel, text):
    """The speaker lets contentless chatter go by without a call."""
    current.draft = dict(
        actor=actor, channel=channel, text=text,
        out=dict(line="", react="none", memory="", extra=""),
    )


SPACE = re.compile(r"(?<=[\u4e00-\u9fa5]) +(?=[\u4e00-\u9fa5])")
STOPS = ("。", "！", "？", "!", "?", "…", "~", "～", ".")


def breaks(line, keep):
    """A line may hold two or three chat messages separated by newlines. Keep them
    apart where the page shows each as its own message (public feed, DMs);
    elsewhere join them back into one sentence."""
    parts = [x.strip() for x in line.split("\n") if x.strip()]
    if keep:
        return "\n".join(parts)
    out = ""
    for x in parts:
        out += ("" if not out or out.endswith(STOPS) else "，") + x
    return out


def lines(line):
    """The messages one spoken line is shown as."""
    return [x for x in line.split("\n") if x] if line else []


def unbracket(line):
    """Stage directions and markup are dropped, an aside keeps its words."""
    def inner(m):
        words = m[1].strip()
        if words == "小声":
            return m[0]
        return "，" + words if len(core(words)) > 4 else ""

    line = re.sub(r"【|】|\*\*|```", "", line)
    bare = re.sub(r"[（(]([^（()）]*)[)）]", inner, line)
    bare = re.sub(r"[（(](?!小声[)）])|(?<![（(]小声)[)）]", "", bare)
    bare = re.sub(r"(?<=[，。！？!?…~])，", "", bare).strip().lstrip("，")
    return bare or re.sub(r"[（()）]", "", line).strip()


def tidy(line, actor):
    """Typing habits, not content. 夜航 uses short messages without punctuation,
    芝士焗饭 types half-width ? and ..., 小满 full-width ？, nobody spaces between Chinese characters."""
    line = unbracket(line.strip())
    if actor == "夜航":
        # Keep the consequence of a conditional, and check every clause before display.
        parts = [x for x in re.split(r"[，。？！、；：,.?!;:\s…~～]+", line) if x]
        return "\n".join(parts)
    if actor == "芝士焗饭":
        line = re.sub(r"…+|。。。+", "...", line).replace("？", "?")
        line = re.sub(r"\.{3,}[。.，,]*", "...", line)
    if actor == "小满":
        line = line.replace("?", "？")
    if actor == "阿柚":
        return line
    return SPACE.sub("，", line)


PROMISE = re.compile(
    r"我(?:就|会|马上|立刻|肯定|一定)(?:断|退|关网页)|说定了|一言为定"
    r"|(?<!不)(?<!不能)(?<!不会)(?<!不敢)(?<!没)(?<!没法)(?<!没办法)(?<!没有)(?:答应你|我答应)"
)


def promises(line):
    """He agreed to leave. 「好，我记住了，但现在还不能答应你」 is a refusal."""
    if PROMISE.search(line):
        return True
    return bool(
        re.search(r"^(?:好[啊的吧]?|行|可以|没问题)(?:[，。！\s]|$)", line)
        and not re.search("不|没|别|先|再|但|可是|除非|等", line)
    )


def shouts_along(line):
    """He offers to call out on the public feed with the player. Nobody does."""
    return bool(SHOUT.search(line)) and not NO_SHOUT.search(line)


REVIEW = (DATA / "fact_review.md").read_text()


async def review(data, line, timeout):
    # Visible records give the wording and attribution, never proof of what happened off screen.
    material = {k: data[k] for k in (
        "最近动作变化", "直播计时", "你自己的自习进度", "刚才做过的动作", "杯子", "刚才和玩家玩的游戏",
        "你跟他对过的画面", "公屏最近", "公开匿名问答", "玩家刚说的", "人物底细", "收到消息时你在做什么",
        "玩家刚才在公屏说过的话", "你来提醒他的缘由", "你和小满", "谁能截图", "你存的图", "小满在公屏打过的字", "小满自己留着的截图",
        "角色", "频道", "那个游客", "你管理的回放", "回放列表", "本轮依据", "本人状态", "视角", "本人见闻", "约定口令", "证据原文",
        "原话是谁说的", "证据含义", "聊天方式", "要表达的意思", "此刻", "掉笔那会儿", "今晚的事", "原文引用",
        "你心里过不去的", "今晚人人看见的", "椅子空着那几分钟你的画面", "今晚的实话",
        "你在回放底下留过的评论", "小林走的那晚", "你号上那句话", "旧笔的事", "身份", "你今晚主动做过的事", "你想办成的事",
    ) if k in data}
    prompt = REVIEW
    if goals := data.get("本轮要传达"):
        material["本轮要传达"] = goals
        prompt += "\n这一轮另核对说话人是否把关键消息和请求传到了。漏了会让对方无从回应的事情，指出漏了哪件。允许概括、合并和换口气。"
    result = await ask(prompt, dict(material, 待发台词=line), timeout)
    issue = result["issue"]
    if not isinstance(issue, str):
        raise ValueError("invalid fact review")
    return issue.strip()


async def speak(
    current,
    actor,
    channel,
    *,
    intent="",
    task="",
    action="",
    name="",
    record=True,
    evidence=None,
    recollection=None,
    decision="",
    message=None,
    understood=None,
    split=False,
    fallback="",
    goals=(),
    peer="",
):
    """fallback: signed wording to say when no checked line is available.
    split: the caller shows each line of the answer as its own message."""
    session = current.session
    node = session.state.node
    keep = split and (channel == "public" or channel.startswith("dm:"))
    if goals:
        task = "先接他刚说的话。把本轮要传达的事按你自己的口气说清，尤其是你想让他做什么。可以分几条发。"
        if channel in session.script.beats[node].required.get(actor, ()):
            fallback = breaks("\n".join(goals), keep)
    if actor == "寞寞" and channel == "public" and node in timing.ABSENT:
        current.draft = None  # 她人在门外，公屏上一个字不打
        return dict(line="", react="none", action=action, memory="", silent=True)
    if peer:
        p = prepare_peer(current, actor, peer, message)
    else:
        p = prepare(
            current, actor, channel, intent=intent, task=task, action=action,
            evidence=evidence, recollection=recollection, decision=decision, message=message, understood=understood,
        )
    system, data, ctx, text, prior = p["system"], p["data"], p["ctx"], p["text"], p["prior"]
    example, reference, key, task = p["example"], p["reference"], p["key"], p["task"]
    if goals:
        data["本轮要传达"] = list(goals)
    if channel == "qbox" and example:
        fallback = fallback or example["text"]  # 线索问到了就一定有回话：改写不成就念原句
    memory_key = actor if channel == "public" else f"{actor}/{channel}"
    basis = data.get("本轮依据", {})
    if intent in timing.TRIAL_EVENTS:
        fallback = knowledge.replay_reply(session, actor, "0")
    if not fallback and "找回放" in basis and not evidence and decision == "chat":
        fallback = knowledge.replay_reply(session, actor, basis["场次"])
    # Direct quotes and established biography can have a literal answer.
    # Do not let a draft, rewrite or critic paraphrase a signed source.
    if basis.get("确定答复") and not action and not example and not intent and (
        decision == "chat" or (key and ":" in key)
    ):
        line = basis["确定答复"]
        if not acceptable(line, session):
            raise ValueError("invalid literal reply")
        if record:
            display(session, ctx, line)
        return dict(line=line, react="none", action="", memory="")
    draft = None if peer else current.draft
    if (
        draft
        and (draft["actor"], draft["channel"]) == (actor, channel)
        and draft["text"] == (message if message is not None else text)
        and not task
        and not example
        and not reference
        and not evidence
        and not (basis.keys() - {"你已核实", "还笔"})
    ):
        current.draft = None
        draft = dict(draft["out"], action=action)
        if draft["line"] == "":
            return dict(line="", react="none", action=action, memory="", silent=True)
    else:
        draft = None
    reason = "未生成"
    spare = None

    def deliver(line, react, memory, reviewed=False):
        if actor != "寞寞" or node in session.script.tables["no_reaction"]:
            react = "none"
        if record:
            index, facts = p["index"], example["facts"] if example else []
            if index is None and (index := owned_up(actor, channel, ctx, text, line)) is not None:
                facts = ctx["examples"][index]["facts"]
            display(session, ctx, line, index, facts)
            if memory and not evidence and not reviewed:
                current.memory[memory_key] = (current.memory.get(memory_key, []) + [memory])[-5:]
        return dict(line=line, react=react, action=action, memory=memory)

    deadline = asyncio.get_running_loop().time() + (26 if basis or evidence else 20)
    for attempt in range(3):
        try:
            if draft:
                out, draft = draft, None
            else:
                out = await ask(
                    system, data, min(12, deadline - asyncio.get_running_loop().time()), speech=True
                )
            if peer and out.get("line") == "":
                return dict(line="", react="none", action="", memory="", silent=True)
            # Keep optional story material separate from the player's answer.
            extra = out.get("extra")
            if (
                (task or example)
                and extra
                and out.get("line")
                and not repeated(extra, prior)
                and not any(extra.strip() in old for old in prior)
            ):
                reply = out["line"].strip()
                separator = "\n" if keep else "" if reply.endswith(STOPS) else "。"
                out["line"] = reply + separator + extra.strip()
            if isinstance(out.get("line"), str):
                out["line"] = breaks(tidy(out["line"], actor), keep)
            line = out["line"].strip()
            react = out.get("react") if out.get("react") in REACTS else "none"
            memory = out.get("memory")
            if not isinstance(memory, str) or not acceptable(memory, session):
                memory = ""
            # Facts, promises and other people's secrets: these lines are never sent.
            issue = unusable(line, session, asked=text)
            if not issue and peer:
                issue = peer_issue(current, actor, text, line)
            if not issue and decision == "no_proof" and promises(line):
                issue = "你们没有约好，收到暗号后你未必会退网。别让他误以为你已经答应了。"
            if not issue and channel.startswith("dm:") and session.stage()["act"] == "IV" and not decision.startswith("bind") and (
                actor not in session.state.bound and PLEA.search(text)
            ) and (promises(line) or re.match("(?:我)?帮(?:你)?(?:[，。！\\s]|$)", line)) and not re.search("但|可|先|得|不过|除非", line):
                issue = "你还没答应他。你可以有顾虑，也可以不愿细说。"
            if not issue and actor in rules.RESIDENTS and session.stage()["act"] == "IV" and shouts_along(line):
                issue = "寞寞看得见公屏，你不敢跟着他喊。"
            if not issue and decision == "hesitate" and re.search(r"(?<![没不])(?:断网|关|退|断)了", line):
                issue = "你没敢退，现在还在线。不能说自己已经断网。"
            if not issue and channel == "public":
                issue = private_issue(current, actor, line, text)
            if not issue and reference and reference not in line:
                issue = "请完整引用原话，不要改写。"
            if not issue and (
                intent == "quote"
                and not reference
                and session.script.tables["vod"]["868:chat"] in line
            ):
                issue = "你没见过这条原文，不要替他引用。"
            if not issue and channel == "qbox" and example:
                must = session.script.tables["must_say"].get(example.get("qa") or "")
                if must and must not in line and not any(must in old for old in prior):
                    issue = f"这句要紧的话没说出来：{example['text']}。换个说法可以，但要留着“{must}”。"
            if not issue:
                issue = grounding.conflict(actor, basis, line)
            if not issue and intent in timing.TRIAL_EVENTS and (
                not re.search(r"试播|还有一场|另有一场|第[零0]天|开播前|正式开播以前", line)
                or re.search(r"没试播|没(?:有)?(?:别的|其他|试播)|只有这三场|不让你看|你看不了", line)
            ):
                issue = "他问漏了哪场，要让他知道还有一次试播。"
            if not issue and actor in rules.RESIDENTS and session.stage()["act"] == "IV":
                issue = stray_pen(line)
            if not issue and actor in ("寞寞", "提问箱") and session.stage()["act"] in ("IV", "V"):
                issue = pen_claim(line, text) or seat_claim(line, text)
            if issue:
                reason = "validation"
                data["重写"] = dict(上次=line, 原因=issue)
                continue
            # Everything else is taste. Ask once for a better line, then say this one.
            style = (
                ("他在跟你说话，直接叫他你。" if peer == "芝士焗饭" and "芝士焗饭" in line else "")
                or invalid_line(actor, line, text, action, recollection=recollection)
                or context_issue(line, key, intent)
                or speaker_issue(actor, channel, text, line)
                or (public_issue(current, actor, line) if channel == "public" else "")
                or ("和你之前的发言太接近，换一个具体角度。" if repeated(line, prior) else "")
                or (grounding.direction_issue(line) if actor in rules.RESIDENTS else "")
            )
            if not style and echoed_answer(basis, text, line):
                style = "他已经把那句话读给你听了，想听的是你怎么想。把你自己的那部分留下就好。"
            if not style and channel == "qbox" and (old := said_before(line, prior)):
                style = f"「{old}」你在提问箱已经回过，别再说一遍；只答这次新问的，没新的就短短确认一句。"
            if not style and actor in rules.RESIDENTS and channel.startswith("dm:") and (
                old := said_before(line, prior, 10)
            ):
                style = f"「{old}」你跟他说过了，别再发一遍；只答他这次说的，没新的就短短应一句。"
            if not style and (line == task or any(x["text"] in (line, extra) for x in ctx["examples"])):
                style = "不能照搬给定要点，请用你自己的话。"
            if not style and recollection and "你们" in line:
                style = "对方没参与那段往事。用自己的口吻转述，别跟着他说“你们”。"
            if not style and recollection and (
                len(line) > (32 if actor in ("夜航", "27") else 55) or line.count("\n") > 1
            ):
                style = "选一件跟他的问题最有关系的事，前因后果讲明白就够了。"
            if style and spare is None:
                spare = (line, react, memory)
                data["重写"] = dict(上次=line, 原因=style)
                continue
            reviewed = bool(goals) or grounding.needs_review(data, line)
            if reviewed:
                try:
                    check = dict(data, 人物底细=ctx["card"])
                    if not peer:
                        check["玩家刚说的"] = text
                    issue = await review(check, line, deadline - asyncio.get_running_loop().time())
                except Exception as exc:
                    log.warning("fact review unavailable actor=%s error=%s", actor, type(exc).__name__)
                    if fallback:
                        return deliver(fallback, react, "")
            if issue:
                reason = "validation"
                data["重写"] = dict(上次=line, 原因=issue)
                continue
            return deliver(line, react, memory, reviewed)
        except Exception as exc:
            reason = type(exc).__name__
            data["重写"] = dict(原因="上次返回无法使用，按格式重新作答。")
            log.warning("speech failed actor=%s node=%s error=%s", actor, node, reason)
            if asyncio.get_running_loop().time() >= deadline:
                break
    if fallback:
        return deliver(fallback, "none", "")
    # A line the fact check never saw stays unsent once that check has refused its rewrites.
    if spare and not (reason == "validation" and grounding.needs_review(data, spare[0])):
        return deliver(*spare)
    # 私聊里不能让玩家的话石沉大海：审核都没过，也应他一声。他在求人答应时，光一个“嗯”会被当成答应了。
    if reason == "validation" and channel.startswith("dm:") and (
        nod := session.script.tables["not_yet" if (
            session.stage()["act"] == "IV" and actor not in session.state.bound and PLEA.search(text)
        ) else "nods"].get(actor)
    ):
        return deliver(nod, "none", "")
    return dict(
        line="", react="none", action=action, memory="", silent=True, failure=reason
    )


TICK = (DATA / "tick.md").read_text()
# 夜航 and 27 almost never start talking on the public feed; 芝士焗饭 and 小满 sometimes do.
PEER = (DATA / "peer.md").read_text()
TICK_SECONDS = 12


PUBLIC_MOVES = {
    "sip": ("喝可可", r"(?:刚才?|刚刚|才|已经|又|我)(?:还|又|就|才|都)?(?:喝|抿|尝)(?:了|过|完)|^(?:喝|抿)了[一两几]口"),
    "stretch": ("伸懒腰", r"(?:刚|我|又).{0,3}伸了.{0,2}懒腰"),
    "rub_eyes": ("揉眼睛", r"(?:刚|我|又).{0,3}揉了.{0,3}眼"),
    "finger_heart": ("比心", r"(?:刚|我|又).{0,3}比[了过].{0,3}心"),
}


def peer_issue(current, actor, text, line):
    if actor == "寞寞":
        if getattr(current, "steam", False) and re.search("可可|杯子", text) and re.search(
            r"(?<!没)(?<!不)(?:凉了|凉透|冷了|没热气|不冒热气)", line
        ):
            return "你杯里的可可还冒着热气。"
        for move, (what, pattern) in PUBLIC_MOVES.items():
            if move not in getattr(current, "public_moves", ()) and re.search(pattern, line):
                return f"这会儿你没{what}。只答对方问的事。"
    if current.session.state.node in ("rest", "visitor") and re.search(r"第.{1,3}[题套]|[做写]到.{1,4}题", line):
        return "休息铃响了，大家把卷子搁下了。"
    return ""


def prepare_peer(current, actor, peer, message):
    """Keep the player's turn, evidence, private memories and proposed deals out of small talk."""
    session = current.session
    ctx = context(session, actor, "public", history_limit=0)
    cast = session.script.tables["cast"]
    system = speech_prompt(f"你是{actor}。{cast['称呼']}{cast[actor]}\n{PEER}")
    codes = world(session.seed)
    visible = visible_now(current, actor, "public")
    public = visible.get("公屏最近", [])
    prior = [x["内容"] for x in public if x["发言人"] == actor]
    data = dict(
        频道="public", 幕=session.stage()["act"], 角色=actor, 收信人=peer,
        新消息=hide_solution(message, *codes),
        此刻=at_desk(session), 可选反应=REACTS if actor == "寞寞" else ["none"],
    )
    data.update(rules.chat_context(session, actor, "public"))
    data.update(visible)
    return dict(system=system, data=data, ctx=ctx, text=message, prior=prior,
                example=None, reference=None, key=None, task="", index=None)


def at_desk(session):
    return {
        "heart_plea": "都在埋头自习。",
        "visitor": "休息铃响过了，大家还在歇着。",
        "archive": "大家又坐下来写题了。",
        "rest": "寞寞说不想学了，大家都在休息。",
        "negotiate": "寞寞又坐回来了。公屏上说什么，她都看得见。大家话少了。",
    }.get(session.state.node)


async def volunteer(current, alive, rows):
    """Only a fresh public remark can start an exchange. The player's own turn has its own speaker."""
    s = current.session
    scene = at_desk(s)
    if not scene or not rows or s.state.away or current.held_at is not None:
        return None
    row = rows[-1]
    if not row.get("new") or row.get("self") or row.get("ago", 0) > 12:
        return None
    last = heard([row])
    if not last:
        return None
    peer, text = last[0]["发言人"], last[0]["内容"]
    if peer not in alive:
        return None
    who = [a for a in alive if a != peer and a not in s.state.broken
           and not (a == "27" and s.stage()["act"] in ("III", "IV"))]
    if not who:
        return None
    try:
        out = await ask(TICK, dict(此刻=scene, 公屏最近=heard(rows), 可以接话的人=who), TICK_SECONDS)
    except TimeoutError:
        log.warning("volunteer timed out node=%s seconds=%s", s.state.node, TICK_SECONDS)
        return None
    except Exception as exc:
        log.warning("volunteer failed node=%s error=%s", s.state.node, type(exc).__name__)
        return None
    actor = out.get("who")
    if actor not in who or out.get("reply_to") != text:
        return None
    if out.get("how") == "拍一拍" and s.stage()["act"] in ("I", "II"):
        return dict(name=actor, pat=peer)
    if actor == "27":
        return dict(name=actor, text="。") if s.stage()["act"] in ("I", "II") else None
    current.feed = heard(rows)
    result = await speak(current, actor, "public", message=text, peer=peer, record=False)
    if not result["line"]:
        return None
    line = dict(name=actor, text=result["line"])
    if actor == "寞寞":
        line["react"] = result["react"]
    return line
