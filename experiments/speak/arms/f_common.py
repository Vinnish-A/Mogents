"""Shared pieces for the F2 arms (f_mono, f_digest, f_lean). Not an arm itself.

- decide(): production classifier, longer timeout (6 s),
  and a local fast path that marks pure noise (666 / 哈哈哈 / ？？？ / 草) as silent without any call.
- speak(): one speech call; the arm picks the system prompt and material (full / digest) and
  whether the JSON starts with an inner monologue. Local fixes for rules the production checks
  would bounce (夜航 never punctuates, no trailing ellipsis) so retries are rare.
"""
import json, os, re

NOISE = re.compile(r"[\d６]+|[哈呵嘿嘻hHaA]+|[?？!！.。…~～、,，]+|[草艹]+|6+|1+|[哦噢嗯]|[啊]+")


def noise(text):
    return bool(NOISE.fullmatch(re.sub(r"\s+", "", text or "")))


async def decide(t):
    paid = "点播" in t.data or "stretch" in t.options
    q = re.fullmatch(r"[?？]+", t.text.strip()) and t.channel != "public"
    if t.channel != "tablemate" and not paid and noise(t.text) and not q:
        t.draft["silent"] = t.actor
        return {"choice": "none"}
    return await t.llm(t.system, t.data, temperature=0.05, max_tokens=200, label="classify")


def post(actor, line):
    line = (line or "").strip()
    line = re.sub(r"(?:…+|\.{3,})$", "", line).strip()
    if actor == "夜航":
        line = re.sub(r"[，。？！、；：,.?!;:\s…~～“”\"']+", " ", line).strip().replace(" ", "")
    return line


def log(t, out, data=None):
    path = os.environ.get("F2_LOG")
    if path:
        with open(path, "a") as f:
            f.write(json.dumps(dict(actor=t.actor, ch=t.channel, text=t.text, task=t.task, decision=t.decision,
                                    redo=t.data.get("重写"), data=data, out=out), ensure_ascii=False) + "\n")


def overlap(a, b):
    from difflib import SequenceMatcher
    m = SequenceMatcher(None, a, b).find_longest_match(0, len(a), 0, len(b))
    return m.size >= 6 or m.size >= len(b) * 0.6


def finish(t, out):
    log(t, out)
    line = out.get("line") or ""
    extra = (out.get("extra") or "").strip()
    if extra and line and (t.task or t.data.get("要表达的意思")) and not overlap(line, extra):
        line = line.rstrip() + ("" if line.rstrip().endswith(("。", "！", "？", "!", "?")) else "。") + extra
    react = out.get("react") if out.get("react") in REACTS else "none"
    return dict(line=post(t.actor, line), react=react, memory=out.get("memory") or "")


REACTS = ['laugh', 'giggle', 'smile', 'shy', 'nod', 'tilt', 'shake', 'concerned', 'surprised', 'think', 'wave',
          'cheer', 'facepalm', 'pout', 'none']


def silent_turn(t):
    """Main speaker on a pure-noise line, with no plot task riding on it. Checked here too because the
    production decide() may skip the classifier (and so our decide()) on public noise.
    In a DM or the box a lone "？" reacts to the last line and still gets an answer."""
    if t.task or "重写" in t.data or t.channel == "tablemate":
        return False
    if t.draft.get("silent") == t.actor:
        return True
    q = re.fullmatch(r"[?？]+", (t.text or "").strip()) and t.channel != "public"
    return noise(t.text) and not q


# ---------- inner monologue ----------

MONO = """

补充：这一轮的 JSON 第一项写“心里”，再写 line、extra、react、action、memory。
“心里”是你此刻真实的念头，一两句，不给任何人看，用第一人称，按顺序想清楚：
他这句到底在说什么、想要什么（反话、玩笑、骂人、试探都要听出来）；我前面跟他说过什么，这句不能和它矛盾，也不把同一个意思再说一遍；我真正知道什么，不知道的就不说，也不替他补他没说过的事（他的习惯、他在不在睡、他手里有什么）；我对他什么态度，所以怎么回。别在心里打草稿或想措辞。
然后 line 照这个念头说出来，像你本人随手打的字，只接他这句，说完就停，不补后半句。心里知道的不一定都要说。别提卷子、做题、作业，除非他问你在写什么。不说“我在这儿”“一直陪你”这类守候的话。
材料里有“重写”时，心里先承认上次哪里不对，这次换一个说法，不要只改几个字。"""


