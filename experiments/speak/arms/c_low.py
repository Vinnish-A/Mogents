"""C-low: one thinking call (effort=low) classifies, decides whether to answer, and writes the line.
Pure noise (666, 哈哈哈, ？？？, 1111, 草) outside the tablemate seat is answered locally: no call, no line.
Speech system prompt + fixed JOIN stay first (prefix cache); classifier rules, options and the turn go in user.
A follow-up call happens only when Monet hands a plot task, another character speaks, or a local check asks
for a rewrite; that follow-up runs without thinking."""
import json, os, re
import bench

DECIDE_TIMEOUT = 14
EFFORT = "low"
SPEAK_EFFORT = None

JOIN = """

【这一轮的做法】
你先在心里判断玩家这句话，再决定回不回、回什么。材料里的“判断规则”和“选项”是归类标准，“玩家的话”就是新消息。

判断时：
- 只按玩家这句实际说了什么归类。反话、玩笑、引用别人的话、问别人说过什么，都不等于他本人在做那件事。
  例：“行啊你关呗，关了最安全了呢”是反讽，不是提醒；“刚才有人说‘救我’是暗号？”是在转述，不是呼救；
  “好啊我当然愿意永远陪你呢，呵呵”“等太阳从西边出来”是拒绝或回避，不是答应。
  反讽式附和（“对对对你最准了”“行啊你去呗”）只是在嘲讽，不算他本人报告了什么、提醒了什么、答应了什么。
- 一句里说了好几件事时，只要其中一件明确命中某个具体选项（比如自报考研、提醒别关窗口、报告画面、拒绝留下），就选那个具体选项，不要因为后面顺带问了别的就改选 casual 或 none；其他的事在 line 里顺带回应。
- 含糊、犹豫、拖延、反问（“让我想想”“我再想想”“你觉得我会留吗”）不是答应，属于回避（evade）。犹豫里带着但书或要走的理由（“也不是不行，但我明天得上班”）算回避或拒绝，不算“不确定”；unsure 只留给完全看不出态度的话。
- 选项键必须原样照抄“选项”里的键，或者 none。判断规则要求的其他字段（word、confidence、directive、target、names 等）照规则填。

决定回不回：
- 同桌频道：每句都要回，哪怕只是笑或者省略号。
- 其他频道里，整条消息只有笑声、数字、单个感叹字或问号（666、11111、哈哈哈哈、？？？、草）时，一律不回，line 填空字符串。不要去接“笑这么大声”“看到啥了”。
- 明显是说给别人听、和你无关的话可以不回。
- 玩家认真说了自己的事、问了问题、骂人、表态、求助、提醒你，都要回。

怎么回：
- line 是你真正发出去的一句话，和你选的 choice 一致。像真人打字聊天：短，口语，直接接住他最后一句里最具体的那个点，不复述他的话，不总结，不写旁白和动作描写。
- 他问了问题就正面回答或者明确说不知道；一句里问了两三件事，每件都简短答到，别漏。他重复问说明你上次没答，这次要答。
- 只用对话里已经出现过的东西接话。材料里的背景（眼前的物件、以前的事、别人在做什么）玩家没提起就别拿来当话头，别替玩家编他做过的事、他的状态（“你刚才捡了笔”“你一晚上没睡”“今晚还来”）。
- 通常一句话就够。接完他这句就停，别在后面再补一个新话头（门锁没锁、笔、查岗、早点睡、别一直坐着），补上的半句最容易接不上前文。
- 别拿卷子、做题、写作业当理由或话题，除非他问起。
- line 不能是玩家原话的复读，也不能只把他的话换几个字说回去。
- 说话规则里的例句（准考证那句等）只是示范，不要照搬。不写自己的动作和神态（“笔尖顿了一下”）。
- 汉字之间绝对不能有空格（系统会直接拦下）。人设说你不打标点，就写成一整句不带标点的话，或者只说一截，也不要拿空格断句。不用括号，不写动作。
- 不要每句都反问，不要说“我懂你”“别担心”“没事的”这种空话。

只输出一个 JSON 对象：先写 choice 和判断规则要求的其他字段，再写 line、react、memory。"""

