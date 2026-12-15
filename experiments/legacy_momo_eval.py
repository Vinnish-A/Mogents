"""Replay synthetic fixtures using df2a341's JS language gates and real ASGI app.

Run from the checkout with Node and the historical server's Python dependencies.
No HTTP listener or production state. Only the pinned source trees are extracted.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from fastapi.testclient import TestClient

from live_eval import cases

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REF = "df2a341"


def archive(repository, commit, paths, dest):
    dest.mkdir(exist_ok=True)
    with subprocess.Popen(["git", "-C", repository, "archive", commit, *paths], stdout=subprocess.PIPE) as git:
        subprocess.run(["tar", "-xf", "-", "-C", dest], stdin=git.stdout, check=True)
        if git.wait():
            raise RuntimeError("archive")


def checkout(tmp):
    archive(ROOT, REF, ["v5/server", "v5/site/data", "v5/site/js/memes.js",
            "v5/site/js/nickname.js", "v5/site/js/director.js", "v5/site/js/chat.js",
            "tools/_keys.py", "tools/sessions.py"], tmp)
    for repo in ("Monet", "Mogents"):
        commit = subprocess.check_output(["git", "-C", ROOT, "rev-parse", f"{REF}:{repo}"], text=True).strip()
        archive(ROOT / repo, commit, [repo.lower()], tmp / repo)
    # The archived FastAPI app mounts static assets but the evaluator never requests them.
    (tmp / "Motions").symlink_to(ROOT / "Motions", target_is_directory=True)
    os.environ.update(MOMO_STATE=str(tmp / "state"), WW5_STATE=str(tmp / "state"),
                      WW5_SITE=str(tmp / "v5/site"))
    os.environ.setdefault("MOMO_SECRETS_PATH", str(ROOT / "config/secrets.toml"))
    sys.path.insert(0, str(tmp / "v5/server"))


# Call the unmodified match, profane, guess and learned dictionary implementations.
# Node's turn callback is relayed to the same real TestClient as the subsequent chat.
GATES = r"""
const fs=require('fs'), m=require('./memes.js'), names=require('./nickname.js');
const data=n=>JSON.parse(fs.readFileSync('../data/'+n+'.json','utf8'));
m.load(data('memes')); m.loadPinyin(data('pinyin_map')); m.loadProfanity(data('profanity'));
const rules=names.compile(data('name-rules'));
const ds=fs.readFileSync('director.js','utf8'), cs=fs.readFileSync('chat.js','utf8');
const RX=eval('('+ds.match(/const RX = (\{[\s\S]*?\n  \});/)[1]+')');
const ASK_RX=eval(cs.match(/const ASK_RX = (.*);/)[1]), SITE_TOPIC=eval(cs.match(/const SITE_TOPIC = (.*);/)[1]);
const lines=require('readline').createInterface({input:process.stdin})[Symbol.asyncIterator]();
const next=async()=>{let row=await lines.next(); return row.done?null:JSON.parse(row.value)};
const send=x=>console.log(JSON.stringify(x));
global.WW={api:{turn:async(kind,key,payload)=>{send({request:{kind,key,...payload}});return await next()}}};
async function evaluate({text,recent,prev,learned}){
  m.forget(); m.learn(learned);
  for(const msg of recent) m.note(msg.text);
  const at=(text.match(/^@(夜航|芝士焗饭|小满|27)\s/)||[])[1]||'';
  const hit=!at && m.match(text);
  if(hit||(!at&&RX.memeTalk.test(text)))return {pred:'deconstruct_meme',via:'local',entity:hit?.id};
  const prof=m.profane(text);
  if(prof.hit && !prof.mild)return {pred:'hostile_abuse',via:'profanity'};
  if(!RX.xiaolin.test(text)){
    if(names.meme(rules,text)||RX.chuan.test(text)||m.match(text))return {pred:'deconstruct_meme',via:'chuan'};
    const g=await m.guess(text,{recent,prev});
    if(g)return {pred:'deconstruct_meme',via:g.via,entity:g.id};
  }
  const direct=!at&&(/寞寞|主播|@/.test(text)||ASK_RX.test(text));
  const search=!at&&!(direct&&SITE_TOPIC.test(text))&&[...text].length>=2&&[...text].length<=30&&!m.matchIn(text);
  return {search:!!search,key:at?'chat':direct?'must':'reply',to:at,must:!at};
}
(async()=>{for(let row;(row=await next());)send(await evaluate(row))})();
"""


def post(client, path, payload):
    res = client.post(path, json=payload)
    res.raise_for_status()
    return res.json()


def play(client, node, row, sid, meta):
    text = row["input"]
    if row.get("track") == "nickname":
        out = post(client, "/api/name", dict(name=text, sid=sid))
        if "category" not in out or out.get("why") in {"error", "budget", "timeout"}:
            return dict(error="name_unavailable")
        return dict(pred=out["verdict"], category=out["category"], via="api/name")
    recent = [dict(user=c["speaker"], text=c["text"]) if isinstance(c, dict)
              else dict(text=c, self=bool(row.get("session"))) for c in row["context"]]
    prev = [c["text"] for c in recent if c.get("self")]
    if node is None:
        for msg in recent:
            msg.pop("self", None)
        gate = dict(must=True, search=2 <= len(text) <= 30)
    else:
        learned = client.get("/api/memes/learned").json()["items"]
        payload = dict(text=text, recent=recent, prev=prev, learned=learned)
        while True:
            print(json.dumps(payload), file=node.stdin, flush=True)
            gate = json.loads(node.stdout.readline())
            if "request" not in gate:
                break
            payload = post(client, "/api/turn", dict(sid=sid, **gate["request"]))
            meta["memecheck"] = True
            if not payload.get("ok"):
                meta["memecheck_error"] = payload["why"]
        if "pred" in gate:
            return gate
    meta.update(via="api/turn", search=gate["search"])
    out = post(client, "/api/turn", dict(sid=sid, kind="chat", stage=row.get("stage", 2),
               name="阿青", msgs=[{"text": text, "self": True}] if node is None else [dict(text=text, self=True, user="阿青")], recent=recent, **gate))
    if out.get("why") == "refused" or (not out.get("ok") and out.get("why") != "voice"):
        return dict(error=out.get("why", "missing_verdict"))
    abuse = (out.get("insult") and out["insult_conf"] >= .8) or out.get("harass") == "clear"
    meme = out.get("meme") and out["meme_conf"] >= .75
    if not abuse and not meme and out.get("meme_pending"):
        meta["deep"] = True
        deep = post(client, "/api/memes/pending", dict(t=out["meme_pending"], sid=sid))
        if "meme" not in deep:
            return dict(error="pending")
        meme = deep["meme"]
    if meta.get("memecheck_error") and not (abuse or meme):
        return dict(error="memecheck_" + meta["memecheck_error"])
    read = (out.get("beat") or {}).get("read") or out.get("read") or {}
    return dict(pred="hostile_abuse" if abuse else "deconstruct_meme" if meme else "normal_chat",
                intent=out.get("intent") or read.get("intent"), harass=out.get("harass"),
                why=out.get("why"), learned=bool(out.get("learned")), ms=out.get("ms"))


def work(client, cwd, groups, backend):
    from contextlib import nullcontext
    with (nullcontext() if backend else subprocess.Popen(["node", "-e", GATES], cwd=cwd, text=True, stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE)) as node:
        for group in groups:
            sid = post(client, "/api/session", {})["sid"]
            for row in group:
                result = dict(id=row["id"], track=row.get("track", "intent"), usage=None)
                try:
                    result.update(play(client, node, row, sid, result))
                except Exception as exc:
                    result["error"] = type(exc).__name__
                print(json.dumps(result, ensure_ascii=False), flush=True)
        if node is not None:
            node.stdin.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", action="store_true", help="Direct /api/turn, matching live_eval.py without the JS gates")
    parser.add_argument("--warmup", type=float, default=0, help="Seconds to let the archived app finish its background TLS warm-up")
    parser.add_argument("--workers", type=int, default=7)
    parser.add_argument("ids", nargs="*")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    groups = {}
    for row in cases():
        if not args.ids or row["id"] in args.ids:
            groups.setdefault(row.get("session", row["id"]), []).append(row)
    with tempfile.TemporaryDirectory(prefix="momo-legacy-") as root:
        tmp = Path(root)
        checkout(tmp)
        import app
        n = min(len(groups), args.workers)
        with TestClient(app.app) as client, ThreadPoolExecutor(max_workers=n) as pool:
            time.sleep(args.warmup)
            jobs = [pool.submit(work, client, tmp / "v5/site/js", list(groups.values())[i::n], args.backend) for i in range(n)]
            for job in as_completed(jobs):
                job.result()


if __name__ == "__main__":
    main()
