"""Offline counterfactual. The policy can only choose an action already in this view."""

from __future__ import annotations

from dataclasses import dataclass, field
import re

from mogents import glory
from mogents.monet_contract import GLORY_NAMES

ASK = "你先花积分试个比心，别在公屏提我。"
BACK_OUT = "刚才说的不算了"


@dataclass
class Commitments:
    """One actor's observations. No access to the game, seed, other views or true intents."""

    asked_before_payment: bool = False
    saw_order: bool = False
    asked_for_privacy: bool = False
    named_in_public: bool = False
    asked_to_distract: bool = False
    invitation_matches_plan: bool = False
    saw_kick: bool = False
    departures: set = field(default_factory=set)
    saw_return: bool = False
    last_gray: str = ""

    def observe(self, actor, event):
        speaker, channel, recipient, line = (
            event[k] for k in ("actor", "kind", "target", "text")
        )
        if channel == "gray":
            self.last_gray = line
        elif channel == "dm" and speaker == actor and recipient == "newcomer":
            if (
                re.search(r"(?:点|试).{0,7}(?:比心|动作|点播)", line)
                and not self.saw_order
            ):
                self.asked_before_payment = True
            if re.search(r"别.{0,7}(?:提我|说我|点我名)", line):
                self.asked_for_privacy = True
            if actor == "cheese" and re.search(
                r"跟她说|看会儿别处|低头.*喊我|让她看", line
            ):
                self.asked_to_distract = True
        elif channel == "dm" and speaker == "newcomer" and recipient == actor:
            if self.asked_to_distract and "想走" in line and "救我" in line:
                self.invitation_matches_plan = True
        elif channel == "kick" and speaker == "newcomer":
            self.saw_kick = True
        elif channel == "order" and speaker == "newcomer":
            self.saw_order = True
        elif channel == "public" and speaker == "newcomer":
            if self.asked_for_privacy and GLORY_NAMES[actor] in line:
                self.named_in_public = True
        elif channel == "exit":
            self.departures.add(speaker)
        elif channel == "relogin" and speaker in self.departures:
            self.saw_return = True


def remember(view, short):
    record = Commitments()
    events = list(glory._perceptions(view["actor"], view["events"]))
    # Drop old evidence only in the ablation. Use the same policy and action set.
    # The compared decisions concern old requests and conduct, not inferred intentions.
    for event in events[-18:] if short else events:
        record.observe(view["actor"], event)
    return record


def proposal(view, index):
    return {"index": index, "text": view["actions"][index]["text"]}


async def decide(view, policy):
    local = await glory.propose(view, mode="local")
    if policy == "local":
        return local
    assert policy in ("short", "durable")
    actor, options = view["actor"], view["actions"]
    selected = options[local["index"]]
    if actor in ("newcomer", "momo"):
        return local
    info = remember(view, policy == "short")
    # Cheese was counting on the newcomer to keep the host busy.
    threatened = (
        info.named_in_public or info.saw_return or (actor == "cheese" and info.saw_kick)
    )

    def pick(predicate):
        return proposal(view, next(i for i, a in enumerate(options) if predicate(a)))

    if selected["kind"] == "promise" or selected.get("decline"):
        # The old request is cheap. The public order costs real points. 27 may
        # also take the initiative after seeing the newcomer take a risk alone.
        debt = info.saw_order and (info.asked_before_payment or actor == "27")
        opportunity = actor == "cheese" and info.invitation_matches_plan
        help_out = (debt or opportunity) and not threatened
        if help_out and any(a["kind"] == "promise" for a in options):
            return pick(lambda a: a["kind"] == "promise")
        return pick(lambda a: a.get("decline"))

    if selected["kind"] == "edit":
        tag = await glory.interpret(info.last_gray, mode="local")
        if tag in ("protect", "delay"):
            # A warning can be worth acting on, even from a source I do not trust.
            # A return of the account is observable, its owner's condition isn't.
            if not threatened:
                return pick(lambda a: a["kind"] == "reject")
    return local
