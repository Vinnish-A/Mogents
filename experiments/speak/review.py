"""Double review from tools/playtest/real/judge.py applied to checkpoint turns:
four content items (fail only when both reviews fail the same item) plus the 1-5 voice score (mean of two, >= 4 passes)."""
import json, os, time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import judge as J
from mogents.config import load_llm_config
from mogents.llm_client import MinimalLLMClient, extract_json_object

NAMES = {"public": "公屏", "qbox": "提问箱", "tablemate": "同桌"}


def ch(c):
    return NAMES.get(c, c.replace("dm:", "私聊/"))


def payload(r, line):
    hist = [f"{ch(h['ch'])} {h['who']}：{h['text']}" for h in r["history"]]
    # A reply sent as several messages is recorded once with newlines between them.
    for x in r["reply"] + ["\n".join(r["reply"])]:
        for j in range(len(hist) - 1, -1, -1):
            if hist[j].endswith("：" + x):
                hist.pop(j)
                break
    player = f"{ch(r['channel'])} 玩家：{r['text']}"
    if player not in hist[-3:]:
        hist.append(player)
    who = r["speaker"] or "?"
    return {
        "最近对话": hist[-24:],
        "本频道前文": [h for h in hist if h.startswith(ch(r["channel"]) + " ")][-12:],
        "同一人此前说过": [h for h in hist if f" {who}：" in h],
        "玩家输入": player,
        "待审句": f"{ch(r['channel'])} {who}：{line}",
        "直接回答": True,
    }


def judge_rows(rows, jobs=int(os.environ.get("JUDGE_JOBS", "6"))):
    # The judge stays on the model its rubric was calibrated with, whatever model is being tested.
    model = os.environ.get("JUDGE_MODEL", "deepseek-flash")
    cl = MinimalLLMClient(replace(load_llm_config(), timeout_sec=90, model=model), pool_size=jobs)

    def think(schema, prompt, body):
        resp = cl.chat(system_prompt=prompt, user_prompt=json.dumps(body, ensure_ascii=False),
                       temperature=0.5, max_tokens=None, disable_thinking=False)
        return schema.model_validate(extract_json_object(resp.content))

    def read(schema, prompt, body):
        return cl.chat_structured(schema, system_prompt=prompt, user_prompt=json.dumps(body, ensure_ascii=False),
                                  temperature=0, max_tokens=650)[0]

    def one(job):
        body, n = job
        for attempt in range(5):
            try:
                reasons = think(J.Reasons, J.PROMPT + J.ANGLES[n], body).model_dump()
                flags = read(J.Failures, J.READOUT, reasons).model_dump()
                voice = think(J.Voice, J.VOICE + J.VOICE_ANGLES[n], body).voice
                score = read(J.Score, J.VOICE_READOUT, {"voice": voice}).score
                return {k: (flags[k], reasons[k]) for k in J.ITEMS}, (score, voice)
            except Exception:
                time.sleep(3 * (attempt + 1))
        return None

    todo = [r for r in rows if r["reply"]]
    jobs_ = [(payload(r, "\n".join(r["reply"])), n) for r in todo for n in range(2)]
    with ThreadPoolExecutor(jobs) as pool:
        votes = list(pool.map(one, jobs_))
    for r, a, b in zip(todo, votes[::2], votes[1::2]):
        if a is None or b is None:
            r["judge"] = "error"
            continue
        (a, va), (b, vb) = a, b
        both = [k for k in J.ITEMS if a[k][0] and b[k][0]]
        split = [k for k in J.ITEMS if a[k][0] != b[k][0]]
        r["judge"] = "fail" if both else "dispute" if split else "pass"
        r["judge_items"] = both or split
        r["judge_why"] = {k: a[k][1] if a[k][0] else b[k][1] for k in (both or split)}
        r["voice"] = (va[0] + vb[0]) / 2
        r["voice_why"] = va[1] if va[0] <= vb[0] else vb[1]
