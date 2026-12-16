"""F-parallel: classification and speech go out at the same time.

decide() fires the production classifier and a speech call together. The speech call does not know the
verdict yet, so it gets every candidate choice and writes one short line for each plausible one (always
including none), plus a silent flag. decide() returns as soon as the classifier answers; speak() then
picks the line that matches the verdict. Only when the plot hands over a task the speech call never saw,
when the verdict has no prepared line, or when a local check asks for a rewrite does a plain speech call
follow. Latency is the slower of the two calls in the common case.
"""
import asyncio, json, os, re
from pathlib import Path

import bench
from bench import critical

DECIDE_TIMEOUT = 4
REVIEW = False
LOG = os.environ.get("F_LOG")

# turns.py passes the beat examples of the node a choice leads to as the task for these verdicts,
# or this generic sentence when that node has none on this channel.
POINTED = {"exam", "finals", "visiting", "honest", "gray", "report_shadow", "comfort", "refuse"}
GENERIC = "接住这句回答，承认他刚才的选择。"
NOISE = """
另外输出 noise：玩家这句只是刷屏或纯情绪、没有可接的内容（666、哈哈哈、？？？、草、1111、一串数字、单独一个语气词），或者明显是说给别人听、和接收者无关，填 true；说了自己的事、问了问题、骂了人、表了态、叫了人、接了前文，填 false。"""

PAR = """

这一轮判定还没出来，你要把几种可能提前写好，判定出来后系统会挑对应的那句发出去。
先定 reply。直播间和私聊里不是每条都要回，真人看到没内容的消息会直接略过。下面这些 reply 填 "no"：纯刷屏或纯情绪，比如 666、哈哈哈、？？？、草、1111、一串数字、单独一个语气词；明显是说给别人听、和你无关的话。其余填 "yes"：玩家说了自己的事、问了问题、骂了人、表了态、叫了你、接了你的话。同桌频道一律 "yes"。夜航只写一个短语，不打标点也不打空格。
再写 lines。材料里的“候选判定”列出可能的判定和含义，none 就是普通交谈。读玩家这句，从候选判定里挑出最可能的判定，最多三个，必须包含 none，没把握的不写。每种各写一句，键是判定名。每句单独成立，只按那种判定回应玩家这句话，十到二十字，口语，像真人随手打的。先接他话里最具体的那件事，他问了就答。
“剧情要点”里某个判定有要点时，只有那个判定的台词在接完他的话之后，挑要点里最核心的一个意思，用不超过十个字的自己的话带一下，不讲自己的往事，别照搬；其他判定，尤其是 none，绝不带要点。
不要说“我听到了”“听清了”“记住了”“我在”“回来我还在”这类汇报自己状态或煽情守候的话。不要替玩家假设他正在做什么、在写什么、在哪里，只用他说出口的和对话里有的。不要把他的话换个说法再说一遍。
reply 是 "no" 时 lines 也照写 none 一句。
只输出 JSON：{"reply": "yes", "lines": {"none": "...", "<判定>": "..."}, "memory": ""}。memory 只记玩家这句明说的新事实，否则空串。"""


def log(**kw):
    if LOG:
        with open(LOG, "a") as f:
            f.write(json.dumps(kw, ensure_ascii=False) + "\n")


def points_for(t):
    """What turns.py will hand speak() as the task for each pointed choice."""
    beats = t.session.script.beats
    out = {}
    for c, edge in beats[t.session.state.node].choices.items():
        if c in POINTED and c in t.options:
            out[c] = " ".join(x.text for x in beats[edge.to].examples if x.channel == t.channel and not x.intent) or GENERIC
    return out


async def drafts(t):
    system, data = await bench.capture(bench._speak, t.room, t.actor, t.channel, message=t.text, decision="")
    if system is None:
        return None
    data = dict(data)
    for k in ("判定", "此刻", "动作决定"):
        data.pop(k, None)
    seen = critical.understanding(t.session, t.text, "")
    seen.pop("意图", None)
    data["玩家这句是什么"] = seen or "看下面的候选判定"
    data["候选判定"] = {"none": "普通交谈，没有剧情含义", **t.options}
    points = points_for(t)
    if points and not os.environ.get("F_NOPOINT"):  # F_NOPOINT=1 drops the point: welcome voice 3.62 -> 4.71
        data["剧情要点"] = {k: v for k, v in points.items() if v != GENERIC}
    data["新消息"] = t.text
    out = await t.llm(system + PAR, data, temperature=0.7, label="drafts")
    return dict(actor=t.actor, channel=t.channel, points=points, out=out)


async def decide(t):
    paid = "throw_pen" in t.options or "stretch" in t.options
    job = None if paid else asyncio.create_task(drafts(t))
    if job:
        t.draft["job"] = job
    out = await t.llm(t.system + NOISE, t.data, temperature=0.05, max_tokens=160, label="classify")
    t.draft["choice"] = out.get("choice")
    t.draft["noise"] = out.get("noise") is True
    return out


async def plain(t, why):
    out = await t.llm(t.system, t.data, temperature=0.7, label="speech")
    log(case=t.text, actor=t.actor, decision=t.decision, why=why, task=t.task, line=out.get("line", ""))
    return dict(line=night(t, out.get("line", "")), react=out.get("react", "none"), memory=out.get("memory", ""),
                extra=out.get("extra", ""))


async def speak(t):
    job = t.draft.pop("job", None)
    if job is None or "重写" in t.data:
        return await plain(t, "rewrite" if "重写" in t.data else "nojob")
    try:
        d = await job
    except Exception as e:
        return await plain(t, f"draft error {type(e).__name__}")
    if d is None or d["actor"] != t.actor or d["channel"] != t.channel:
        return await plain(t, "other speaker")
    out = d["out"]
    lines = out.get("lines") or {}
    choice = t.draft.get("choice")
    if t.task and t.task != d["points"].get(choice):
        return await plain(t, "task")
    key = next((k for k in (t.decision, choice, "refuse" if t.decision == "tablemate_kick" else None)
                if k and k in lines), None)
    if key is None and t.decision in ("chat", "") and "none" in lines:
        key = "none"
    if t.draft.get("noise") and t.decision in ("chat", "") and not t.task and t.channel != "tablemate":
        log(case=t.text, actor=t.actor, decision=t.decision, why="silent", reply=out.get("reply"), lines=lines)
        return dict(line="", react="none", memory="")
    if key is None or not isinstance(lines.get(key), str) or not lines[key].strip():
        return await plain(t, f"no line for {t.decision}/{choice} in {list(lines)}")
    log(case=t.text, actor=t.actor, decision=t.decision, why="hit", key=key, reply=out.get("reply"), lines=lines)
    return dict(line=night(t, lines[key]), react="none", memory=out.get("memory", ""))


def night(t, line):
    # 夜航 answers with one bare phrase: keep the first segment.
    return re.split(r"[\s，。？！、；：,.?!;:…]+", line.strip())[0] if t.actor == "夜航" else line

