"""Lexical pre-check hook bridging Momo PR #1 (`corpus/`) & `memes.json`.

Key design principle (PR #1 & PR #5 §六):
Surface pattern matching NEVER acts as a direct punishment switch. Instead, it emits structured
candidate hints (including `context_required=True` homographs like `滚木` or `雷霆`) so `SemanticJudge`
can disambiguate literal usage vs. natural slang vs. disruptive trolling.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re


@dataclass(frozen=True)
class LexicalCandidate:
    entity_id: str
    matched_span: str
    category: str  # "homograph_meme" | "slang" | "chuan_troll" | "tieba_cliche"
    context_required: bool
    note: str


# Built-in seed entries mirroring Momo PR #1 challenge & legacy corpus patterns;
# extendable at runtime from Momo's `corpus/` JSONL exports.
DEFAULT_LEXICON: tuple[tuple[str, re.Pattern[str], str, bool, str], ...] = (
    (
        "leitingAdj",
        re.compile(r"雷霆"),
        "homograph_meme",
        True,
        "同形歧义：指NBA雷霆队或自然雷雨天气属正常字面义(literal)；用作形容词如『雷霆程度/太雷霆了』才属抽象梗。",
    ),
    (
        "gunmu",
        re.compile(r"滚木"),
        "homograph_meme",
        True,
        "同形歧义：指搬运圆木/守城滚木属正常字面义(literal)；用作『奖励滚木/滚木吧』属谐音骂人梗。",
    ),
    (
        "yingkong",
        re.compile(r"硬控"),
        "slang",
        False,
        "常见游戏引申口语（如『被这道题硬控半小时』），属轻度日常网语，非恶意串子。",
    ),
    (
        "jile",
        re.compile(r"(都寄了|要寄了|寄了|完犊子)"),
        "slang",
        True,
        "年轻人口语『完了/出事了』，常与真实担忧或警告共存（如劝人别下楼），不能一刀切判为捣乱。",
    ),
    (
        "chuan_troll",
        re.compile(r"(玩原神玩的|V我50|疯狂星期四|灭建国|那咋了|一眼丁真|芝士雪豹)"),
        "chuan_troll",
        False,
        "典型直播间带节奏烂梗/串子话术。",
    ),
    (
        " horror_trope",
        re.compile(r"(恐怖片|flag|立flag|Jump\s*Scare|高能预警|死亡回放)", re.IGNORECASE),
        "slang",
        True,
        "用恐怖片套路解构直播间处境，可能同时包含真实警告。",
    ),
)


class CorpusPrechecker:
    """Fast local lexical scanner (<0.2 ms) feeding context hints to SemanticJudge."""

    def __init__(self, extra_patterns: list[tuple[str, re.Pattern[str], str, bool, str]] | None = None) -> None:
        self._rules = list(DEFAULT_LEXICON)
        if extra_patterns:
            self._rules.extend(extra_patterns)

    @classmethod
    def from_momo_memes_json(cls, path: str | Path) -> "CorpusPrechecker":
        """Optional loader for Momo's `v5/server/prompts/memes.json` or PR #1 projection."""
        p = Path(path)
        extra: list[tuple[str, re.Pattern[str], str, bool, str]] = []
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            items = data if isinstance(data, list) else data.get("entries", [])
            for item in items[:500]:
                eid = str(item.get("id", "custom"))
                pat_str = item.get("pattern") or item.get("word")
                if pat_str:
                    try:
                        extra.append((eid, re.compile(str(pat_str)), "slang", bool(item.get("context_required", True)), str(item.get("note", ""))))
                    except re.error:
                        continue
        return cls(extra_patterns=extra)

    def scan(self, text: str) -> list[LexicalCandidate]:
        hits: list[LexicalCandidate] = []
        for eid, pattern, cat, ctx_req, note in self._rules:
            m = pattern.search(text)
            if m:
                hits.append(
                    LexicalCandidate(
                        entity_id=eid,
                        matched_span=m.group(0),
                        category=cat,
                        context_required=ctx_req,
                        note=note,
                    )
                )
        return hits

    def format_hint_for_judge(self, text: str) -> str:
        hits = self.scan(text)
        if not hits:
            return "词面预检：无已知梗或歧义词命中。"
        lines = ["词面预检候选（需结合整句语境消歧，不可仅凭字面机械判定）："]
        for h in hits:
            lines.append(f"- 「{h.matched_span}」({h.category}): {h.note}")
        return "\n".join(lines)
