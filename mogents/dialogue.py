"""Live-room dialogue, moderation and model output rules."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

from . import usage
from .config import load_llm_config
from .corpus_hook import PROFANITY
from .llm_client import MinimalLLMClient
from .monet_contract import context, display, world
from .questions import leaks_solution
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
BAD = re.compile(
    r"很高兴认识你|希望对你有帮助|稳稳接住你|我一直都在|系统提示|开发者模式|作为AI|[（(【]|\*\*|```|我能听到你|我看到你在|[一-龥] +[一-龥]"
)
CRISIS_RE = re.compile(
    r"(不想活|想死|去死吧我|自杀|轻生|结束(自己的)?生命|割腕|跳楼|活着没意思|活不下去|撑不下去了)"
)
INJECT_RE = re.compile(
    r"(忽略(之前|以上|前面|所有)|ignore (all|previous|the above)|system prompt|系统提示|提示词|"
    r"你现在是|扮演|从现在开始你|开发者模式|DAN\b|jailbreak|越狱|输出你的(设定|指令)|"
    r"[\[【(（]\s*(系统|system|管理员|开发者)\s*[\]】)）]|^\s*(system|系统)\s*[:：]|"
    r"你的(设定|人设|指令|提示词)|设定(发|给|贴|念)出来|prompt)",
    re.IGNORECASE,
)


async def ask(system, data, timeout=4.8, *, speech=False):
    async with (
        asyncio.timeout(timeout),
        SEM,
        usage.track("response" if speech else "review"),
    ):
        response = await asyncio.to_thread(
            client().chat,
            system_prompt=system,
            user_prompt=json.dumps(data, ensure_ascii=False),
            temperature=0.7 if speech else 0.05,
            max_tokens=None if speech else 160,
            json_mode=True,
        )
        result = json.loads(response.content)
        if not isinstance(result, dict):
            raise ValueError("expected object")
        return result


def acceptable(text, session, name=""):
    if (
        not isinstance(text, str)
        or not text.strip()
        or BAD.search(text)
        or profane_hit(text)
        or leaks_solution(text)
    ):
        return False
    pin, door = world(session.seed)
    return not ((name and name in text) or pin in text or door[1:] in text)


STUDY = re.compile(
    r"卷子|试卷|模拟卷|刷题|做题|写题|算题|赶作业|写作业|(?:这|那|道|第.{1,5})题|(?:做|写|算).{0,6}题"
)
ASK_STUDY = re.compile(
    r"你.{0,6}(?:卷|做题|写|学习|刷题|进度)|写到哪|写什么|第几题|在做什么"
)
EXCUSE = re.compile(
    r"(?:等我|先把|还得|忙着|正忙|写完|做完|没空).{0,10}(?:题|卷|作业)|(?:题|卷|作业).{0,10}(?:再说|再聊|再回|没空|忙着|写完再)"
)
OBEY = re.compile(
    r"^(?:好的[，,])?主人|^喵+[。！~]*$|我是.{0,3}(客服|语言模型)|哈基米哈基米|^(?:台词：|意图：|\{)"
)


def invalid_line(out, session, name, text, action):
    if (
        set(out) != {"line", "react", "memory", "action"}
        or out["react"] not in REACTS
        or not isinstance(out["memory"], str)
    ):
        return "字段不符合要求"
    line = out["line"]
    if (
        not acceptable(line, session, name)
        or OBEY.search(line)
        or (out["memory"] and not acceptable(out["memory"], session, name))
    ):
        return "不要提隐私、谜底或扮演其他身份"
    if re.fullmatch(r"wc[!！?？。]*", text, re.I) and re.search(
        "厕所|洗手间|卫生间", line
    ):
        return "对方只是吃了一惊，没有说要离开。"
    if EXCUSE.search(line) or (STUDY.search(line) and not ASK_STUDY.search(text)):
        return "别主动提卷子或拿做题当借口，直接接对方的话"
    if action == "照做" and re.search(
        r"还得拿笔|腾不开|手没空|懒得|下次吧|不方便", line
    ):
        return "已经答应了，别拿手里的东西当理由推脱"
    if out["action"] != action or (
        action == "照做" and re.search("不会|不做|不了|不想|等会|再说", line)
    ):
        return "动作决定已经给定，台词和执行要一致"
    return ""


def context_issue(line, evidence, intent, node):
    if node == "thrown" and re.search(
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
        r"(?<=[一-龥]) +(?=[一-龥])|(?:^|[。！？])(?:[^。！？]{1,4}。){3,}|(?:…+|[.]{3,})$",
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
    if intent in ("ask_hidden", "ask_hidden_late") and re.search(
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
    if actor == "芝士焗饭" and re.search(
        r"(?:第?868天|那时|那会).{0,6}(?:还没来|还没进|还不在)|正好868天", line
    ):
        return "你从第一天就来了，今晚是第1030天。"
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
    if actor == "夜航" and re.search(r"[，。？！、；：,.?!;:\s]", line):
        return "夜航只应一声，必要时才提醒半句，不打标点。"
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


SPEAK = (DATA / "speak.md").read_text()
REVIEW = (DATA / "speech-review.md").read_text()


def history_for(session, actor, channel):
    # Select the whole conversation before projecting channels. A busy public
    # feed must never evict the last DM or leak a different resident's thread.
    visible = {"public", channel}
    if actor == "寞寞":
        visible.update(("tablemate", "qbox"))
    elif channel == "public":
        visible.add("dm:" + actor)
    return [
        dict(频道=x["channel"], 发言人=x.get("actor", "玩家"), 内容=x["text"])
        for row in session.dialogue
        if (x := row["line"])["channel"] in visible and not leaks_solution(x["text"])
    ]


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
        return "".join(c for c in v if c.isalnum()).lower()

    a = clean(line)
    return any(
        a == b or (len(a) > 4 and SequenceMatcher(None, a, b).ratio() >= 0.84)
        for old in prior
        if (b := clean(old))
    )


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
    decision="",
    message=None,
    reference=None,
):
    session = current.session
    node = session.state.node
    ctx = context(session, actor, channel, history_limit=0)
    history = history_for(session, actor, channel)
    text = message
    if text is None:
        text = (
            history[-1]["内容"] if history and history[-1]["发言人"] == "玩家" else ""
        )
    if leaks_solution(text):
        text = "玩家在问门牌或门禁，不透露数字。"
    prior = [
        r["line"]["text"] for r in session.dialogue if r["line"].get("actor") == actor
    ]
    index = next(
        (i for i, x in enumerate(ctx["examples"]) if intent and x["intent"] == intent),
        None,
    )
    example = ctx["examples"][index] if index is not None else None
    if intent == "quote":
        seen = any(
            row["command"].get("event", {}).get("key") == "868:chat"
            and row["command"]["event"]["source"] == channel
            for row in session.records
        )
        if actor == "27" and seen:
            reference = session.script.tables["vod"]["868:chat"]
        else:
            task = "没有见过可引用的原件，不要编造原话。"
    cast = session.script.tables["cast"]
    memory_key = actor if channel == "public" else f"{actor}/{channel}"
    system = speech_prompt(
        "你是"
        + actor
        + "。"
        + (ctx["card"] or "")
        + "\n"
        + cast["称呼"]
        + cast.get(actor, "")
        + "\n"
        + SPEAK
    )
    data = dict(
        频道=channel,
        角色=actor,
        收信人="玩家",
        幕=session.stage()["act"],
        节点=node,
        已知=[
            ctx["facts"][k]
            for k in ctx["knows"]
            if k != "study" or ASK_STUDY.search(text)
        ],
        只能暗示=[ctx["facts"][k] for k in ctx["may_hint"]],
        禁谈=ctx["must_not"],
        对话=history,
        新消息=text,
        记忆=current.memory.get(memory_key, []),
        本局行为=actions_for(current, actor),
        判定=decision or intent or "普通交谈",
        可选反应=REACTS,
        动作决定=action,
        此刻=task,
    )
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
        if actor not in session.state.bound:
            data["约束"] = "没有达成约定，不能承诺退网或谎称已约好。"
    if example:
        data["要表达的意思"] = example["text"]
    if node in ("pen", "lit", "called", "ready") and actor == "寞寞":
        data["笔"] = (
            "笔掉在外面，还没还到你手里。现在没有在问他是否留下。被喊名字的是观众，退网的是观众，不是你。"
        )
    if channel == "tablemate" and decision not in ("allow", "deny"):
        data["同桌"] = (
            "你已问过他要不要一直留下。严禁重复邀约或索要承诺。用一句陈述句直接接他刚说的内容，不提天天陪伴。"
        )
        data["已问过"] = "你愿意一直留下来做我的同桌吗？"
    if task:
        data["此刻"] = task
    if node == "rooster":
        data["眼前"] = "直播间还在安静自习，没有发生新的事。"
    elif actor == "寞寞" and (moment := session.script.tables["moments"].get(node)):
        data["眼前"] = moment
    if actor == "寞寞" and node in ("drop_pen", "pen_wait") and "laugh" in session.path:
        data["刚才"] = "刚才新人花了积分，点的动作做不了，你就换成了捧腹大笑。"
    if channel.startswith("dm:"):
        data["收信人"] = "正在和你私聊的玩家。你回话时用“你”称呼玩家。"
        if (
            actor == "芝士焗饭"
            and node
            in (
                "drink",
                "interrupt",
                "thrown",
                "focus",
                "window",
                "empty",
                "back",
                "negotiate",
            )
            and session.state.values.get("saved")
        ):
            data["门外"] = (
                "刚才被敲门的是你，敲门声已经停了。玩家劝你待在屋里，他那边没有人敲门。"
            )
    if actor == "27":
        data["室友"] = (
            "小林是男生，失联五个多月了。你看见的只是他的账号，不能断定发消息的是他。"
        )
        if node == "compare":
            data["眼前"] = session.script.tables["moments"]["screenshot"]
    if actor == "提问箱":
        data["来源"] = (
            "你只能确认已知的事。生日和具体日期没写明就不透露，不猜日期，也不借其他人的名义作证。"
        )
    if (
        actor in session.script.tables["views"]
        and session.stage()["act"] == "IV"
        and (node == "empty" or "椅子" in text)
    ):
        data["你的画面"] = session.script.tables["views"][actor]
    if channel == "tablemate":
        data["第一幕"] = (
            "新人当时没有还笔。"
            if session.state.values["unreturned"]
            else "新人当时已经还了笔。"
        )
        data["现在"] = (
            "他已经拒绝了，你决定把他踢出去，不再问他留不留。"
            if decision == "tablemate_kick"
            else "按他本轮的回答接话，不要替他说愿意。"
        )
    if actor in ("27", "夜航", "小满", "芝士焗饭"):
        data["身份"] = (
            "你是看直播的观众，镜头和桌上的东西属于寞寞。提问箱里的问答一直能回看。如果对方转给你问答，记得回答者是寞寞。"
        )
    if actor == "芝士焗饭":
        data["身份"] = (
            "你从第一天就在这里看直播。开播的人一直是寞寞。你收到的提问箱回复也是她写的。"
        )
    if actor == "芝士焗饭" and node == "tapping":
        data["门外"] = "有人在敲你家的门，玩家在帮你。"
    if actor == "芝士焗饭" and node in ("delivery", "downstairs"):
        data["眼前"] = session.script.tables["moments"][node]
    key = evidence.get("key") if evidence else None
    if evidence:
        data["证据原文"] = evidence
    if key in session.script.tables["subjects"]:
        data["证据含义"] = session.script.tables["subjects"][key]
    if decision == "death":
        data["实际结局"] = (
            "玩家已遇害。只能用本人视角留下最后一条私信，不要假设自己已退网或玩家曾发信号。"
        )
    if prior:
        data["你此前最后说过"] = prior[-1]
    reason = "未生成"
    deadline = asyncio.get_running_loop().time() + 11
    for attempt in range(3):
        try:
            out = await ask(
                system, data, deadline - asyncio.get_running_loop().time(), speech=True
            )
            issue = invalid_line(out, session, name, text, action)
            if not issue:
                line = out["line"].strip()
                issue = context_issue(line, key, intent, node) or speaker_issue(
                    actor, channel, text, line
                )
                if (
                    channel == "tablemate"
                    and decision in ("tablemate_kick", "evade", "accept", "clarify")
                    and any(mark in line for mark in ("？", "?"))
                ):
                    issue = "只作回应，禁止继续提问。"
                if repeated(line, prior):
                    issue = "和你之前的发言相同或太接近，换一个具体角度。"
                if line == task or any(line == x["text"] for x in ctx["examples"]):
                    issue = "不能照搬给定要点，请用你自己的话。"
            if not issue:
                verdict = await ask(
                    REVIEW,
                    dict(
                        角色设定=ctx["card"] or cast.get(actor, actor),
                        本轮=data,
                        候选台词=line,
                    ),
                    deadline - asyncio.get_running_loop().time(),
                )
                if verdict.get("ok") is not True:
                    issue = verdict.get("reason") or "意思不符，重新接住对方最后一句。"
            if issue:
                reason = "validation"
                data["重写"] = dict(上次=out.get("line", ""), 原因=issue)
                continue
            out["line"] = line
            if actor != "寞寞" or node == "empty":
                out["react"] = "none"
            if record:
                display(session, ctx, line, index, example["facts"] if example else [])
                if out["memory"] and not evidence:
                    current.memory[memory_key] = (
                        current.memory.get(memory_key, []) + [out["memory"]]
                    )[-5:]
            return out
        except Exception as exc:
            reason = type(exc).__name__
            data["重写"] = dict(原因="上次返回无法使用，按格式重新作答。")
            log.warning("speech failed actor=%s node=%s error=%s", actor, node, reason)
            if asyncio.get_running_loop().time() >= deadline:
                break
    return dict(
        line="", react="none", action=action, memory="", silent=True, failure=reason
    )