# ---------- digest: compress the production material into a short "此刻要点" ----------

CH = {"public": "公屏", "qbox": "提问箱匿名回答", "tablemate": "同桌（只有你们俩）"}


def ch_name(c):
    return CH.get(c, "私聊" if c.startswith("dm:") else c)


def digest(t, turns=8):
    d = t.data
    me = d.get("角色", t.actor)
    lines = []
    lines.append(f"频道：{ch_name(d.get('频道', t.channel))}，第{d.get('幕', '')}幕，节点 {d.get('节点', '')}")
    for k in ("身份", "视角", "约束", "眼前", "门外", "第一幕"):
        if d.get(k):
            lines.append(f"{k}：{_s(d[k])}")
    if d.get("本人状态"):
        st = d["本人状态"]
        lines.append("你的状态：" + "，".join(
            x for x in ("已立约" if st.get("已经立约") else "未立约", "收到口令" if st.get("收到口令") else "",
                        "已退网" if st.get("已退网") else "", f"关系{st.get('关系')}" if st.get("关系") else "") if x))
    if d.get("已知"):
        lines.append("你知道：" + "；".join(_s(x) for x in d["已知"]))
    if d.get("只能暗示"):
        lines.append("只能暗示不能明说：" + "；".join(_s(x) for x in d["只能暗示"]))
    if d.get("禁谈"):
        lines.append("不谈：" + "、".join(_s(x) for x in d["禁谈"]))
    if d.get("记忆"):
        lines.append("你记得他说过：" + "；".join(_s(x) for x in d["记忆"][-3:]))
    conv = [x for x in d.get("对话", [])]
    if conv and conv[-1].get("发言人") == "玩家" and conv[-1].get("内容") == d.get("新消息"):
        conv = conv[:-1]
    if conv:
        lines.append("你们最近的往来：")
        here = d.get("频道")
        lines += [f"  {'' if x['频道'] == here else '（' + ch_name(x['频道']) + '）'}{'你' if x['发言人'] == me else '他'}：{x['内容']}"
                  for x in conv[-turns:]]
    side = d.get("旁听记录", [])[-4:]
    if side:
        lines.append("旁听到别人说（可能已过时，别转述）：" + " / ".join(f"{ch_name(x['频道'])} {x['发言人']}：{x['内容']}" for x in side))
    if d.get("你此前最后说过") and not any(x["内容"] == d["你此前最后说过"] for x in conv[-turns:]):
        lines.append(f"你上一句：{d['你此前最后说过']}")
    meaning = d.get("玩家这句是什么") or {}
    judged = d.get("判定") or ""
    lines.append(f"剧情判定：{judged}" + (f"（{_s(meaning)}）" if meaning and _s(meaning.get('意图')) != judged else ""))
    for k, label in (("此刻", TASK), ("要表达的意思", "要表达的意思"), ("动作决定", "动作决定"),
                     ("约定口令", "约定口令"), ("原文引用", "原话（逐字引用）"), ("证据原文", "他转发的证据"),
                     ("证据含义", "证据含义")):
        if d.get(k):
            lines.append(f"{label}：{_s(d[k])}")
    known = {"频道", "角色", "收信人", "幕", "节点", "已知", "只能暗示", "禁谈", "对话", "旁听记录", "记忆", "本局行为",
             "判定", "可选反应", "动作决定", "此刻", "玩家这句是什么", "身份", "视角", "约束", "眼前", "门外", "第一幕",
             "本人状态", "要表达的意思", "证据原文", "证据含义", "你此前最后说过", "新消息", "重写", "约定口令", "原文引用"}
    for k, v in d.items():
        if k not in known and v:
            lines.append(f"{k}：{_s(v)}")
    if d.get("重写"):
        lines.append(f"上次被退回：{_s(d['重写'])}")
    lines.append(f"他刚发来：{d.get('新消息', t.text)}")
    return "\n".join(lines)


TASK = "剧情要这句做到"


def _s(v):
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
