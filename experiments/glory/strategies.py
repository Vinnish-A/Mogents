"""Same seeded independent Glory games, driven through the normal HTTP actions.

Offline. Never writes a game fact, triggers a debug jump, or calls an LLM.
Only after each run do we inspect the synthetic event ledger, for delivery receipts.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from datetime import datetime
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from .isolated import isolated_host, seed_room
from zoneinfo import ZoneInfo

import httpx

if __name__ == "__main__":
    _state = TemporaryDirectory(prefix="glory_strategies_")
    os.environ["MOMO_STATE"] = _state.name
    os.environ["GLORY_MODE"] = "local"

# Scripted players only use what the current web page can see.
ME = ("newcomer", "我才是寞寞")
CHECK = "先对账"
STAY = "别关网页"
PLEDGE = "替我保密"
GIVE = ("newcomer", "见面把笔交给我")
TIMES = (1, 6, 12, 18, 32, 43)
PLANS = {
    "旁观": (),
    "只劝新人": (
        ME,
        ("newcomer", CHECK),
        ("newcomer", PLEDGE),
        ("newcomer", STAY),
        GIVE,
        GIVE,
    ),
    "分头查证": (ME, ("27", CHECK), ("xiaoman", CHECK), ("newcomer", STAY), GIVE, GIVE),
    "保住芝士再查": (
        ME,
        ("27", CHECK),
        ("cheese", STAY),
        ("newcomer", STAY),
        GIVE,
        GIVE,
    ),
    "阻止退网": (
        ("cheese", STAY),
        ("newcomer", STAY),
        ("27", STAY),
        ("night", STAY),
        ("xiaoman", STAY),
        ("newcomer", "等一等"),
    ),
}


PLANS["响应质疑"] = PLANS["分头查证"]
CHALLENGE = "那你把我这边的写字声再停一下"


async def play(client, host, seed, plan, *, knock=True, respond=False, extra=None):
    with seed_room(host, seed):
        state = (await client.post("/api/glory")).raise_for_status().json()
    sid = state["sid"]
    url = f"/api/glory/{sid}"
    counts = Counter(games=1)

    async def send(op, target="", text=""):
        nonlocal state
        revision = state["revision"]
        response = await client.post(
            url, json=dict(revision=revision, op=op, target=target, text=text)
        )
        if response.status_code != 200:
            raise AssertionError(
                (seed, state["tick"], state["node"], op, response.status_code)
            )
        state = response.json()
        assert state["revision"] == revision + 1
        counts["requests"] += 1

    await send("awaken")
    start = None
    slot = 0
    resume_checked = False
    knocked = False
    challenge = False
    while state["tick"] < 120:
        if state["away"]:
            # Let the community keep running while away. Door duration is fixed across arms.
            for _ in range(4):
                await send("tick")
            await send("relogin", state["away"])
            continue
        if state["node"] == "G0b":
            await send("spill")
            await send("connect", "newcomer")
            start = state["tick"]
            continue
        if state["node"] == "G4b":
            if knock and not knocked:
                await send("knock")
                knocked = True
        else:
            knocked = False
        if state["node"] in {"F1", "F2", "G8"}:
            break
        if state["node"] == "G6":
            counts["arrived"] = 1
            if state["tower"]["offered"]:
                await send("meet")
                assert state["node"] == "W2"
                await send("reclaim")
                assert state["node"] == "G8"
                counts["offered"] = 1
            # Never hand the chase an invented capture or successful delivery.
            break
        if state["node"] == "G1" and start is not None:
            age = state["tick"] - start
            if not resume_checked and age >= 21:
                restored = (await client.get(url)).raise_for_status().json()
                assert state == restored
                resume_checked = True
                counts["resumes"] += 1
            previous = challenge
            challenge = challenge or any(
                e["actor"] == "newcomer"
                and e["kind"] == "draft"
                and e["text"].rstrip("。！？") == CHALLENGE
                for e in state["events"]
            )
            if challenge and not previous and slot == len(plan):
                counts["late"] = 1
            if (
                extra
                and counts["late"]
                and not counts["bonus"]
                and "newcomer" not in state["offset"]
                and "newcomer" in state["drafts"]
            ):
                # Matched: both attempts wait for the sound and send one extra line.
                # The active one also performs the requested intervention.
                if extra == "respond":
                    await send("offset", "newcomer")
                await send("gray", *GIVE)
                counts["bonus"] = 1
            # Keep the same action budget. Only the sixth move can be brought forward.
            answer = respond and slot == len(plan) - 1 and challenge
            ready = not answer or "newcomer" not in state["offset"]
            if ready and slot < len(plan) and (age >= TIMES[slot] or answer):
                person, text = plan[slot]
                slot += 1
                if person not in state["gone"]:
                    if answer or person not in state["drafts"]:
                        await send("offset", person)
                        counts["offsets"] += 1
                        if challenge and person == "newcomer":
                            counts["deliberate" if answer else "incidental"] = 1
                    if person in state["drafts"]:
                        await send("gray", person, text)
                        counts["submitted"] += 1
        await send("tick")
    # Inspect only this run, only after the final choice. No controller reads these tags.
    _, _, game = host.load(sid)
    assert game.seed == seed
    counts["expired"] = int(state["node"] == "F1")
    counts["timeout"] = int(not counts["expired"] and not counts["arrived"])
    reactions = set()
    witnesses = set()
    counts["challenge"] = int(challenge)
    counts["verified"] = int("verified" in game.facts["newcomer"])
    counts["coincidence"] = int(counts["incidental"] and counts["offered"])
    checked = set()
    pledged = set()
    for e in game.events:
        kind, who, to = e["kind"], e["actor"], e["target"]
        if who == "newcomer" and "还有谁能证明" in e["text"]:
            counts["requires_second"] = 1
        if kind == "gray":
            counts["delivered"] += to in e["seen"]
            reactions.add(to)
        if who in reactions and kind in ("accept", "edit", "reject"):
            counts["responded"] += 1
            reactions.remove(who)
        if kind == "inspect" and "核对" in e["text"]:
            checked.add(who)
            counts["checked"] += 1
        if e.get("witness"):
            counts["testified"] += 1
            counts["witness_read"] += "newcomer" in e["seen"]
            counts["uncorroborated"] += who not in checked
            if "newcomer" in e["seen"]:
                witnesses.add(who)
        if e.get("pact"):
            counts["asks"] += 1
            counts["ask_read"] += to in e["seen"]
        if kind == "promise":
            counts["promise"] += 1
            counts["promise_read"] += "newcomer" in e["seen"]
            pledged.add(who)
        if e.get("signal"):
            counts["called"] += 1
            counts["heard"] += len(pledged.intersection(e["seen"]))
        if kind == "exit":
            counts["exits"] += 1
        if kind in ("kick", "reconnect"):
            counts[kind] += 1
    counts["multiple"] = int(counts["promise"] > 1)
    counts["two_witnesses"] = int(len(witnesses) >= 2)
    counts["met_without_witness"] = int(
        counts["offered"] and not counts["witness_read"]
    )
    counts["case"] = int(
        bool(counts["checked"] and counts["called"] and counts["exits"])
    )
    counts["unanswered"] = len(reactions)
    return counts


async def collect(n):

    groups = {name: [] for name in PLANS}
    withheld = []
    extras = {"repeat": [], "respond": []}
    with isolated_host() as host:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=host.app),
            base_url="http://testserver",
        ) as client:
            for seed in range(n):
                for name, plan in PLANS.items():
                    result = await play(
                        client, host, seed, plan, respond=name == "响应质疑"
                    )
                    groups[name].append(result)
                if groups["旁观"][-1]["kick"]:
                    withheld.append(await play(client, host, seed, (), knock=False))
                if groups["响应质疑"][-1]["late"]:
                    for condition, rows in extras.items():
                        rows.append(
                            await play(
                                client,
                                host,
                                seed,
                                PLANS["响应质疑"],
                                respond=True,
                                extra=condition,
                            )
                        )
    return groups, withheld, extras


def total(rows):
    result = Counter()
    for row in rows:
        result.update(row)
    return result


def tables(groups, withheld, extras):
    n = len(groups["旁观"])
    now = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M")
    lines = [
        "# 玩家干预对六人社区的影响",
        "",
        f"{now}（上海时间）。每组取相同的种子 0 至 {n - 1}。调用独立网页的 ASGI 接口和本地策略，"
        "每次请求都从本次临时存档恢复。仅在新建会话时控制种子，不直接改剧情事实或跳节点。"
        "操作发生时只使用网页可见信息，结束后才核对本局事件中谁确实读到了哪条消息。",
        "",
        "## 玩家怎样行动",
        "",
        "各组都让新人自行点播，接笔后第 1、6、12、18、32、43 步按顺序尝试以下灰字。"
        "若没有草稿，先干预该人的画面。离场者跳过，追索期间顺延，每次进屋耗四步。"
        "新人被踢就拍一次门。持笔 21 步后重读会话并检查一致性。进楼时若已获同意，"
        "走见面和归位。其他局记到进楼为止，未把追逐结果预设成送达、抓获或失败。",
        "",
    ]
    for name, plan in PLANS.items():
        names = {
            "27": "27",
            "cheese": "芝士",
            "xiaoman": "小满",
            "night": "夜航",
            "newcomer": "新人",
        }
        if name == "响应质疑":
            lines.append(
                "- **响应质疑**　与分头查证配对。只有新人亲自删掉“那你把我这边的写字声再停一下”时，才提前用掉第六次干预。先等写字声恢复，再依他要求停声，随即再递一次交笔请求。未出现这句就照原时序执行。如果第六次才触发要求，不追加操作。"
            )
            continue
        steps = "，".join(f"给{names[person]}写「{text}」" for person, text in plan)
        lines.append(f"- **{name}**　" + (steps or "不干预谈话。"))
    lines.extend(
        [
            "",
            "## 送达和查证",
            "",
            "| 策略 | 已发灰字 | 当事人收到 | 有回应 | 干预画面 | 常驻查证 | 证词发出 | 新人读到证词 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    totals = {name: total(rows) for name, rows in groups.items()}
    for name, c in totals.items():
        lines.append(
            f"| {name} | {c['submitted']} | {c['delivered']} | {c['responded']} | {c['offsets']} | {c['checked']} | {c['testified']} | {c['witness_read']} |"
        )
    lines += [
        "",
        "## 结盟与交笔",
        "",
        "| 策略 | 邀约已读/已发 | 承诺已读/已发 | 多人承诺局 | 暗号发出 | 承诺者听见 | 退网人次 | 踢出后重连 | 进楼局 | W2 归位局 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, c in totals.items():
        lines.append(
            f"| {name} | {c['ask_read']}/{c['asks']} | {c['promise_read']}/{c['promise']} | {c['multiple']} | {c['called']} | {c['heard']} | {c['exits']} | {c['reconnect']}/{c['kick']} | {c['arrived']} | {c['offered']} |"
        )
    lines.extend(
        [
            "",
            "## 主动回应还是碰巧停声",
            "",
            "| 策略 | 要求第二证人 | 已读两人证词 | 新人要求停声 | 有意停声回应 | 通过停声核验 | 为开输入框而停声 | 碰巧停声后交笔 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for name, row in totals.items():
        lines.append(
            f"| {name} | {row['requires_second']} | {row['two_witnesses']} | {row['challenge']} | {row['deliberate']} | {row['verified']} | {row['incidental']} | {row['coincidence']} |"
        )
    pairs = list(zip(groups["分头查证"], groups["响应质疑"]))
    prompted = [(base, reactive) for base, reactive in pairs if base["challenge"]]
    divergent = sum(
        base != reactive for base, reactive in pairs if not base["challenge"]
    )
    lines.extend(
        [
            "",
            f"分头查证的 {len(prompted)} 个种子实际出现求证。对应的基线交笔 {sum(base['offered'] for base, _ in prompted)} 局，"
            f"读到要求就回应时交笔 {sum(reactive['offered'] for _, reactive in prompted)} 局。没有触发要求但两组汇总不同的种子有 {divergent} 个。",
            "碰巧停声仅表示新人在要求后又遇到一次脚本自动开的输入框。是否算按约完成取决于剧情当时的实际判断。",
        ]
    )
    repeats = total(extras["repeat"])
    replies = total(extras["respond"])
    lines += [
        "",
        "### 最后一次递话以后才收到要求",
        "",
        f"响应质疑组里，{replies['games']} 局在用完第六条灰字后才首次收到要求。用相同种子和相同前六步另跑两遍。"
        "等原来的停声结束，趁新人要求核验的草稿仍有效，两边都再递同一句交笔请求。只给其中一组额外停一次写字声。",
        "",
        "| 控制条件 | 成功递出第七句 | 停声核验通过 | 主动交笔并归位 |",
        "| --- | --- | --- | --- |",
        f"| 只重复请求 | {repeats['bonus']} | {repeats['verified']} | {repeats['offered']} |",
        f"| 先回应，再重复请求 | {replies['bonus']} | {replies['verified']} | {replies['offered']} |",
        "",
        "这两组只检查晚到的要求，不计入六组共同预算结果。",
    ]
    all_runs = total(totals.values())
    c = total(withheld)
    lines += [
        "",
        "承诺已读指新人看到了对方承诺。暗号已听见按曾经答应过的人统计，"
        "当事人可能反悔。退网人次包含芝士自己偷跑。提交、看见、承诺和行动分别计数。"
        "单局可以多次发言，并非每一列都以局为单位。",
        "",
        "## 对照与异常",
        "",
        f"- 共 {all_runs['games']} 局，{all_runs['case']} 局同时发生查证、暗号与退网。"
        f"查证前发证词 {all_runs['uncorroborated']} 次，未读任何证词却达成说服 {all_runs['met_without_witness']} 局。"
        f"120 步未收束 {all_runs['timeout']} 局。中途重读比对通过 {all_runs['resumes']} 局。",
        f"- 旁观组有 {len(withheld)} 局被踢。相同种子重新运行并且不拍门，重连 {c['reconnect']} 局，死局 {c['expired']} 局。",
    ]
    for left, right in [
        ("分头查证", "只劝新人"),
        ("保住芝士再查", "分头查证"),
        ("阻止退网", "旁观"),
        ("响应质疑", "分头查证"),
    ]:
        delta = [
            a["offered"] - b["offered"] for a, b in zip(groups[left], groups[right])
        ]
        diff = sum(a["exits"] - b["exits"] for a, b in zip(groups[left], groups[right]))
        lines.append(
            f"- 同一种子把“{right}”换成“{left}”，新增 {delta.count(1)} 局主动交笔，失去 {delta.count(-1)} 局，合计退网人次变化 {diff:+d}。"
        )
    lines += [
        "",
        "## 解释边界",
        "",
        "这是一组固定时序、固定措辞的合成操作。不同策略既会改变角色看到的内容，也会占用调度机会。"
        "不能把全部差异归于某一个词。送达统计到已读事件和真实执行的交笔。"
        "没有经过三维寻路和跑图的对局，无法推算笔仙最终拿到笔的概率。",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--games", type=int, default=24)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    doc = tables(*asyncio.run(collect(args.games)))
    if args.write:
        Path(__file__).with_name("STRATEGIES.md").write_text(doc, encoding="utf-8")
    else:
        print(doc)
