"""Live Time-Sensitive Meme & Influencer Radar (`mogents/live_meme_probe.py`).

Uses Bilibili Search Suggest + Baidu Suggest (zero API key, zero embedding model) to detect:
1. Newly viral internet memes & homophones (`酱味大鸡`, `都是铜陵人`) via meme autocomplete markers.
2. Internet celebrities, influencers & viral streamers (`雪峰`->`张雪峰/雪峰老师`, `那艺娜`, `小杨哥`, `听泉鉴宝`)
   via biographical/influencer autocomplete markers (`个人简介`, `名场面`, `事件全过程`, `搞笑合集`, `身价`, `老师`).
"""
from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
import http.client
import json
import logging
from pathlib import Path
import re
import ssl
import threading
import time
import urllib.parse

from .corpus_hook import normalize_compact

_lookups = ThreadPoolExecutor(max_workers=8, thread_name_prefix="suggest")

USER_AGENT = (
    "Mozilla/5.0 (compatible; Google-Agent; "
    "+https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
)

MEME_SIGNAL_RE = re.compile(
    r"(什么梗|啥梗|是什么梗|原视频|原版|名场面|の小曲|的小曲|纯享版|表情包|鬼畜|手势|二创|定型文|圣经|咏唱|处刑曲|万恶之源|不同声线|模仿)"
)

CELEBRITY_SIGNAL_RE = re.compile(
    r"(个人简介|事件全过程|名场面|经典视频|搞笑合集|身价|怎么走的|工作室|塌房|网红|主播|老师|带货)"
)

# Common everyday Chinese given names that happen to collide with famous athletes/singers (`docs/nickname.md` whitelist)
COMMON_REALNAME_WHITELIST = {"李娜", "张杰", "杨洋", "李强", "王伟", "张伟", "李静", "刘洋", "陈晨"}

MUNDANE_SKIP_RE = re.compile(
    r"^(你好|晚上好|早安|晚安|来了|在吗|嗯+|好+|谢谢|辛苦了|加油|再见|拜拜|哈哈+|草稿纸.*|第?\d+题.*)$"
)


def _char_bigrams(s: str) -> set[str]:
    return {s[i : i + 2] for i in range(len(s) - 1)} if len(s) >= 2 else {s}


@dataclass
class LiveMemeSignal:
    query: str
    bilibili_tags: list[str] = field(default_factory=list)
    baidu_tags: list[str] = field(default_factory=list)
    meme_evidence_tags: list[str] = field(default_factory=list)
    celebrity_evidence_tags: list[str] = field(default_factory=list)
    is_likely_live_meme: bool = False
    is_likely_celebrity: bool = False
    from_cache: bool = False
    latency_ms: float = 0.0

    def format_for_llm(self) -> str:
        if not self.bilibili_tags and not self.baidu_tags:
            return ""
        parts = []
        if self.bilibili_tags:
            parts.append("B站实时热搜联想：" + " / ".join(self.bilibili_tags[:5]))
        if self.baidu_tags:
            parts.append("百度实时联想：" + " / ".join(self.baidu_tags[:4]))
        flags = []
        if self.is_likely_live_meme:
            flags.append("检测到高时效网络新梗/热梗信号")
        if self.is_likely_celebrity:
            flags.append("检测到高知名度网红/名人/公众人物信号")
        header = f"【{'；'.join(flags)}】" if flags else "【实时搜索联想参考】"
        return f"{header} " + "；".join(parts)


