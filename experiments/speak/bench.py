"""Speech bench: wires an arm into the real Mogents turn pipeline at Monet checkpoints.

An arm is experiments/speak/arms/<name>.py and may define any of:

    DECIDE_TIMEOUT = 2.4              # seconds allowed for decide()
    REVIEW = False                    # only meaningful before the review call was removed from production
    async def decide(t: Turn) -> dict # classify the player's line; return the classifier dict
                                      # ({"choice": ...} plus fields the prompt asks for). Anything else you
                                      # put in t.draft survives into speak() of the same turn.
    async def speak(t: Turn) -> dict  # return {"line": str, "react": str, "memory": str}; line "" = stay silent.

Missing hooks fall back to production code; an arm with no hooks is the baseline.
Monet still applies decisions; the bench still runs the production local checks on the line and
records it. If a local check rejects the line, speak() is called again with t.data["重写"] set.
Use t.llm(...) for every model call so time and tokens are counted.
"""
import asyncio, contextvars, importlib.util, json, os, sys, tempfile, time
from dataclasses import dataclass, field
from pathlib import Path

os.environ.setdefault("MOMO_STATE", tempfile.mkdtemp(prefix="speakx-"))
os.environ.setdefault("MOMO_SCRIPT", "/mnt/f/Momo/Monet/scripts/momo")
os.environ.setdefault("MOMO_SECRETS_PATH", "/mnt/f/Momo/config/secrets.toml")
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), os.environ.get("MOGENTS_ROOT", "/mnt/f/Momo/Mogents"), "/mnt/f/Momo/Monet", "/mnt/f/Momo/server", "/mnt/f/Momo/tools/playtest/real"]

from mogents import monet_contract as mc, turns, dialogue, critical  # noqa: E402
from mogents.llm_client import MinimalLLMClient  # noqa: E402

METER = contextvars.ContextVar("meter", default=None)   # list of call records for the current turn
TURN = contextvars.ContextVar("turn", default=None)     # dict shared across one player turn
LABEL = contextvars.ContextVar("label", default="")
ARM = None
_chat = MinimalLLMClient.chat
_ask = dialogue.ask
_speak = dialogue.speak
_classify = critical.classify
_decide = critical.decide


class Capture(BaseException):
    def __init__(self, system, data):
        self.system, self.data = system, data


CAPTURE = contextvars.ContextVar("capture", default=False)


def metered_chat(self, **kw):
    t = time.perf_counter()
    r = _chat(self, **kw)
    m = METER.get()
    if m is not None:
        m.append(dict(label=LABEL.get(), ms=round((time.perf_counter() - t) * 1000), p=r.metrics.prompt_tokens,
                      c=r.metrics.completion_tokens, r=r.metrics.reasoning_tokens, cached=r.metrics.cached_tokens))
    return r


async def call_llm(system, data, *, effort=None, temperature=0.7, max_tokens=None, json_mode=True, label="call", timeout=15):
    """One model call. effort None = thinking off; "low" | "medium" | "high" = thinking on.
    data may be a dict (sent as JSON) or a string. Returns parsed JSON (json_mode) or text."""
    LABEL.set(label)
    user = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    async with asyncio.timeout(timeout), dialogue.SEM:
        r = await asyncio.to_thread(dialogue.client().chat, system_prompt=system, user_prompt=user,
                                    temperature=temperature, max_tokens=max_tokens, json_mode=json_mode,
                                    disable_thinking=effort is None, effort=effort)
    if not json_mode:
        return r.content
    out = json.loads(r.content)
    if not isinstance(out, dict):
        raise ValueError("expected object")
    return out


@dataclass
class Turn:
    room: object
    actor: str
    channel: str
    text: str
    node: str
    act: str
    system: str = ""        # production prompt for this stage (classifier or speech)
    data: dict = field(default_factory=dict)  # production material for this stage
    options: dict = field(default_factory=dict)  # decide(): allowed choices -> meaning
    decision: str = ""      # speak(): Monet's decision name
    task: str = ""          # speak(): what the plot needs this line to carry, may be ""
    draft: dict = field(default_factory=dict)  # per-turn scratch shared between decide() and speak()

    async def llm(self, system, data, **kw):
        return await call_llm(system, data, **kw)

    @property
    def session(self):
        return self.room.session


def turn_scratch():
    t = TURN.get()
    if t is None:
        t = {}
        TURN.set(t)
    return t


