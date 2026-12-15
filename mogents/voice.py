"""Speech instructions. Only project static card text here, never player input or replies."""

from pathlib import Path

VOICE = (
    Path(__file__).with_name("data").joinpath("voice.md").read_bytes().decode("utf-8")
)


def speech_prompt(task: str) -> str:
    return VOICE + "\n\n" + task


def stage_instructions(card: str, shared: str) -> str:
    """Keep Monet's world, privacy, input boundary, output shape and stage behaviour."""
    world = shared[shared.index("二、世界事实") :]
    world = world.replace("自然短句", "台词").replace("2 条短句", "2 条")
    body = card.removeprefix(shared)
    return (
        "全程不开麦，只在聊天框随手打字。\n"
        + world
        + (
            body.replace(
                "说话用连贯自然的中文短句（需要停顿正常打逗号或拆成两条，绝不用空格代替逗号，也绝对禁止复述对方名字或说『笔仙』二字）。",
                "绝对禁止复述对方名字或说『笔仙』二字。",
            )
            .replace(
                "，说话保持连贯自然的单句口语，严禁复述动作名加空格（禁止写『太空步 我试试』『行 就比划两下』）",
                "",
            )
            .replace("说话极简自然，", "")
            .replace("单句 3 到 11 个字，连贯短促冰冷。", "")
            .replace("只回几个字到半句话。", "")
            .replace("一句短回复", "回复")
            .replace("只回一句短话，", "回复")
        )
    )


def room_instructions(cards: dict[str, str]) -> dict[str, str]:
    """Select the dialogue tasks from the legacy cards, omitting their typing lessons."""
    p = dict(cards)
    p["her"] = (
        "\n".join(
            line
            for line in p["her"].splitlines()
            if not line.startswith(
                ("- 多数时候很短", "- 顺嘴的：", "- 隔五六条", "- 长的那句", "- 不打～")
            )
        )
        .replace("很短、很冷", "很冷")
        .replace("，或者只打「……」", "")
    )
    p["persona"] = "\n".join(
        line
        for line in p["persona"].split("你不会这样说话")[0].splitlines()
        if not line.startswith(
            (
                "你平时怎么打字",
                "- 一条弹幕一句话",
                "- 陈述句句末",
                "- 你不用",
                "- 大概十条",
            )
        )
    )
    p["persona"] = (
        p["persona"].replace("很短的反击", "反击").replace("短短回一句", "回一句")
    )
    p["npc"] = "\n".join(
        line.replace("话短，", "").replace("，不用表情符号，不打～和捏", "")
        for line in p["npc"].splitlines()
        if not line.startswith(("- 几个字到半句话", "- 打错字"))
    )
    p["regs"] = (
        "\n".join(
            line
            for line in p["regs"].splitlines()
            if not line.startswith(("- 弹幕：几个字", "- 不用～"))
        )
        .replace("回他也就一两个字，或者不回", "可以不回")
        .replace("、半句话、", "、")
        .replace("，半句，", "，")
    )
    p["crowd"] = (
        p["crowd"]
        .replace("每条最多 12 个字，很多只有三五个字。", "")
        .replace(
            "不用表情符号和颜文字，不打～，不用引号和书名号，优先一句连贯说完，确需停顿正常打逗号（严禁用空格代替逗号），句末不打句号。",
            "",
        )
    )
    p["rules"] = p["rules"].replace("，每条一句话，最多 32 个字，多数很短", "")
    p["kind_extra"] = p["kind_extra"].replace("每条 2–20 字，", "")
    return p
