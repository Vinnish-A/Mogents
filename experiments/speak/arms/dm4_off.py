"""Production, but the merged call does not think on act IV DMs (persuasion)."""
import bench

_understand = bench.dialogue.understand


async def understand(current, actor, channel, *args, **kw):
    args = list(args)
    if channel.startswith("dm:") and current.session.stage()["act"] == "IV":
        args[4] = None  # effort
    return await _understand(current, actor, channel, *args, **kw)


bench.dialogue.understand = understand
