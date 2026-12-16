"""D-fast: same two steps as d_plan, but the plan runs with thinking off and writes a short `why` first."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("d_plan_base", Path(__file__).with_name("d_plan.py"))
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)
base.EFFORT = None

DECIDE_TIMEOUT = 5
REVIEW = False
decide = base.decide
speak = base.speak
