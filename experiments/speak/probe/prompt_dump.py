"""python probe/prompt_dump.py <node> <line> [<line> ...]

Plays the lines in order at a Monet checkpoint with the real model and prints
every prompt sent for the last line, plus each reply. For checking what a
speaker actually saw.
"""
import asyncio, json, os, sys, tempfile
os.environ.setdefault("MOMO_STATE", tempfile.mkdtemp(prefix="dump-"))
sys.path[:0] = ["/mnt/f/Momo/Mogents", "/mnt/f/Momo/Monet"]
from mogents import monet_contract as mc, turns  # noqa: E402
from mogents.llm_client import MinimalLLMClient  # noqa: E402

SEEN = []
_chat = MinimalLLMClient.chat


def chat(self, *a, **kw):
    out = _chat(self, *a, **kw)
    SEEN.append((kw.get("system_prompt"), kw.get("user_prompt"), out.content))
    return out


MinimalLLMClient.chat = chat


async def main(node, lines):
    room = mc.room("dump")
    room.session = mc.Session(mc.script(), 7)
    room.jump(node, mc.jump_graph())
    await room.finish_messages()
    room.reset_clock()
    for k, text in enumerate(lines):
        SEEN.clear()
        out = await turns.play(room, turns.Step(sid="dump", channel="public", text=text, message_id=f"d{k}"))
        print(f"\n### {text} → {out.get('speaker')}: {out.get('reply')} ({out.get('decision')})")
    for system, user, reply in SEEN:
        print("\n=== SYSTEM\n" + system + "\n=== USER\n" + json.dumps(json.loads(user), ensure_ascii=False, indent=1) + "\n=== REPLY\n" + reply)


asyncio.run(main(sys.argv[1], sys.argv[2:]))
