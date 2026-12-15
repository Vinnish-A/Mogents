"""Live-room dialogue, moderation and model output rules."""

from __future__ import annotations

import asyncio
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import time

from . import usage
from .voice import speech_prompt
from .config import load_llm_config
from .corpus_hook import PROFANITY

from .llm_client import MinimalLLMClient


from .questions import leaks_solution

DATA = Path(__file__).with_name("data")
SEM = asyncio.Semaphore(int(os.environ.get("MOMO_LLM_CONCURRENCY", "96")))


@lru_cache(maxsize=1)
def client() -> MinimalLLMClient:
    return MinimalLLMClient(load_llm_config())


def _profanity():
    d = PROFANITY
    words = [w.lower() for g in d.get('groups', []) if g.get('category') != 'mild' for w in g.get('words', []) if len(w) >= 2]
    return tuple(words), tuple(d['not'])


PROFANE_WORDS, PROFANE_NOT = _profanity()


def profane_hit(text):
    t = (text or '').lower()
    for w in PROFANE_NOT:
        t = t.replace(w, '')
    return any(w in t for w in PROFANE_WORDS)


