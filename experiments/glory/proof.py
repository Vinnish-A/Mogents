"""Controlled histories for the community experiments, built through legal actions."""

from mogents import glory
from mogents.monet_contract import glory_view

NEW = "newcomer"
CLIPS = {"27": (868,), "cheese": (868,), "night": (412,), "xiaoman": (412, 655)}
QUESTIONS = ("old_pen", "inside")


def play(g, who, kind, **labels):
    options = glory_view(g, who)["actions"]
    i = next(
        i
        for i, o in enumerate(options)
        if o["kind"] == kind and all(o.get(k) == v for k, v in labels.items())
    )
    g.commit(who, dict(index=i, text=options[i]["text"]))
    g.advance()
    return options[i]["text"]


def questions(g, keys=QUESTIONS):
    for key in keys:
        play(g, NEW, "question", proof=key)
        play(g, "momo", "reply")


def offer(g, actor):
    text = play(g, NEW, "dm", target=actor, pact=True)
    g.read(actor, NEW)
    return text


def send_clip(g, actor, day):
    if f"watched:{day}" not in g.facts[NEW]:
        play(g, NEW, "question", unlock=day)
        play(g, NEW, "inspect", replay=day)
    play(g, NEW, "dm", target=actor, clip=day)
    g.read(actor, NEW)


def verify(g, actor):
    g.read(actor, "box")
    for day in CLIPS[actor]:
        send_clip(g, actor, day)
        play(g, actor, "inspect", verify=day)


def eligible(g, actor):
    return any(a["kind"] == "promise" for a in glory_view(g, actor)["actions"])


def agreement(g, actor):
    """Start a withdrawal test only after the resident actually agreed."""
    verify(g, actor)
    invite = offer(g, actor)
    assert eligible(g, actor)
    view = glory_view(g, actor)
    choice = glory._local(view)
    assert view["actions"][choice["index"]]["kind"] == "promise"
    g.commit(actor, choice)
    g.advance()
    g.read(NEW, actor)
    return invite, choice["text"]


def breach(g, actor):
    """A separately adjudicated false account takes these threshold fixtures below 60."""
    from mogents.monet_contract import GLORY_NAMES

    g.emit(NEW, "dm", "她在原话里说过具体门牌。", actor)
    g.read(actor, NEW)
    g.register_dm(actor, g.events[-1]["id"], "false_" + GLORY_NAMES[actor])
    play(g, actor, "dm", withdrawal=True)
