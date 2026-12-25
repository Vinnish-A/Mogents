"""Translate references into a short-lived, speaker-scoped Monet plan."""

import re
import unicodedata

from .monet_contract import knowledge

DAY = re.compile(
    r"(?<!\d)(412|655|868|四百一十二|六百五十五|八百六十八)(?!\d)|第\s*([0零])\s*天|试播"
)
CLOCK = re.compile(r"(?<![\d:])(?:\d{1,2}:)?[0-5]?\d:[0-5]\d(?![\d:])")
PEN = re.compile(
    "旧笔|圆珠笔|那支笔|笔.{0,12}(?:谁|原主播|水|还你)|(?:归|留下|原主播|还给).{0,8}笔"
)
PACT = re.compile("退网|断网|拔网线|暗号|约好|约定|关网页|说好|信号")
PROSPECT = re.compile(
    r"接下来|下一步|先查|去调查|调查谁|后面会|才能安全|能保证|怎么通关|还缺什么|会去哪|会来找"
)
PRIVATE = re.compile(r"私信|私聊|删掉|被删|314|三一四|三幺四")
CLAIM = re.compile(
    r"回放|录像|那晚|公屏|弹幕|评论|原主播|还没来|没说过|没发过|我就退|我就断|答应过|没还笔|还给我"
)
NUMBERS = {"四百一十二": "412", "六百五十五": "655", "八百六十八": "868", "零": "0"}


def requires_plan(channel, text):
    if not (channel.startswith("dm:") or channel == "qbox"):
        return False
    return any(p.search(text) for p in (DAY, PEN, PACT, PRIVATE, CLAIM))


def reference(text):
    text = unicodedata.normalize("NFKC", text)
    m = DAY.search(text)
    if not m:
        return "", None
    day = m[1] or m[2] or "0"
    stamp = CLOCK.search(text, m.end()) or CLOCK.search(text, 0, m.start())
    return NUMBERS.get(day, day), knowledge.seconds(stamp[0]) if stamp else None


def plan(session, actor, channel, text, evidence, decision):
    key = (evidence or {}).get("key", "")
    day, at = reference(text)
    if ":" in key:
        source = key.split(":")[0]
        if day != source:
            day, at = source, None
    kind = ""
    if re.search(
        r"你.{0,6}(?:评论|留言)|(?:评论|留言).{0,5}你.{0,3}(?:留|写|发|打)", text
    ):
        kind = "评论"
    elif re.search(
        r"你.{0,6}(?:弹幕|喊|发的|说过|说了)|弹幕.{0,5}你.{0,3}(?:发|打|写)", text
    ):
        kind = "弹幕"
    return knowledge.plan(
        session,
        actor,
        channel,
        day=day,
        at=at,
        attendance=bool(
            re.search(
                r"你.{0,5}(?:还没来|还没进|哪天来|就在了吗|来没来|已经在这)", text
            )
        ),
        key=key,
        pen=decision == "old_pen" or bool(PEN.search(text)),
        pact=decision in ("no_proof", "bind", "bound", "pact")
        or bool(PACT.search(text)),
        public="公屏" in text or "弹幕" in text or "她说" in text,
        deleted=bool(PRIVATE.search(text)),
        text=text,
        kind=kind,
    )


def conflict(actor, facts, line):
    """Hard contradictions reject even if a reviewer would accept the text."""
    if actor in ("提问箱", "寞寞") and re.search(
        r"(?:不(?:是|归|属[于於]?)|跟|和)原主播(?:的|无关|没关系)|原主播.{0,5}(?:没用过|没有这支笔)",
        line,
    ):
        return "不能排除原主播。只谈自己与笔的关系。"
    if actor == "提问箱" and re.search(
        r"一个人.{0,3}(?:就|也|都)?(?:够|行|可以|成|能送)|(?<!用)(?:不用|用不着|不需要).{0,2}(?:两|俩|别)", line
    ):
        return "一个人送不走你，提问箱里不能说假话。反问他身边还有谁肯陪他来，或者激他自己来试。"
    if actor == "小满" and re.search(
        r"(?:我|那时|那会儿|天)[^，。！？小林]{0,6}(?:没来|没进来|没在这|还不在|没来过)",
        line,
    ):
        if "经历" in facts:
            return facts["经历"]
    if (
        "回放" in facts
        and "也能去看" in facts["回放"]
        and "私信" not in facts
        and re.search("核不了|核实不了|没法核|没法看|看不了回放", line)
    ):
        return "那场回放现在就翻得到，是否亲历是另一回事。"
    if facts.get("主播公屏原话") and re.search("只说了|只发了|就说了句|只打了", line):
        return "按主播公屏原话回应，不能凭局部记录断言她只说过一句话。"
    if "截图" in facts and re.search(
        r"我.{0,5}(?:发|传|截).{0,4}(?:图|张)|截图.{0,4}发给你", line
    ):
        return facts["截图"]
    if "约定" in facts:
        if "分工" in facts and re.search(
            r"你(?:一旦|先|就|要是|如果)?(?:退了以后|退网后|断了网|断网以后|拔了网线)",
            line,
        ):
            return "对方在问你退网的风险。退出的人是你，玩家留在直播间发信号。"
        if "尚未" in facts["约定"] and re.search(
            r"我(?:就|会|马上|立刻|一定)(?:断|退|拔|关掉?网页)|说定了|答应你了|(?:之前|刚才)说的.{0,3}算数", line
        ):
            return facts["约定"]
        if "已经" in facts["约定"] and re.search(
            r"没(?:有)?(?:跟你)?(?:说好|约过|答应)|没定过暗号", line
        ):
            return facts["约定"]
    if (
        "还笔" in facts
        and "已经" in facts["还笔"]
        and re.search(r"没还|还以为.{0,10}还给我", line)
    ):
        return facts["还笔"]
    return ""


def needs_review(data, line):
    facts = data.get("本轮依据", {})
    if PROSPECT.search(data.get("新消息", "")) and "本人状态" in data:
        return True
    if facts.keys() - {"你已核实", "还笔", "截图"} or data.get("证据原文"):
        return True
    return any(p.search(line) for p in (PEN, PACT, CLAIM, DAY)) or (
        "还笔" in facts and "笔" in line
    )


def direction_issue(line):
    """Residents may ask for a source or set a boundary, not prescribe a route."""
    if re.search(
        r"她找的是|她只(?:会)?找|她(?:下一个|接下来)(?:肯定|一定|会|就)|(?:就|保证)(?:安全了|不会出事|没危险)",
        line,
    ):
        return "你不知道她会找谁。只能说你自己怎么想、怎么做，不能保证别人安全。"
    if re.search(
        r"(?<!我)(?:你|先|快|再|得|要|可以|记得)(?:先|再|还得|不妨|要不要|赶紧)?去(?:查|翻|搜|问|找|看).{0,12}(?:回放|提问箱|第.{1,4}天|旧笔|门牌|密码)"
        r"|(?:^|[，。！？\n])(?:去|快|先|再)?(?:翻翻|查查|去看|去翻|去查|去问).{0,6}(?:回放|提问箱|第.{1,4}天)"
        r"|(?:先|再|去|得|要|就)(?:陪她|跟她).{0,4}玩一局"
        r"|(?<!我)(?:你|去|先|再|就)(?:去)?提问箱问|(?:你还差|还差|再攒).{0,4}(?:分|条证据)"
        r"|(?:解锁|通关|正确路线|真门房号|触发结局)",
        line,
    ):
        return "只说自己的见闻或担心，不替对方规划调查或透露规则。"
    return ""
