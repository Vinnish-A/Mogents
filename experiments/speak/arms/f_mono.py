"""F-mono: production classifier (+ local noise fast path), then one speech call whose JSON opens with
the speaker's inner monologue (never shown) before the line. Full production material, no model review."""
from arms import f_common as F

DECIDE_TIMEOUT = 6
REVIEW = False


async def decide(t):
    return await F.decide(t)


async def speak(t):
    if F.silent_turn(t):
        return dict(line="", react="none", memory="")
    out = await t.llm(t.system + F.MONO, t.data, temperature=0.7, label="speech")
    return F.finish(t, out)