async def ask(system, data, timeout=4.8, *, speech=False, **kw):
    if CAPTURE.get():
        raise Capture(system, data)
    st = turn_scratch()
    if speech and "speak" in st:
        t = st["speak"]
        if "重写" in data:
            t.data = data
        out = await ARM.speak(t)
        out.setdefault("react", "none")
        out.setdefault("memory", "")
        out["action"] = data.get("动作决定", "")
        return out
    review = getattr(dialogue, "REVIEW", None)
    if not speech and system is review and not getattr(ARM, "REVIEW", False):
        return {"ok": True, "assumed": False, "unauthorized": False}
    LABEL.set("merged" if speech and "判断材料" in data else "speech" if speech else "review" if system is review else "classify")
    return await _ask(system, data, timeout, speech=speech, **kw)


async def capture(fn, *a, **kw):
    tok = CAPTURE.set(True)
    try:
        await fn(*a, **kw)
    except Capture as c:
        return c.system, c.data
    finally:
        CAPTURE.reset(tok)
    return None, None


async def decide(room, actor, channel, text, events, *, paid=False):
    st = turn_scratch()
    st["who"] = (room, actor, channel, text)
    return await _decide(room, actor, channel, text, events, paid=paid)


async def classify(data, **kw):
    if not hasattr(ARM.arm, "decide"):
        if hasattr(ARM.arm, "speak"):
            # An arm that only rewrites speech is compared against a plain classifier call.
            kw = {}
        return await _classify(data, **kw)
    system, data = await capture(_classify, data)
    st = turn_scratch()
    room, actor, channel, text = st["who"]
    stage = room.session.stage()
    t = Turn(room, actor, channel, text, stage["node"], stage["act"], system=system, data=data,
             options=data["选项"], draft=st.setdefault("draft", {}))
    return await ARM.decide(t)


async def speak(current, actor, channel, **kw):
    if not hasattr(ARM.arm, "speak"):
        return await _speak(current, actor, channel, **kw)
    st = turn_scratch()
    # Capturing runs production speak() up to its first call, which would consume the merged draft.
    kept = current.draft
    system, data = await capture(_speak, current, actor, channel, **kw)
    current.draft = kept
    if system is None:
        return await _speak(current, actor, channel, **kw)
    stage = current.session.stage()
    t = Turn(current, actor, channel, data.get("新消息", ""), stage["node"], stage["act"], system=system, data=data,
             decision=kw.get("decision") or kw.get("intent") or "", task=kw.get("task", ""),
             draft=st.setdefault("draft", {}))
    first = await ARM.speak(t)
    if not first.get("line"):
        return dict(line="", react="none", action=kw.get("action", ""), memory="", silent=True)
    first_used = [False]
    prev = st.get("speak")
    st["speak"] = t

    async def preset(tt):
        if not first_used[0]:
            first_used[0] = True
            return dict(first)
        return await ARM.arm.speak(tt)

    t.__dict__["_arm_speak"] = preset
    try:
        return await _speak(current, actor, channel, **kw)
    finally:
        if prev is None:
            st.pop("speak", None)
        else:
            st["speak"] = prev


class _ArmView:
    """Routes the retry path through the preset first answer."""

    def __init__(self, arm):
        self.arm = arm

    def __getattr__(self, k):
        return getattr(self.arm, k)

    async def speak(self, t):
        fn = t.__dict__.get("_arm_speak")
        return await (fn(t) if fn else self.arm.speak(t))


def install(name):
    global ARM
    spec = importlib.util.spec_from_file_location("arm_" + name, HERE / "arms" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ARM = _ArmView(mod)
    MinimalLLMClient.chat = metered_chat
    # One player never has more than a few calls in flight; the bench runs many players, so keep enough warm sockets.
    shared = MinimalLLMClient(dialogue.load_llm_config(), pool_size=32)
    dialogue.client = lambda: shared
    dialogue.ask = ask
    dialogue.speak = speak
    critical.decide = decide
    critical.classify = classify
    timeout = getattr(mod, "DECIDE_TIMEOUT", 2.4)

    class _Async:
        def __getattr__(self, k):
            return getattr(asyncio, k)

        @staticmethod
        def timeout(s):
            return asyncio.timeout(timeout if s == 2.4 else s)

    critical.asyncio = _Async()
    return mod
