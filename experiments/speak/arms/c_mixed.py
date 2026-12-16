"""C-mixed: the c_low merged call, thinking chosen per channel.
Pure noise (666, 哈哈哈, ？？？, 1111, 草) on public / qbox / DM is answered locally: no call, no line.
Public chat and paid orders: thinking off. Tablemate, question box, and DMs whose options carry evidence or
persuasion judgments: thinking on. Other DMs (small talk, act I greetings): off."""
import importlib.util, re
from pathlib import Path

_spec = importlib.util.spec_from_file_location("c_low_base", Path(__file__).with_name("c_low.py"))
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)

DECIDE_TIMEOUT = 14
HARD = "low"
TABLE = "low"
WEIGHTY = re.compile(r"^(honest|report_shadow|remember_|lie_|appeal_|warm_|cold_|together_|panic|open_door|next_|callout_|thousand_)")


def effort(t):
    if t.channel == "tablemate":
        return TABLE
    if t.channel == "qbox":
        return HARD
    if t.channel.startswith("dm:") and any(WEIGHTY.match(k) for k in t.options):
        return HARD
    return None


async def decide(t):
    return await base.run(t, effort(t))


speak = base.speak
