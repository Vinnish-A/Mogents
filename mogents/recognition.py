"""Conservative channel-specific matches. All consequences live in Monet."""

import re

QUESTIONS = {
    "old_pen": r"(?:旧笔|[那这][支只根]笔|掉下来的笔).*(?:谁|你的吗|原来|写得|出水|能写|写不出)|笔是你(?:自己)?的[吗么]",
    "inside": r"怎么进(去|楼|来)|拿到.{0,6}笔.{0,8}(进|门)|能进.{0,3}楼",
    "alone": r"一个人.{0,8}(送|可以|行吗)|几个人.{0,4}送",
    "xiaolin": r"小林.{0,6}(还在|在线|去哪|怎么样|有人陪|活着)",
    "calendar": r"小满.{0,8}(哪年|今年|考研|考试|考了几年)",
    "missing": r"(失踪|不见|消失).{0,8}(人|账号)|他们.{0,6}(不在|去哪|死了)",
    "forgive": r"原谅|还生.{0,2}气",
    "real": r"是真人吗|真的是人吗",
    "visitor_gone": r"(刚才|刚刚).{0,5}(那人|那个人).{0,4}(走了|去哪)",
    "delivery": r"外卖.{0,5}(到了|来了吗|到哪)",
}


def unique(text, patterns, allowed):
    found = [
        k
        for k, pattern in patterns.items()
        if k in allowed and re.search(pattern, text)
    ]
    return found[0] if len(found) == 1 else ""


def question_event(text, events):
    if re.search("名次|排行|第几名|排第|陪伴榜|亲密度|哪天考试|不想看|不要找", text):
        return ""
    if not re.search(
        "回放|录像|录相|最后那场|那场直播|那天|那期|那晚|哪天|哪一天|哪场|跳过|找不到|藏|隐藏|没公开|缺了|不见|失踪|怎么没|视频",
        text,
    ):
        return ""
    return unique(
        text,
        {
            "ask_868": r"第?868(?:那?天|那期|那晚)|小林.{0,8}(走|回放|最后那场|不来|哪天|失踪)",
            "ask_655": r"第?655(?:那?天|那期|那晚)|阿柚.{0,8}(走|回放|最后那场|不来|哪天|失踪)",
            "ask_412": r"第?412(?:那?天|那期|那晚)|橘子汽水.{0,8}(走|回放|最后那场|不来|哪天|失踪)",
            "ask_hidden": r"还有.{0,7}(藏|隐藏|没公开|别的回放|其他回放)|有没有.{0,5}(被藏|隐藏).{0,4}(视频|回放)",
            "ask_hidden_late": r"还有.{0,7}(藏|隐藏|没公开|别的回放|其他回放)|有没有.{0,5}(被藏|隐藏).{0,4}(视频|回放)",
        },
        events,
    )


def tablemate_choice(text):
    """Only an explicit personal commitment can sign. Keep irony and quotes out."""
    answer = text.strip().rstrip("！!。")
    if re.fullmatch(
        r"(?:(?:嗯+|好(?:的|吧|啊)?)[，, ]*)?"
        r"(?:我?愿意(?:一直陪你|留下来|做你的同桌)?|我(?:答应你|留下来|一直陪你))[呀啊]?",
        answer,
    ):
        return "accept"
    if re.fullmatch(
        r"(?:哈{2,}[，, ]*|(?:对不起|不)[，, ]+)?我?(?:真的|还是)?"
        r"(?:不|不愿意|不(?:想|要)(?:一直)?(?:留下来|留在这里|当你的同桌)|不答应|拒绝|要走|不留(?:下)?)"
        r"[呀啊啦了]?(?:[，, ]*哈{2,})?",
        answer,
    ):
        return "refuse"
    if re.fullmatch(r"(?:(?:让)?我再?想想|等一下|以后再说|我不知道)[吧呀]?", answer):
        return "evade"
    return ""


def choice_for(text, channel, choices):
    if channel == "tablemate":
        choice = tablemate_choice(text)
        return choice if choice in choices else ""
    if channel == "public" and text == "救我" and "signal" in choices:
        return "signal"
    if channel == "dm:27":
        # Look for the player's own observation, not a question about 27's screen.
        if (
            "honest" in choices
            and re.search(r"我这边|我看到的|我这儿|我的画面", text)
            and re.search(
                r"没(?:有)?(?:喝|碰|动)(?:过)?(?:水|杯子)|杯子.{0,10}(?:满的|热气|没动)|窗帘.{0,8}(?:没动|一动不动)|(?:看到的|画面).{0,8}不一样",
                text,
            )
            and not re.search(
                r"假如|如果|是不是|没看清|没注意|看不清|你说我|听说|[“「]", text
            )
        ):
            return "honest"
        return unique(
            text,
            {
                "honest": r"我这边.{0,5}(没喝|没看见|一直在写|不一样)|我看到的.{0,3}不一样",
                "gray": r"是你那边卡了吧",
                "report_shadow": r"(椅子?|椅背|身)后.{0,8}(人影|影子|有人)",
                "comfort": r"眼花了|看错了|别多想",
            },
            choices,
        )
    if channel != "public" or re.search(r"不考|没考|不是|不想|你|她|他|吗|[?？]", text):
        return ""
    return unique(
        text,
        {
            "exam": r"考研|考硕士|研究生考试",
            "finals": r"期末|期未考试|大考周",
            "visiting": r"随便看看|就来看看|路过|来逛逛|串门",
        },
        choices,
    )


