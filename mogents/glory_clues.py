"""Infer a route from the newcomer's own observations, without a game or script."""

import re


def infer(events, worn):
    # The dates and account names come from the playback, including day zero.
    timeline = {}
    ranking = []
    destination = None
    for event in events:
        if event["actor"] != "newcomer" or event["kind"] != "inspect":
            continue
        text = event["text"]
        if text.startswith("亲密度榜  "):
            ranking = text.removeprefix("亲密度榜  ").split(" / ")
        elif match := re.fullmatch(
            r"第 0 天 · 试播　(\S+)　(\?:\?\?|0[1-6]:\d\d)", text
        ):
            account, duration = match.groups()
            timeline[0] = account
            if duration != "?:??":
                destination = int(duration.replace(":", ""))
        elif match := re.fullmatch(r"第 (\d+) 天 · (\S+)　.+", text):
            timeline[int(match[1])] = match[2]
    digits = None
    if (
        len(timeline) == len(set(timeline.values())) == 4
        and 0 in timeline
        and all(ranking.count(name) == 1 for name in timeline.values())
    ):
        digits = "".join(str(1 + ranking.index(timeline[d])) for d in sorted(timeline))
        if sorted(digits) != list(worn):
            digits = None
    return {"destination": destination, "digits": digits}