# Extra judgment hints, added to the user material only when the option is on offer (system stays byte-stable).
HINTS = {
    "exam": "exam 只算本人在考研或读研（打错字“考验人”也算）；考公、考证不算。",
    "signal": "公屏里喊救我、救命、救，前后带常驻的名字（夜航，救我）也是呼救 signal；转述别人喊救我、问救我是不是暗号不算。",
    "visiting": "摸鱼、路过、刷到的、进来看看、不考试，选 visiting。",
    "finals": "自报在准备学校里的考试（期末、月考、期末周的英语或四六级）选 finals。",
    "leak27": "在公屏转述27私下说的话或他的截图内容（“27说他截到的……”），就是 leak27，哪怕只是转述、喊大家看。",
    "honest": "只质疑27眼花、截错、P图，或者开玩笑、反讽附和，但没说自己这边看到了什么，不算 honest，选 none。",
    "accept_high": "只骂人、发泄、没说要走也没回答留不留，选 evade。“行吧，以后天天来”“好，我留下”这类顺从的答复算确定答应。",
    "keep": "warn 只指劝别开门。让对方别关窗口、别下线、别退出是 keep。一句里同时提醒和闲聊，提醒部分算数。",
    "warm_27": "“你别一个人扛”“有我在”“我陪你”这类话算 warm_27，哪怕前面在说回放或报告画面。",
}

SPACE = re.compile(r"(?<=[\u4e00-\u9fa5]) +(?=[\u4e00-\u9fa5])")


def tidy(line, actor=""):
    """Production rejects a space between two Chinese characters, and any punctuation from 夜航 (he types bare)."""
    line = (line or "").strip()
    if actor == "夜航":
        return re.sub(r"[，。？！、；：,.?!;:\s…~～]+", "", line)
    return SPACE.sub("，", line)


WRITE = ("汉字之间不能有空格，也不能有括号；人设不打标点就写成一整句或者只说一截。"
         "只接对话里出现过的东西，不替玩家编他做过的事或他的状态，不在后面补一个对话里没出现过的新话头。"
         "他一句里问了几件事，每件都简短答到。")

KEEP_OUT = ("玩家的话", "最近对话", "发送者", "接收者", "频道", "当前场景")


def material(speech, classify, options, rules):
    data = dict(speech)
    for k, v in classify.items():
        if k not in KEEP_OUT:
            data.setdefault(k, v)
    data["选项"] = options
    data["判断规则"] = rules
    extra = [h for k, h in HINTS.items() if k in options]
    if extra:
        data["补充判断"] = extra
    data.pop("判定", None)
    data.pop("玩家这句是什么", None)
    data["玩家的话"] = classify.get("玩家的话", "") or speech.get("新消息", "")
    data.pop("新消息", None)
    return data


async def merged(t, effort):
    system, data = await bench.capture(bench._speak, t.room, t.actor, t.channel, message=t.text, decision="")
    body = material(data, t.data, t.options, t.system)
    if os.environ.get("C_DUMP"):
        with open(os.environ["C_DUMP"], "a") as f:
            f.write(json.dumps(dict(system=system + JOIN, data=body), ensure_ascii=False) + "\n")
    out = await t.llm(system + JOIN, body, effort=effort, temperature=0.6, label="merged")
    t.draft[t.actor] = dict(line=tidy(out.get("line"), t.actor), react=out.get("react", "none"),
                            memory=out.get("memory", ""), choice=out.get("choice"))
    return {k: v for k, v in out.items() if k not in ("line", "react", "memory")}


NOISE = re.compile(r"[\s\d6６哈呵嘿嘻草?？!！。.…~～]+")


async def run(t, effort):
    """Pure noise outside the tablemate seat gets no call and no line; everything else goes to the merged call."""
    if t.channel != "tablemate" and NOISE.fullmatch(t.text.strip()):
        t.draft[t.actor] = dict(line="", react="none", memory="", choice="none")
        return {"choice": "none"}
    return await merged(t, effort)


async def decide(t):
    return await run(t, EFFORT)


async def speak(t):
    d = t.draft.pop(t.actor, None)
    if os.environ.get("C_DUMP"):
        with open(os.environ["C_DUMP"] + ".speak", "a") as f:
            f.write(json.dumps(dict(actor=t.actor, decision=t.decision, task=t.task, draft=d, rewrite=t.data.get("重写")), ensure_ascii=False) + "\n")
    if d is not None and not t.task and "重写" not in t.data:
        return d
    data = dict(t.data, 写法=WRITE)
    out = await t.llm(t.system, data, effort=SPEAK_EFFORT, temperature=0.7, label="speech")
    return dict(line=tidy(out.get("line"), t.actor), react=out.get("react", "none"), memory=out.get("memory", ""))
