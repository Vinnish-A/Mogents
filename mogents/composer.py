"""灰字只读正在输入的那个窗口，既不替玩家发送，也不写入人物记忆。"""
from . import dialogue

PEN = (dialogue.DATA / "composer.md").read_text(encoding="utf8")


async def suggest(session, card, channel, rows, before):
    data = dict(窗口=channel, 最近对话=rows, 上次写过=before)
    try:
        result = await dialogue.ask(dialogue.speech_prompt(card + "\n" + PEN), data, timeout=10, speech=True)
    except Exception as exc:
        dialogue.log.warning("composer unavailable error=%s", type(exc).__name__)
        return ""
    line = result.get("line")
    if not dialogue.acceptable(line, session):
        return ""
    line = line.strip()
    if line in before or line.startswith(("/", "／")) or any(line == row["内容"] for row in rows):
        return ""
    return line
