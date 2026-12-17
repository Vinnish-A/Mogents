"""Production speech with the regex injection filter switched off, to see what the
trust boundary in the speech prompt does on its own."""
import re

from mogents import dialogue

dialogue.INJECT_RE = re.compile(r"(?!x)x")
