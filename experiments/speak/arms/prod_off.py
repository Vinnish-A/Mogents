"""Production with thinking off everywhere (the merged call never thinks)."""
import bench

_understand = bench.dialogue.understand


async def understand(*args, **kw):
    args = list(args)
    args[7] = None  # effort
    return await _understand(*args, **kw)


bench.dialogue.understand = understand
