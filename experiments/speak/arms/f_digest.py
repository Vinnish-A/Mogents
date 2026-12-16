"""F-digest: same as f_mono (classifier + noise fast path + inner monologue, no review), but the speech
material is compressed locally into a short "此刻要点" text instead of the full JSON package:
recent exchanges, the latest overheard lines, facts / judgement / plot task as one-liners."""
from arms import f_common as F

DECIDE_TIMEOUT = 6
REVIEW = False

NOTE = "\n材料是一段“此刻要点”文字，不是 JSON。照上面的要求只返回 JSON 对象。"


async def decide(t):
    return await F.decide(t)


async def speak(t):
    if F.silent_turn(t):
        return dict(line="", react="none", memory="")
    out = await t.llm(t.system + F.MONO + NOTE, F.digest(t), temperature=0.7, label="speech")
    return F.finish(t, out)
