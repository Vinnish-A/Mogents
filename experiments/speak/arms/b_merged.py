"""B: one call decides and speaks. The classifier's options and rules ride along with the speech material;
the model returns the classifier fields plus the line (empty = stay silent). No thinking, no model review.
If Monet then needs the line to carry a plot task, or another character speaks, one plain speech call follows."""
import bench

DECIDE_TIMEOUT = 8
EFFORT = None

JOIN = """

这一轮你要先判断，再开口。材料里的“判断规则”和“选项”告诉你怎么归类玩家这句话。先照规则选出 choice，再以你的身份按这个判断回他。
只输出一个 JSON 对象。先写判断规则要求的字段，比如 choice 和规则提到的其他字段；再写 line、react、memory。
line 是你这次真正发出去的话，要和你选的 choice 一致。只有纯刷屏（666、哈哈哈、？？？、一串数字）或者明显是说给别人听、和你无关的话，line 才填空字符串。玩家认真说了自己的事、问了问题、骂了人、表了态，都要回。"""


def material(speech, classify, options, rules):
    data = dict(speech)
    for k, v in classify.items():
        if k not in ("玩家的话", "最近对话", "发送者", "接收者", "频道", "当前场景"):
            data.setdefault(k, v)
    data["选项"] = options
    data["判断规则"] = rules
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
    return {k: v for k, v in out.items() if k not in ("line", "react", "memory")}


async def speak(t):
    d = t.draft.pop(t.actor, None)
    if d is not None and not t.task and "重写" not in t.data:
        return d
    out = await t.llm(t.system, t.data, effort=EFFORT, temperature=0.7, label="speech")
    return dict(line=out.get("line", ""), react=out.get("react", "none"), memory=out.get("memory", ""))
