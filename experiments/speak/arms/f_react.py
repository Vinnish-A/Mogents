"""F-react: a tiny instant reaction races the classifier; the full reply follows as usual.

decide() fires the production classifier and a very small reaction call together. The reaction is 2-6
characters (what a person blurts while reading) or silence. speak() then:
  - stays silent when the reaction chose silence and the plot has nothing for this line (plain chat, no task);
  - otherwise writes the full reply with the production speech prompt, told that the reaction was already
    sent, and returns reaction + reply as one message.
The reaction would reach the screen at classifier speed; the bench measures the whole turn.
"""
import asyncio, json, os, re

DECIDE_TIMEOUT = 4
REVIEW = False
LOG = os.environ.get("F_LOG")

QUICK = """你在直播间里打字聊天，刚看到一条发给你的消息。像真人一样先下意识回一个极短的即时反应，2到6个字，比如“啊？”“笑死”“别吧”“嗯？”“你说啥”“行”“好家伙”“等下”。
看材料里的“你是谁”“频道”“前文”“新消息”。反应要贴着新消息的语气，不复读，不解释，不用括号。它只表达你的第一感受（惊讶、好笑、心疼、不耐烦、疑惑、听到了），不回答问题本身，不说任何事实、时间、数字、人名或是非判断，因为你还没想好答案。换着用，不要总用同一个词。
不打空格。不值得回就沉默，r 填空字符串 ""（不要写“沉默”两个字），这一条最重要：纯刷屏或纯情绪（666、哈哈哈、？？？、草、1111、一串数字、单独一个语气词），或者明显是说给别人听、和你无关的话。玩家说了自己的事、问了问题、骂了人、表了态、叫了你，都要有反应。同桌频道一律要有反应。
夜航从不打标点，只应一声。
只输出 JSON：{"r": "..."}"""

FOLLOW = """

你刚才已经先发出一个即时反应，原文在材料“已先发”。现在写 line，它会紧跟在那个反应后面一起显示，读起来要像同一个人连着打的一句话。不要重复即时反应的字和意思，直接往下说正事，不要再用语气词开头。即时反应是脱口而出的，如果它和你现在要说的方向不一致，用“不过”“算了”这类词自然转过来，别装作没说过。
不要说“我听到了”“听清了”“记住了”这类汇报自己状态的话，不要替玩家假设他正在做什么，只用他说出口的和对话里有的。"""


def log(**kw):
    if LOG:
        with open(LOG, "a") as f:
            f.write(json.dumps(kw, ensure_ascii=False) + "\n")


async def quick(t):
    s = t.session
    cast = s.script.tables["cast"]
    history = [dict(谁=x["line"].get("actor") or "玩家", 说=x["line"]["text"]) for x in s.dialogue
               if x["line"]["channel"] == t.channel][-4:]
    data = {"你是谁": f"{t.actor}。{cast.get(t.actor, '')}"[:160], "频道": t.channel, "前文": history, "新消息": t.text}
    out = await t.llm(QUICK, data, temperature=0.8, label="react")
    r = out.get("r", "")
    r = re.sub(r"\s+", "，", r.strip()) if isinstance(r, str) else ""
    if t.actor == "夜航":
        r = re.sub(r"[，。？！、；：,.?!;:…~]+", "", r)
    # The model sometimes writes the word for silence, or the key name, instead of an empty string.
    if r.strip("，。.…") in ("", "沉默", "r", "无", "空"):
        r = ""
    return dict(actor=t.actor, channel=t.channel, r=r)


async def decide(t):
    paid = "throw_pen" in t.options or "stretch" in t.options
    # At the tablemate the verdict sets the whole tone (kick or keep); a blurt before it is a coin toss.
    if not paid and t.channel != "tablemate":
        t.draft["react"] = asyncio.create_task(quick(t))
    return await t.llm(t.system, t.data, temperature=0.05, max_tokens=160, label="classify")


def join(r, line, bare):
    if not line:
        return r
    return r + ("" if bare or r[-1] in "，。！？!?~…" else "，") + line


async def speak(t):
    job = t.draft.pop("react", None)
    q = None
    if job is not None:
        try:
            q = await job
        except Exception as e:
            log(case=t.text, why=f"react error {type(e).__name__}")
        if q and (q["actor"] != t.actor or q["channel"] != t.channel):
            q = None
    if q is None and "_r" in t.draft and "重写" in t.data:
        q = t.draft["_r"]
    if q is not None and not q["r"] and t.decision in ("chat", "") and not t.task and t.channel != "tablemate":
        log(case=t.text, actor=t.actor, decision=t.decision, why="silent")
        return dict(line="", react="none", memory="")
    if q is None or not q["r"]:
        out = await t.llm(t.system, t.data, temperature=0.7, label="speech")
        log(case=t.text, actor=t.actor, decision=t.decision, why="plain", line=out.get("line", ""))
        return dict(line=out.get("line", ""), react=out.get("react", "none"), memory=out.get("memory", ""))
    t.draft["_r"] = q
    if t.actor == "夜航" and not t.task and "重写" not in t.data:
        log(case=t.text, actor=t.actor, decision=t.decision, why="night", r=q["r"])
        return dict(line=q["r"], react="none", memory="")
    data = dict(t.data, 已先发=q["r"])
    out = await t.llm(t.system + FOLLOW, data, temperature=0.7, label="speech")
    r = q["r"]
    line = out.get("line", "")
    if t.actor == "夜航":
        # 夜航 answers with one bare phrase; the reaction already is that phrase unless the plot needs more.
        line = re.split(r"[\s，。？！、；：,.?!;:…]+", line.strip())[0]
    else:
        line = join(r, line, False)
    log(case=t.text, actor=t.actor, decision=t.decision, why="react", r=r, line=line)
    return dict(line=line, react=out.get("react", "none"), memory=out.get("memory", ""))

