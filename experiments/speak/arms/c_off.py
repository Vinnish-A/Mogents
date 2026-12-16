"""C-off: c_low prompt and flow with thinking off, to separate the prompt effect from the thinking effect."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("c_low_base", Path(__file__).with_name("c_low.py"))
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)

DECIDE_TIMEOUT = 14
EFFORT = None


async def decide(t):
    return await base.run(t, EFFORT)


speak = base.speak
