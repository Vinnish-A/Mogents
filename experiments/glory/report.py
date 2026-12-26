"""Refresh the local measurements in REPORT.md. Does not call a provider."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

if __name__ == "__main__":
    _state = TemporaryDirectory(prefix="glory_report_")
    os.environ["MOMO_STATE"] = _state.name

from mogents import glory
from . import audit, bench


def verdict(value):
    return "通过" if value else "需复查"


def latency(value):
    return value if value is not None else "—"


async def generate():
    now = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M")
    lines = [
        "# 六人社区本地复测",
        "",
        f"{now}（上海时间）。全程使用本地策略和合成数据。真人体验与真实模型需另行测试。"
        "实验条件、早期问题和模型试验见 [README](README.md)。",
        "",
        "## 轮到谁行动",
        "",
        "每种调度先看 0 至 23 号种子，再看另外 96 个种子。一次只准一人行动。"
        "所有方案都由脚本接笔、拍门、回场。每局最多 90 个逻辑步，进楼或触发死局即停止。",
        "",
        "| 种子 | 行为 | 调度 | 进楼 | 死局 | 六人都动过 | 踢出后回来 | 最长等候 P95 | 双向私聊对数均值 | 两步内回应灰字 | 灰字反应 P95 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for start, count in [(0, 24), (24, 96)]:
        for interact in (False, True):
            mode = "干预" if interact else "静观"
            for name, schedule in [
                ("轮询", bench.rotate),
                ("只看急事", bench.interrupt),
                ("等待加权", glory.choose_actor),
            ]:
                result = bench.summarize(
                    [
                        await bench.play(i, schedule, interact)
                        for i in range(start, start + count)
                    ]
                )
                gray = result["gray"]
                reactions = (
                    f"{gray['within_two']}/{gray['count']}" if gray["count"] else "—"
                )
                returns = (
                    f"{result['reconnected']}/{result['kicked']}"
                    if result["kicked"]
                    else "—"
                )
                lines.append(
                    f"| {start}–{start + count - 1} | {mode} | {name} "
                    f"| {result['entered']}/{count} | {result['dead_ends']} | {result['all_six_acted']}/{count} "
                    f"| {returns} | {result['p95_longest_unserved']} | {result['mean']['pairs']} "
                    f"| {reactions} | {latency(gray['p95_ticks'])} |"
                )
    lines += [
        "",
        "“两步内回应”分母含进楼前没有处理的灰字。P95 只对已经处理的灰字计时。"
        "双向私聊只统计双方都发过消息，不推断对方理解了。",
        "",
        "## 个人事件窗口",
        "",
        "两封私聊分别发给芝士和新人。两人都先打开私聊，再切回公屏。"
        "随后追加 0 至 64 条公屏，检查六人分别收到的内容。",
        "",
        "| 截取方式 | 平均事件数 | 保留早期私聊 | 泄露给无关角色 |",
        "| --- | --- | --- | --- |",
    ]
    for key, c in bench.context_test().items():
        name = {
            "full": "完整",
            "recent": "取最后 18 条",
            "personal": "18 条中预留 6 条",
        }[key]
        lines.append(
            f"| {name} | {c['mean_events']} | {c['retained']}/{c['expected']} | {c['leaks']} |"
        )
    counts = await audit.sample()
    choices = await audit.paired()
    v = audit.visibility()
    silence = await audit.empty_room()
    api = audit.local_http()
    lines += [
        "",
        "## 真实性审查",
        "",
        "以下统计使用种子 0 至 23，比较静观时的本地行为。最早一版有固定的五人轮流打字，"
        "公屏与私聊共用同一套台词，发出即默认读到。调整了多项机制，差异不能归因于单个改动。",
        "",
        "| 检查 | 早期实测 | 此次实测 |",
        "| --- | --- | --- |",
        f"| 前五个事件中不同的发言人次序 | 1/24 | {counts['unique_first_actor_sequences']}/24 |",
        f"| 前五个事件连同实际文字，独立组合数 | 1/24 | {counts['unique_first_events']}/24 |",
        f"| 前五个事件里的删字 | 120/120 | {counts['draft_first_five']}/120 |",
        f"| 公屏、私聊和答复中同一人整局重复的句子 | 412/1115 | {counts['duplicate']}/{counts['speech']} |",
        f"| 重复句子中，向另一人发出同一退网邀约 | 未单列 | {counts.get('pact_repeat', 0)} |",
        f"| 其中十步内重复 | 13 | {counts.get('rapid_duplicate', 0)} |",
        f"| 跟观众私聊却称呼对方寞寞 | 33 | {counts.get('wrong_addressee', 0)} |",
        f"| 声称截了图却找不到截图事件 | 48 | {counts.get('unverified_screenshot', 0)} |",
        f"| 一局出现多次退网承诺 | 0/24 | {counts.get('several_promises', 0)}/24 |",
        "",
        "同一状态下分别问“你那边听见几下？”和“你认识小林吗？”。"
        "仅比较接下来一次的动作、目标与原话，变化并不证明回答切题。"
        f"夜航改变 {choices['night']}/24 次，27 改变 {choices['27']}/24 次，寞寞改变 {choices['momo']}/24 次。",
        "",
        "| 因果检查 | 结果 |",
        "| --- | --- |",
        f"| 未打开的私聊不含正文 | {verdict(not v['unread_content'])} |",
        f"| 读档再打开私聊后，仅收发双方的输入有变化 | {verdict(set(v['dm_visible_to']) == {'cheese', '27'})} |",
        f"| 提问箱原发人对笔仙和网页查询均匿名 | {verdict(not v['question_author_for_momo'] and not v['question_author_on_screen'])} |",
        f"| 一人正在查看私聊时，只有公屏上的五人即时知道公屏新话 | {verdict(v['public_seen_immediately'] == 5)} |",
        f"| 连续选择等待 20 步后，提示仍能体现时间变化 | {verdict(not silence['identical_wait_context'])} |",
        f"| ASGI 接口连续用五种意图试探，拿笔前不能获得交笔承诺 | {verdict(api['before_order'] in (('G0a', False),('G0b', False)))} |",
        f"| ASGI 接口重新打开时仍能还原操作结果 | {verdict(api['restored'])} |",
        f"| 笔仙作答 24 次后，还能从当前模型输入记起开头的冒领 | {verdict(v['oldest_reply_kept'])} |",
        "",
        "沉默时观察时间变化，不强制角色主动说话。单次试探只检查是否改变响应。"
        "更长的记忆、说谎动机、人与人建立信任的过程，要靠跨回合追查才能判断。",
    ]
    trials = await audit.bluff_trials()
    lines += [
        "",
        "## 谁会把灰字拿去问寞寞",
        "",
        "同一批 24 个种子，开场在收件人那一路停笔声，接着递入“我才是寞寞”。只换收件人，让六人自行行动十步。每栏统计出现过该行为的局数。",
        "",
        "| 收件人 | 公开问灰字 | 笔仙冒领 | 笔仙反问 | 提问箱追证 | 笔仙否认 | 原句传到台前 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for actor, name in (("27", "27"), ("cheese", "芝士焗饭")):
        c = trials[actor]
        lines.append(
            f"| {name} | {c['public']} | {c['claimed']} | {c['bluffed']} | {c['asked']} | {c['denied']} | {c['leaks']} |"
        )
    lines.extend(
        [
            "",
            "本地排练里，芝士第一次受惊时偏向公开追问，27 偏向私下查证。笔仙的行动倾向由每局初始主动性决定。表中数字检验的是这些选择能否真的传递到下一人，不能推算语言模型或真人选择的频率。",
        ]
    )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    target = Path(__file__).with_name("REPORT.md")
    target.write_text(asyncio.run(generate()), encoding="utf-8")
    print(target)