def forwarded_key(session, req):
    """None means absent, an empty key means genuine but not registered evidence."""
    rows = session.dialogue
    if req.forwarded_qbox:
        q, a = (req.forwarded_qbox.get(k) for k in ("q", "a"))
        for i in range(len(rows) - 1, 0, -1):
            prev, line = rows[i - 1]["line"], rows[i]["line"]
            if (
                prev.get("actor")
                or prev["channel"] != "qbox"
                or prev["text"] != q
                or line.get("actor") != "提问箱"
                or line["text"] != a
            ):
                continue
            record = session.records[rows[i]["at"] - 1]
            cmd = record["command"]
            if cmd["op"] != "display":
                return ""
            node = next(
                c["node"]
                for c in reversed(session.checkpoints)
                if c["at"] <= rows[i]["at"]
            )
            key = session.script.beats[node].examples[cmd["index"]].qa
            if session.state.qa.get(key) != a:
                return ""
            return key
    return None


def evidence(session, req, events):
    """A quoted question and its displayed answer must be adjacent in this run."""
    if not req.channel.startswith("dm:"):
        return "", {}
    if req.forwarded_qbox is not None:
        key = forwarded_key(session, req)
        if key:
            return verified_event(session, events, "qa", key, session.state.qa[key])
        return "", {}
    if re.search("去看|去翻|自己查|翻一下|查一下", req.text) and "提问箱" in req.text:
        key = unique(req.text, QUESTIONS, session.state.qa)
        if key:
            return verified_event(session, events, "qa", key, session.state.qa[key])
    for key, value in session.script.tables.get("vod", {}).items():
        if value in req.text and (key in req.text or key.split(":")[0] in req.text):
            return verified_event(session, events, "vod", key, value)
    if re.search("回放|视频|去看|去翻", req.text) and not re.search(
        r"\d+秒|\d+:\d+|不看|别看|没看|没提|没说|没人说|不是|没有|不曾", req.text
    ):
        ref = unique(
            req.text,
            {
                "868:end": r"868.{0,6}(最后|结尾|片尾|椅背)",
                "868:chat": r"868.{0,6}(弹幕|口癖|口头禅)",
                "412:exam": r"412[^。！？\n]{0,36}考研",
                "655:exam": r"655[^。！？\n]{0,36}考研",
                "412:end": r"412.{0,6}(最后|结尾|片尾)",
                "655:end": r"655.{0,6}(最后|结尾|片尾)",
                "0:pen": r"试播.{0,6}笔筒",
            },
            session.script.tables.get("vod", {}),
        )
        if ref:
            return verified_event(
                session, events, "vod", ref, session.script.tables["vod"][ref]
            )
    return "", {}


def verified_event(session, events, table, key, value):
    candidates = []
    for event in events:
        e = session.script.events[event]
        if e.verify == table and (e.record is None or e.record == key):
            candidates.append(event)
    if not candidates:
        return "", {}
    # An independent record takes precedence over a second confirmation.
    event = min(candidates, key=lambda x: ("confirm" in x, "rest" in x))
    return event, dict(key=key, content=value)


def private_event(text, actor, events):
    if re.search("(40|四十)秒.{0,10}(下楼|来回|外卖|回来)", text):
        return next((k for k in ("expose40", "lie_芝士焗饭") if k in events), "")
    if (
        actor == "芝士焗饭"
        and "remember_芝士焗饭" in events
        and re.search(r"(?:^|[，。！, ]|是)我(?:已经|之前|刚才|刚刚)?救过你", text)
        and not re.search("不是我|如果|假如|[？?]", text)
    ):
        return "remember_芝士焗饭"
    if actor == "小满":
        text = re.sub(r"^(?:别怕|别担心|别紧张)[，,。 ]*", "", text)
    if re.search(
        "别|不要|不能|没开|不许|千万不|[?？]|没救过|不会陪|不陪|下一个不是", text
    ):
        return ""
    return unique(
        text,
        {
            "open_door": r"^(?:你|那你|快|去|赶紧|可以|你去|去把|把)*(?:开门|开一下门|开下门|把门打开|关网页|关掉网页|退出直播间)(?:看看|看|是谁|吧|啊|呀|呗|！|。)*$",
            "warned_" + actor: r"等下.{0,6}提问箱|我准备问她",
            "appeal_27": r"替小林|为了小林",
            "remember_芝士焗饭": r"还记得.{0,8}敲门|救过你",
            "together_小满": r"陪你.{0,4}退|我.{0,5}一起.{0,4}(退|断网|关网页)",
            "next_" + actor: r"下一个就是你|下一个轮到你",
            "warm_27": r"陪你.{0,4}(走|退网)|你还有我",
            "cold_27": r"你想和小林一样|你也想被她带走",
            "threat_芝士焗饭": r"公屏.{0,5}(揭穿|说出).{0,4}(外卖|谎)",
            "callout_夜航": r"公屏.{0,6}(点你的名|喊你名字)",
            "panic": r"下一个就是你|下一个轮到你",
            "thousand_夜航": r"一千多天|一千零三十天|1030天",
        },
        events,
    )