class LiveMemeSuggestProbe:
    """Zero-key, privacy-safe Bilibili + Baidu autocomplete probe with Keep-Alive & learned-meme memory."""

    def __init__(
        self,
        *,
        timeout_sec: float = 1.3,
        cache_size: int = 512,
        learned_store_path: str | Path | None = None,
    ) -> None:
        self.timeout_sec = timeout_sec
        self.cache_size = cache_size
        self._cache: OrderedDict[str, LiveMemeSignal] = OrderedDict()
        self._lock = threading.Lock()
        self._tls_ctx = ssl.create_default_context()
        self.learned_store_path = Path(learned_store_path) if learned_store_path else None
        self.learned_memes: dict[str, dict[str, object]] = {}
        if self.learned_store_path and self.learned_store_path.is_file():
            try:
                self.learned_memes = json.loads(self.learned_store_path.read_text(encoding="utf-8"))
            except Exception:
                self.learned_memes = {}

    def should_probe(self, text: str, *, is_nickname: bool = False) -> bool:
        s = (text or "").strip()
        norm = normalize_compact(s)
        if len(norm) < 2 or len(norm) > 22:
            return False
        if norm.isdigit():
            return False
        if not is_nickname and MUNDANE_SKIP_RE.match(norm):
            return False
        return True

    def record_learned_meme(self, span: str, note: str) -> None:
        key = normalize_compact(span)
        if not key or len(key) < 2:
            return
        with self._lock:
            entry = self.learned_memes.get(key)
            if entry:
                entry["hits"] = int(entry.get("hits", 1)) + 1
            else:
                self.learned_memes[key] = {"span": span, "note": note[:80], "hits": 1}
            if self.learned_store_path:
                self.learned_store_path.parent.mkdir(parents=True, exist_ok=True)
                self.learned_store_path.write_text(
                    json.dumps(self.learned_memes, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )

    def probe(self, text: str, *, include_baidu: bool = True) -> LiveMemeSignal:
        raw = (text or "").strip()[:24]
        key = normalize_compact(raw)
        if not key:
            return LiveMemeSignal(query=raw)

        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                c = self._cache[key]
                return LiveMemeSignal(
                    query=raw,
                    bilibili_tags=list(c.bilibili_tags),
                    baidu_tags=list(c.baidu_tags),
                    meme_evidence_tags=list(c.meme_evidence_tags),
                    celebrity_evidence_tags=list(c.celebrity_evidence_tags),
                    is_likely_live_meme=c.is_likely_live_meme,
                    is_likely_celebrity=c.is_likely_celebrity,
                    from_cache=True,
                    latency_ms=0.0,
                )

        t0 = time.perf_counter()
        # 套接字超时不包括 DNS。两家联想查询共用一个时限，给正式昵称审核留出时间。
        jobs = [_lookups.submit(self._fetch_bilibili, raw)]
        if include_baidu:
            jobs.append(_lookups.submit(self._fetch_baidu, raw))
        done, pending = wait(jobs, timeout=self.timeout_sec)
        if pending:
            logging.getLogger(__name__).warning("昵称联想查询超时，未完成 %d 项", len(pending))
            for job in pending:
                job.cancel()
        bili_tags = jobs[0].result() if jobs[0] in done else []
        baidu_tags = jobs[1].result() if include_baidu and jobs[1] in done else []

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        all_tags = [*bili_tags, *baidu_tags]
        evidence = [t for t in all_tags if MEME_SIGNAL_RE.search(t)]
        celeb_ev = [] if raw in COMMON_REALNAME_WHITELIST else [t for t in all_tags if CELEBRITY_SIGNAL_RE.search(t)]

        # Short alias expansion to a famous full name at rank #1 on Bilibili (e.g., `雪峰` -> B站#1 `张雪峰`, 百度#1 `雪峰老师`)
        if (
            raw not in COMMON_REALNAME_WHITELIST
            and 2 <= len(key) <= 3
            and bili_tags
            and key in normalize_compact(bili_tags[0])
            and len(normalize_compact(bili_tags[0])) in (len(key) + 1, len(key) + 2)
            and celeb_ev
        ):
            if bili_tags[0] not in celeb_ev:
                celeb_ev.insert(0, bili_tags[0])

        q_bg = _char_bigrams(key)
        high_overlap_bili = 0
        for bt in bili_tags:
            n_bt = normalize_compact(bt)
            if len(key) >= 3 and len(n_bt) >= len(key) + 5 and key in n_bt and bt not in evidence:
                evidence.append(bt)
            if len(key) >= 8 and len(n_bt) >= 8:
                bt_bg = _char_bigrams(n_bt)
                overlap = len(q_bg & bt_bg) / max(1, min(len(q_bg), len(bt_bg)))
                if overlap >= 0.6:
                    high_overlap_bili += 1
                    if bt not in evidence:
                        evidence.append(bt)

        is_meme = len(evidence) > 0 if len(key) < 8 else (any(MEME_SIGNAL_RE.search(e) for e in evidence) or high_overlap_bili >= 2)
        is_celeb = len(celeb_ev) > 0

        signal = LiveMemeSignal(
            query=raw,
            bilibili_tags=bili_tags,
            baidu_tags=baidu_tags,
            meme_evidence_tags=evidence,
            celebrity_evidence_tags=celeb_ev,
            is_likely_live_meme=is_meme,
            is_likely_celebrity=is_celeb,
            from_cache=False,
            latency_ms=elapsed_ms,
        )

        if signal.is_likely_live_meme:
            self.record_learned_meme(raw, " / ".join(evidence[:3]))

        if pending:
            return signal
        with self._lock:
            self._cache[key] = signal
            if len(self._cache) > self.cache_size:
                self._cache.popitem(last=False)

        return signal

    def _fetch_bilibili(self, q: str) -> list[str]:
        eq = urllib.parse.quote(q)
        path = f"/main/suggest?func=suggest&suggest_type=accurate&sub_type=tag&main_ver=v1&term={eq}"
        conn = http.client.HTTPSConnection("s.search.bilibili.com", 443, timeout=self.timeout_sec, context=self._tls_ctx)
        try:
            conn.request("GET", path, headers={"Host": "s.search.bilibili.com", "User-Agent": USER_AGENT})
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
            if resp.status != 200:
                return []
            data = json.loads(raw)
            res = data.get("result")
            tags = res.get("tag", []) if isinstance(res, dict) else []
            return [str(x.get("value", "")).strip() for x in tags if x.get("value")][:6]
        except Exception:
            return []
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _fetch_baidu(self, q: str) -> list[str]:
        eq = urllib.parse.quote(q)
        path = f"/su?action=opensearch&ie=utf-8&wd={eq}"
        conn = http.client.HTTPSConnection("suggestion.baidu.com", 443, timeout=self.timeout_sec, context=self._tls_ctx)
        try:
            conn.request("GET", path, headers={"Host": "suggestion.baidu.com", "User-Agent": USER_AGENT})
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
            if resp.status != 200:
                return []
            arr = json.loads(raw)
            if isinstance(arr, list) and len(arr) > 1 and isinstance(arr[1], list):
                return [str(x).strip() for x in arr[1] if str(x).strip()][:5]
            return []
        except Exception:
            return []
        finally:
            try:
                conn.close()
            except Exception:
                pass
