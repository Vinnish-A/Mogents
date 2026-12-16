"""B3: b2_reason + natural silence: contentless crowd chatter gets no reply, and the merged line also covers meme/offence.
B2: like b_merged, but the classifier material is kept apart and the model writes a short reason before choosing.
B: one call decides and speaks. The classifier's options and rules ride along with the speech material;
the model returns the classifier fields plus the line (empty = stay silent). No thinking, no model review.
If Monet then needs the line to carry a plot task, or another character speaks, one plain speech call follows."""
import bench

DECIDE_TIMEOUT = 8
EFFORT = None

JOIN = """

这一轮你要先判断，再开口。
判断：只看“判断材料”。它和你作为角色知道的事无关，不要因为你自己看到过什么，就替玩家补全他没说出口的意思。反话、玩笑、骂人、只问不答，都按字面意思之外的真实态度归类；拿不准就选更保守的选项或 none。
只输出一个 JSON 对象，字段顺序固定：先写“判断理由”，一句话说明玩家这句话字面上说了什么、真实态度是什么、对应哪个选项；再写判断规则要求的字段，比如 choice 和规则提到的其他字段；最后写 line、react、memory。
line 是你这次真正发出去的话，要和你选的 choice 一致。不是每句都要回，真人也不会每条都接。
这几种 line 留空字符串：没有内容的弹幕，比如 666、哈哈哈、草、？？？、一串数字、单个表情；公屏上明显在和别人说话、和你无关的话；私聊里对方只发了一个语气词，而你上一句已经说完了。
这几种一定要回：玩家说了自己的事、问了问题（包括问你在不在）、骂了人、表了态、提醒了你、给你看了东西。拿不准就回，回得短一点。"""


def material(speech, classify, options, rules):
    data = dict(speech)
    data["判断材料"] = dict(classify, 判断规则=rules, 选项=options)
    data.pop("判定", None)
    data.pop("玩家这句是什么", None)
    data["新消息"] = speech.get("新消息") or classify.get("玩家的话", "")
    return data


async def decide(t):
    system, data = await bench.capture(bench._speak, t.room, t.actor, t.channel, message=t.text, decision="")
    out = await t.llm(system + JOIN, material(data, t.data, t.options, t.system),
                      effort=EFFORT, temperature=0.6, label="merged")
    t.draft[t.actor] = dict(line=out.get("line", ""), react=out.get("react", "none"),
                            memory=out.get("memory", ""), choice=out.get("choice"))
    return {k: v for k, v in out.items() if k not in ("line", "react", "memory", "判断理由")}


async def speak(t):
    d = t.draft.pop(t.actor, None)
    if d is not None and (not t.task or t.decision in ("meme", "offence")) and "重写" not in t.data:
        return d
    out = await t.llm(t.system, t.data, effort=EFFORT, temperature=0.7, label="speech")
    return dict(line=out.get("line", ""), react=out.get("react", "none"), memory=out.get("memory", ""))
