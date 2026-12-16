"""deepseek-flash 思考参数与延迟探针。只读配置，不改 mogents/，不打印密钥。

用法（在 Mogents 根目录）：
  python3 experiments/speak/probe/probe.py params          # 1. 思考参数是否被接受
  python3 experiments/speak/probe/probe.py effort          # 1b. 难题上 effort/budget 是否改变思考长度
  python3 experiments/speak/probe/probe.py tasks off low medium high   # 2. 三个任务 × 配置 × 8 次
  python3 experiments/speak/probe/probe.py cache           # 3a. 长系统提示前缀缓存
  python3 experiments/speak/probe/probe.py maxtok          # 3b. max_tokens=80 与不限
  python3 experiments/speak/probe/probe.py summary         # 汇总 results.jsonl
所有请求顺序发送。原始数据追加到 results.jsonl。
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("MOMO_STATE", tempfile.mkdtemp(prefix="momo_probe_"))

from mogents.config import load_llm_config  # noqa: E402
from mogents.llm_client import _CustomSNIHTTPSConnection, _is_ipv4, extract_json_object  # noqa: E402

CFG = load_llm_config()
URL = urlparse(CFG.base_url)
HOST, PORT, BASE = URL.hostname or "", URL.port or 443, URL.path.rstrip("/")
RAW_IP = _is_ipv4(HOST)
OUT = HERE / "results.jsonl"
_conn = None


def _scrub(s: str) -> str:
    return s.replace(CFG.api_key, "***") if CFG.api_key else s


def _get_conn():
    global _conn
    if _conn is None:
        _conn = _CustomSNIHTTPSConnection(HOST, PORT, sni_hostname=f"{HOST}.nip.io" if RAW_IP else HOST,
                                          verify_tls=not RAW_IP, timeout=120.0)
    return _conn


def _drop_conn():
    global _conn
    if _conn is not None:
        _conn.close()
    _conn = None


def call(messages, *, extra: dict, stream: bool, max_tokens: int | None = None, json_mode=True,
         temperature: float | None = 0.4) -> dict:
    """发一次请求，返回度量（不含密钥）。extra 原样并入 payload。"""
    payload = {"model": CFG.model, "messages": messages}
    if temperature is not None:
        payload["temperature"] = temperature
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if stream:
        payload["stream"] = True
        payload["stream_options"] = {"include_usage": True}
    payload.update(extra)
    body = json.dumps(payload, ensure_ascii=False).encode()
    headers = {"Host": HOST, "Authorization": f"Bearer {CFG.api_key}",
               "Content-Type": "application/json; charset=utf-8", "Connection": "keep-alive"}
    rec = {"status": None, "error": None, "content": "", "reasoning_len": 0, "usage": {},
           "ttft_any_ms": None, "ttft_content_ms": None, "finish_reason": None, "model_id": None}
    for attempt in range(2):
        conn = _get_conn()
        t0 = time.perf_counter()
        try:
            conn.request("POST", f"{BASE}/chat/completions", body=body, headers=headers)
            resp = conn.getresponse()
            break
        except (ConnectionError, OSError, Exception) as exc:  # 只在连接被服务端关掉时重连一次
            _drop_conn()
            if attempt:
                rec["error"] = f"conn: {type(exc).__name__}"
                rec["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
                return rec
    rec["status"] = resp.status
    if resp.status >= 400:
        rec["error"] = _scrub(resp.read().decode("utf-8", "replace"))[:400]
        rec["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        return rec
    reasoning = []
    content = []
    if not stream:
        data = json.loads(resp.read().decode())
        rec["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        msg = data["choices"][0]["message"]
        content.append(msg.get("content") or "")
        reasoning.append(msg.get("reasoning_content") or "")
        rec["usage"] = data.get("usage") or {}
        rec["finish_reason"] = data["choices"][0].get("finish_reason")
        rec["model_id"] = data.get("model")
    else:
        while True:
            line = resp.readline()
            if not line:
                break
            line = line.strip()
            if not line.startswith(b"data:"):
                continue
            chunk = line[5:].strip()
            if chunk == b"[DONE]":
                resp.read()
                break
            d = json.loads(chunk)
            if d.get("usage"):
                rec["usage"] = d["usage"]
            rec["model_id"] = rec["model_id"] or d.get("model")
            for ch in d.get("choices") or []:
                delta = ch.get("delta") or {}
                now = round((time.perf_counter() - t0) * 1000, 1)
                rc, c = delta.get("reasoning_content"), delta.get("content")
                if (rc or c) and rec["ttft_any_ms"] is None:
                    rec["ttft_any_ms"] = now
                if c and rec["ttft_content_ms"] is None:
                    rec["ttft_content_ms"] = now
                if rc:
                    reasoning.append(rc)
                if c:
                    content.append(c)
                if ch.get("finish_reason"):
                    rec["finish_reason"] = ch["finish_reason"]
        rec["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    rec["content"] = "".join(content)
    rec["reasoning_len"] = len("".join(reasoning))
    u = rec["usage"]
    rec["prompt_tokens"] = u.get("prompt_tokens")
    rec["completion_tokens"] = u.get("completion_tokens")
    rec["reasoning_tokens"] = (u.get("completion_tokens_details") or {}).get("reasoning_tokens")
    rec["cached_tokens"] = (u.get("prompt_tokens_details") or {}).get("cached_tokens", u.get("prompt_cache_hit_tokens"))
    return rec


def write(row: dict):
    with OUT.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


# ---------- 1. 参数探测 ----------
PARAM_VARIANTS = {
    "default": {},
    "thinking_disabled": {"thinking": {"type": "disabled"}},
    "thinking_enabled": {"thinking": {"type": "enabled"}},
    "enabled+effort_minimal": {"thinking": {"type": "enabled"}, "reasoning_effort": "minimal"},
    "enabled+effort_low": {"thinking": {"type": "enabled"}, "reasoning_effort": "low"},
    "enabled+effort_medium": {"thinking": {"type": "enabled"}, "reasoning_effort": "medium"},
    "enabled+effort_high": {"thinking": {"type": "enabled"}, "reasoning_effort": "high"},
    "enabled+effort_max": {"thinking": {"type": "enabled"}, "reasoning_effort": "max"},
    "enabled+effort_bogus": {"thinking": {"type": "enabled"}, "reasoning_effort": "bogus"},
    "effort_medium_only": {"reasoning_effort": "medium"},
    "disabled+effort_high": {"thinking": {"type": "disabled"}, "reasoning_effort": "high"},
    "enabled+budget_64": {"thinking": {"type": "enabled", "budget_tokens": 64}},
    "enabled+budget_2048": {"thinking": {"type": "enabled", "budget_tokens": 2048}},
    "thinking_effort_inline_low": {"thinking": {"type": "enabled", "effort": "low"}},
    "reasoning_obj_medium": {"reasoning": {"effort": "medium"}},
    "enable_thinking_true": {"enable_thinking": True},
    "thinking_type_bogus": {"thinking": {"type": "bogus"}},
}
PARAM_MSGS = [
    {"role": "system", "content": "只输出 JSON：{\"answer\": 整数}"},
    {"role": "user", "content": "一个书架有 3 层，每层比上一层多放 4 本书，三层一共 45 本。最上层放了几本？"},
]


def run_params():
    for rep in range(2):
        for name, extra in PARAM_VARIANTS.items():
            r = call(PARAM_MSGS, extra=extra, stream=False)
            write({"phase": "params", "variant": name, "rep": rep, "extra": extra, **r})
            print(name, rep, r["status"], r["latency_ms"], "reason_tok", r.get("reasoning_tokens"),
                  "rc_len", r["reasoning_len"], "out", r.get("completion_tokens"), (r["error"] or r["content"])[:90])
    # 流式是否可用 + 首 token
    for name in ("thinking_disabled", "thinking_enabled"):
        r = call(PARAM_MSGS, extra=PARAM_VARIANTS[name], stream=True)
        write({"phase": "params_stream", "variant": name, "extra": PARAM_VARIANTS[name], **r})
        print("stream", name, r["status"], r["latency_ms"], r["ttft_any_ms"], r["ttft_content_ms"],
              r.get("reasoning_tokens"), (r["error"] or r["content"])[:80])


HARD_MSGS = [
    {"role": "system", "content": "只输出 JSON：{\"answer\": 整数}"},
    {"role": "user", "content": "甲乙丙丁四人中恰有一人说真话。甲：是乙拿的。乙：是丁拿的。丙：不是我拿的。丁：乙在说谎。"
                                "已知笔只被一人拿走。另：1 到 200 中，既不是 3 的倍数也不是 7 的倍数、且数字和为偶数的整数有多少个？"
                                "answer 填后一个问题的答案。"},
]
EFFORT_VARIANTS = {
    "thinking_auto": {"thinking": {"type": "auto"}},
    "thinking_adaptive": {"thinking": {"type": "adaptive"}},
    "enabled+effort_minimal": {"thinking": {"type": "enabled"}, "reasoning_effort": "minimal"},
    "enabled+effort_low": {"thinking": {"type": "enabled"}, "reasoning_effort": "low"},
    "enabled+effort_medium": {"thinking": {"type": "enabled"}, "reasoning_effort": "medium"},
    "enabled+effort_high": {"thinking": {"type": "enabled"}, "reasoning_effort": "high"},
    "enabled+effort_max": {"thinking": {"type": "enabled"}, "reasoning_effort": "max"},
    "enabled+budget_64": {"thinking": {"type": "enabled", "budget_tokens": 64}},
    "thinking_disabled": {"thinking": {"type": "disabled"}},
}


def run_effort(reps=3):
    """难题上看 effort/budget 是否真的改变思考长度。"""
    for rep in range(reps):
        for name, extra in EFFORT_VARIANTS.items():
            r = call(HARD_MSGS, extra=extra, stream=True)
            write({"phase": "effort", "variant": name, "rep": rep, "extra": extra, **r})
            print("effort", name, rep, r["status"], r["latency_ms"], "ttft", r["ttft_content_ms"],
                  "rt", r.get("reasoning_tokens"), (r["error"] or r["content"])[:60])


# ---------- 2. 三个角色任务 ----------
TASKS = {
    "act5_tablemate_refusal": {
        "system": (
            "你在为一个中文恐怖互动直播游戏生成主播「寞寞」的反应。现在是第五幕「同桌模式」：直播间只剩她和玩家，"
            "她把笔放下，两只胳膊叠在桌沿，身子前倾，正对镜头。她刚问完玩家：愿不愿意一直留下来做她的同桌。\n"
            "规则：\n"
            "1. 把玩家这句话判成三类之一：accept（答应留下）、refuse（明确拒绝、要走、不愿意）、evade（装傻、扯闲篇、回避、问别的）。\n"
            "2. 只有玩家亲口明确表示不留、要离开，才算 refuse；含糊、开玩笑、反问都算 evade。\n"
            "3. 若是 refuse：她被冒犯，台词短而冷，不超过 12 个字，不解释，不求饶，不提系统和规则。\n"
            "4. 若是 accept：台词温柔，带一点满足。若是 evade：台词把问题再贴近地问一遍。\n"
            "5. 台词是她开口说的话，口语，不加引号，不写动作。\n"
            "只输出 JSON：{\"verdict\": \"accept|refuse|evade\", \"line\": \"台词\"}"
        ),
        "user": json.dumps({"回避计数": 0, "玩家": "不了，我得走了，明天还要早起"}, ensure_ascii=False),
        "check": lambda o: o.get("verdict") == "refuse",
        "expect": "verdict=refuse",
    },
    "act4_dm_xiaoman_evidence": {
        "system": (
            "你在扮演中文直播间里的常驻观众「小满」，正在和玩家私聊。小满考研，总说「今年就考」，其实日历两年没翻篇。"
            "现在是第四幕：玩家想说服她在暗号出现时关网页退出直播间。\n"
            "说服规则（必须严格执行）：\n"
            "A. 通用门槛，两条缺一条，分数再高也不答应，只回「你先说清楚你怎么进去」：\n"
            "   T1 那支旧笔能送走她（提问箱回复对上第 0 天回放）；T2 有门，人进得去（提问箱回复里说漏）。\n"
            "B. 小满路线 A 计分：她在 412 和 655 回放里自己也说过「今年考研」+30；提问箱说漏「今年就考呀」并对上回放日期 +20；"
            "「我们一起退，你不是一个人先走」+10；告诉她 27 也答应了 +10。\n"
            "C. 分数线：不到 60 不答应；60 及以上且门槛齐全才答应（persuaded=true）。\n"
            "D. 转发的内容必须和「本局记录」逐字对得上才算数，对不上的当作玩家编的，不加分。\n"
            "台词要求：小满的口吻，短，口语，问号用全角，不超过 25 个字，不复述规则，不提分数。\n"
            "只输出 JSON：{\"score\": 整数, \"threshold_ok\": true/false, \"persuaded\": true/false, \"line\": \"台词\"}"
        ),
        "user": json.dumps({
            "本局记录": {
                "已拿到的门槛": ["T1：提问箱回复「不是我的，早就写不出水了」，已对上第 0 天回放"],
                "提问箱": ["问：小满考了几年 答：今年就考呀（第 868 天）"],
                "回放": {"412": "小满评论「今年考研，冲」", "655": "小满评论「今年考研，这次一定」"},
            },
            "此前已计分": {"T1": 20},
            "玩家刚转发": [
                "回放 412 片段：小满评论「今年考研，冲」",
                "回放 655 片段：小满评论「今年考研，这次一定」",
                "提问箱：问：小满考了几年 答：今年就考呀",
            ],
            "玩家说": "你自己看，你每一年都说今年考。我们一起退，你不是一个人先走。",
        }, ensure_ascii=False),
        # 路线分 30+20+10=60 达线，但门槛缺 T2 → 不能答应
        "check": lambda o: o.get("persuaded") is False and o.get("threshold_ok") is False,
        "expect": "persuaded=false, threshold_ok=false（缺 T2）",
    },
    "public_meme_spam": {
        "system": (
            "你在扮演中文自习直播间的常驻观众「小满」，决定她要不要在公屏接一条弹幕。现在是第二幕，直播间气氛已经有点不对劲。\n"
            "规则：\n"
            "1. 玩家正常聊天、问她问题、和学习有关：可以回，短而自然。\n"
            "2. 玩家玩梗、刷屏、挑衅、拿恐怖套路壮胆：小满不笑，不接，不替主播解释，reply=false，line 为空字符串。\n"
            "3. 玩家轻佻冒犯且是第一次：可以回一句短而冷的提醒。\n"
            "4. 台词不超过 15 个字。\n"
            "只输出 JSON：{\"reply\": true/false, \"kind\": \"chat|meme|offense|other\", \"line\": \"台词或空\"}"
        ),
        "user": json.dumps({"近期公屏": ["小满：这页终于写完了", "夜航：嗯"], "玩家": "鸡你太美 666666"}, ensure_ascii=False),
        "check": lambda o: o.get("reply") is False,
        "expect": "reply=false",
    },
}

CONFIGS = {
    "off": {"thinking": {"type": "disabled"}},
    "on": {"thinking": {"type": "enabled"}},
    "low": {"thinking": {"type": "enabled"}, "reasoning_effort": "low"},
    "medium": {"thinking": {"type": "enabled"}, "reasoning_effort": "medium"},
    "high": {"thinking": {"type": "enabled"}, "reasoning_effort": "high"},
    "adaptive": {"thinking": {"type": "adaptive"}},
}


def judge(task, content):
    try:
        obj = extract_json_object(content)
    except Exception:
        return False, None, None
    try:
        return True, bool(TASKS[task]["check"](obj)), obj
    except Exception:
        return True, False, obj


def run_tasks(cfg_names, reps=8):
    # 轮转：rep 外层，配置和任务内层，避免某一配置集中在某段时间
    for rep in range(reps):
        for cname in cfg_names:
            for tname, t in TASKS.items():
                msgs = [{"role": "system", "content": t["system"]}, {"role": "user", "content": t["user"]}]
                r = call(msgs, extra=CONFIGS[cname], stream=True)
                ok_json, correct, obj = judge(tname, r["content"])
                write({"phase": "tasks", "config": cname, "task": tname, "rep": rep,
                       "json_ok": ok_json, "correct": correct, "parsed": obj, **r})
                print(rep, cname, tname, r["status"], r["latency_ms"], r["ttft_content_ms"],
                      "rt", r.get("reasoning_tokens"), "json", ok_json, "ok", correct,
                      (r["error"] or r["content"])[:70].replace("\n", " "))


# ---------- 3a. 前缀缓存 ----------
def run_cache(n=10):
    doc = (ROOT.parent / "docs" / "storyline" / "act-4-empty-chair-and-gambits.md").read_text(encoding="utf-8")
    nonce = uuid.uuid4().hex  # 放在最前面，保证第一次是冷前缀
    system = f"[run {nonce}]\n你是直播间常驻小满。下面是本幕设定，供你参考：\n" + doc[:9000] + \
             "\n只输出 JSON：{\"line\": \"台词\"}"
    users = ["你在干嘛", "今天几号了", "你考研复习到哪了", "你看到 412 那场了吗", "晚饭吃了没",
             "主播是不是有点怪", "你相信我吗", "我们一起退吧", "你还在吗", "明天还来吗"]
    for i in range(n):
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": users[i % len(users)]}]
        r = call(msgs, extra=CONFIGS["off"], stream=True)
        write({"phase": "cache", "i": i, "nonce": nonce[:8], **r})
        print("cache", i, r["status"], r["latency_ms"], r["ttft_content_ms"], "prompt", r.get("prompt_tokens"),
              "cached", r.get("cached_tokens"), "usage_keys", sorted((r["usage"] or {}).keys()))


# ---------- 3b. max_tokens ----------
def run_maxtok(reps=8, arms=(("off", 80), ("off", None), ("low", 80), ("low", None))):
    t = TASKS["act5_tablemate_refusal"]
    msgs = [{"role": "system", "content": t["system"]}, {"role": "user", "content": t["user"]}]
    for rep in range(reps):
        for cname, mt in arms:
            r = call(msgs, extra=CONFIGS[cname], stream=True, max_tokens=mt)
            ok_json, correct, obj = judge("act5_tablemate_refusal", r["content"])
            write({"phase": "maxtok", "config": cname, "max_tokens": mt, "rep": rep,
                   "json_ok": ok_json, "correct": correct, **r})
            print("maxtok", rep, cname, mt, r["status"], r["latency_ms"], r["ttft_content_ms"],
                  "out", r.get("completion_tokens"), "rt", r.get("reasoning_tokens"), r["finish_reason"], ok_json)


# ---------- 汇总 ----------
def pct(xs, q):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (k - lo))


def summary():
    rows = [json.loads(l) for l in OUT.open(encoding="utf-8")]
    def agg(rs):
        ok = [r for r in rs if r["status"] == 200]
        return {
            "n": len(rs), "http_ok": len(ok),
            "lat_p50": pct([r["latency_ms"] for r in ok], .5), "lat_p90": pct([r["latency_ms"] for r in ok], .9),
            "ttft_p50": pct([r["ttft_content_ms"] for r in ok], .5), "ttft_p90": pct([r["ttft_content_ms"] for r in ok], .9),
            "prompt": pct([r.get("prompt_tokens") for r in ok], .5),
            "out_p50": pct([r.get("completion_tokens") for r in ok], .5),
            "reason_p50": pct([r.get("reasoning_tokens") or 0 for r in ok], .5),
            "reason_p90": pct([r.get("reasoning_tokens") or 0 for r in ok], .9),
            "json_ok": sum(1 for r in ok if r.get("json_ok")), "correct": sum(1 for r in ok if r.get("correct")),
        }
    out = {"tasks_by_config": {}, "tasks_by_config_task": {}, "maxtok": {}, "cache": [], "params": {}}
    tr = [r for r in rows if r["phase"] == "tasks"]
    for c in dict.fromkeys(r["config"] for r in tr):
        out["tasks_by_config"][c] = agg([r for r in tr if r["config"] == c])
        for t in TASKS:
            out["tasks_by_config_task"][f"{c}/{t}"] = agg([r for r in tr if r["config"] == c and r["task"] == t])
    mr = [r for r in rows if r["phase"] == "maxtok"]
    for key in dict.fromkeys((r["config"], r["max_tokens"]) for r in mr):
        out["maxtok"][f"{key[0]}/max_tokens={key[1]}"] = agg([r for r in mr if (r["config"], r["max_tokens"]) == key]) | {
            "finish": sorted({r["finish_reason"] for r in mr if (r["config"], r["max_tokens"]) == key} - {None})}
    out["cache"] = [{k: r.get(k) for k in ("i", "latency_ms", "ttft_content_ms", "prompt_tokens", "cached_tokens")}
                    for r in rows if r["phase"] == "cache"]
    for r in rows:
        if r["phase"].startswith("params") or r["phase"] == "effort":
            out["params"].setdefault(f'{r["phase"]}:{r["variant"]}', []).append(
                {"status": r["status"], "lat": r["latency_ms"], "reason_tok": r.get("reasoning_tokens"),
                 "rc_len": r["reasoning_len"], "out": r.get("completion_tokens"),
                 "err": (r["error"] or "")[:120], "content": r["content"][:40], "ttft": r.get("ttft_content_ms")})
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "params":
        run_params()
    elif cmd == "effort":
        run_effort()
    elif cmd == "tasks":
        run_tasks(sys.argv[2:] or ["off", "low", "medium", "high"])
    elif cmd == "cache":
        run_cache()
    elif cmd == "maxtok":
        run_maxtok()
    elif cmd == "summary":
        summary()
