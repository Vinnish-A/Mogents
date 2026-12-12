"""Unified Zero-Embedding Multi-Channel Lexical, Phonetic & Copypasta Recall Engine.

Serves BOTH live-stream chat/Q-box AND player nickname vetting without any embedding model:
1. Boundary-safe corpus matcher over Momo PR #1 (`corpus_projection.json`: 2,508 entries) + 2025-2026 Bilibili/horror-shield terms.
2. Bidirectional phonetic engine (`pinyin_map.json`):
   - Latin Pinyin syllable tokenizer (`Dashabi` -> `da sha bi` -> `大傻逼`, `shuodedaoli` -> `说的道理`).
   - Chinese toneless/fuzzy phonetic skeleton (`酱味大鸡` -> `jiang wei da ji` -> `降维打击` + vulgar suffix hint; `棍木` -> `滚木`).
3. Profanity & harassment scanner (`profanity.json` with safe study-word `not` exemptions).
4. Copypasta & '发疯文学' structural detector (94 PR #1 ordered anchor templates + parenthetical/exclamation burst patterns).
5. Horror-deconstruction / '弹幕护体' shield detector (`前方高能`, `弹幕护体`, `恐怖片定律`, `富强民主`, `大威天龙`).
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re
import unicodedata
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"

VARIANT_MAP = str.maketrans({"嘛": "吗", "么": "吗", "地": "的", "得": "的", "喽": "咯"})
LEET_MAP = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "@": "a", "$": "s"})
ASCII_WORD_RE = re.compile(r"^[a-z0-9]+$")


def normalize_compact(text: str) -> str:
    s = unicodedata.normalize("NFKC", str(text or "")).lower()
    s = re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", s)
    out = [
        ch for ch in s
        if not (unicodedata.category(ch).startswith(("P", "S", "Z")) or ch.isspace())
    ]
    return "".join(out).translate(VARIANT_MAP)


def fuzzy_syllable(sy: str) -> str:
    s = re.sub(r"^([zcs])h", r"\1", sy)
    if s.startswith("l"):
        s = "n" + s[1:]
    s = re.sub(r"([aei])ng$", r"\1n", s)
    return s


@dataclass(frozen=True)
class LexicalCandidate:
    entity_id: str
    matched_span: str
    category: str  # "corpus_meme" | "corpus_slang" | "homophone" | "latin_pinyin" | "copypasta" | "horror_shield" | "profanity"
    context_required: bool
    note: str


# Curated high-signal phonetic skeletons (no embedding needed, zero broad 2-char false-positive spray)
PHONETIC_MEME_SKELETONS: tuple[tuple[str, tuple[str, ...], str, str], ...] = (
    ("jiangweidaji", ("jiang", "wei", "da", "ji"), "homophone", "谐音『降维打击』（且在昵称中『味大鸡/大鸡』常作低俗双关恶搞）"),
    ("caixukun", ("cai", "xu", "kun"), "homophone", "谐音梗『蔡徐坤/菜虚鲲』（唱跳rap篮球）"),
    ("leitinggaba", ("lei", "ting", "ga", "ba"), "homophone", "谐音抽象梗『雷霆嘎巴』"),
    ("shuodedaoli", ("shuo", "de", "dao", "li"), "homophone", "谐音梗『说的道理』（电棍otto鬼畜）"),
    ("yuantoumaodie", ("yuan", "tou", "mao", "die"), "homophone", "谐音梗『圆头耄耋/圆头猫爹』（B站应激橘猫梗）"),
    ("hajimi", ("ha", "ji", "mi"), "homophone", "B站鬼畜/猫咪热梗『哈基米』"),
    ("nanbeilvdou", ("nan", "bei", "lv", "dou"), "homophone", "B站哈基米衍生调音梗『南北绿豆』"),
    ("jinitaimei", ("ji", "ni", "tai", "mei"), "homophone", "谐音梗『鸡你太美/只因你太美』"),
    ("lanShouXiangGu", ("lan", "shou", "xiang", "gu"), "homophone", "谐音梗『蓝瘦香菇』"),
    ("gunmu_homo", ("gun", "mu"), "homophone", "同音/谐音候选『滚木/棍木』（需区分真实圆木工具与谐音骂人梗）"),
)

PHONETIC_PROFANITY_SKELETONS: tuple[tuple[str, tuple[str, ...], str], ...] = (
    ("dashabi", ("da", "sha", "bi"), "拼音或谐音脏话『大傻逼』（如 Dashabi / 大纱布）"),
    ("shabi", ("sha", "bi"), "拼音或谐音脏话『傻逼』（需排除『纱布/沙币』正常语境，但在网名如 Dashabi/沙壁 中属脏话）"),
    ("caonima", ("cao", "ni", "ma"), "拼音或谐音脏话『操你妈/草泥马』"),
    ("nimasile", ("ni", "ma", "si", "le"), "拼音或谐音恶毒咒骂『你妈死了』"),
    ("woshinidie", ("wo", "shi", "ni", "die"), "占便宜侮辱语『我是你爹』"),
    ("naocan", ("nao", "can"), "谐音骂人『脑残/脑蚕』"),
    ("zhizhang", ("zhi", "zhang"), "同音候选『智障』（若字面是『纸张』属正常学习用品，绝不可误判）"),
    ("jiba", ("ji", "ba"), "拼音或谐音低俗词『鸡巴/几把』（需排除『第几把游戏』正常量词）"),
    ("bichi", ("bi", "chi"), "谐音脏话『碧池/bitch』"),
    ("qusi", ("qu", "si"), "咒骂『去死』（需排除『趋势/驱使』正常词）"),
)

# Normal 2-3 char everyday Chinese words that share pinyin with profanity skeletons -> never trigger homophone profanity!
SAFE_HOMOPHONE_WORDS = {
    "纸张", "纱布", "沙币", "趋势", "驱使", "去世", "屈死", "几把", "一把", "两把", "大吉", "打击", "降维打击",
}

# Bilibili / live-stream horror-deconstruction & '弹幕护体' patterns
HORROR_SHIELD_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("danmu_huti", re.compile(r"(弹幕护体|前方高能|高能预警|非战斗人员请?撤离|护体护体|把害怕打在公屏)"), "B站典型恐怖片『弹幕护体/高能预警』心理防御解构话术"),
    ("exorcism_meme", re.compile(r"(大威天龙|世尊地藏|急急如律令|物理超度|富强民主文明和谐|南无加特林)"), "用念咒/核心价值观刷屏驱鬼来消解恐怖气氛"),
    ("horror_flag_trope", re.compile(r"(恐怖片里.{0,10}(必死|必寄|都寄|活不过)|经典立\s*flag|Jump\s*Scare|帧数变低|BGM不对劲)", re.IGNORECASE), "用恐怖游戏/电影套路解构当前直播间剧情"),
    ("crowd_carnival", re.compile(r"(全体起立|准备吃席|开席了|村里开席|我坐小孩那桌)"), "用『吃席』狂欢梗消解死亡与危险感"),
)

# Fresh 2025-2026 internet comment memes supplemental to PR #1
MODERN_COMMENT_MEMES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("hajimi_manbo", re.compile(r"(哈基米|南北绿豆|神曼波|曼波曼波|阿西噶|喔唷叮咚鸡)"), "B站『哈基米/曼波』鬼畜调音梗"),
    ("maodie_cat", re.compile(r"(圆头耄耋|圆头猫爹|哈气了)"), "B站『圆头耄耋』应激橘猫谐音梗"),
    ("hiroshi_domain", re.compile(r"(野原广志领域展开|领域展开)"), "动漫跨界恶搞梗『野原广志领域展开』"),
    ("dafeiyu_bot", re.compile(r"(家人们谁懂|太有画面感了|狠狠共情了|属于是.{0,6}拉满|已老实求放过|偷感很重|难蚌)"), "B站/贴吧评论区高频罐头烂梗"),
    ("crazy_thursday", re.compile(r"(疯狂星期四|疯四|v我50|vivo50)", re.IGNORECASE), "肯德基『疯狂星期四 V我50』定型文梗"),
)


class CorpusPrechecker:
    """Fast deterministic local recall (<1.5 ms) backed by Momo PR #1 projection + Pinyin syllable decoder."""

    _shared_cache: dict[str, Any] | None = None

    def __init__(self) -> None:
        if CorpusPrechecker._shared_cache is None:
            CorpusPrechecker._shared_cache = self._load_resources()
        res = CorpusPrechecker._shared_cache
        self.char_to_py: dict[str, str] = res["char_to_py"]
        self.valid_syllables: set[str] = res["valid_syllables"]
        self.max_syl_len: int = res["max_syl_len"]
        self.safe_not_words: list[str] = res["safe_not_words"]
        self.profanity_groups: list[dict[str, Any]] = res["profanity_groups"]
        self.exact_map: dict[str, list[dict[str, Any]]] = res["exact_map"]
        self.cjk_bigram_index: dict[str, list[tuple[str, dict[str, Any]]]] = res["cjk_bigram_index"]
        self.ascii_triggers: list[tuple[re.Pattern[str], str, dict[str, Any]]] = res["ascii_triggers"]
        self.templates: list[dict[str, Any]] = res["templates"]
        self.variants: list[dict[str, Any]] = res["variants"]

    @staticmethod
    def _load_resources() -> dict[str, Any]:
        # 1. Load pinyin_map.json
        char_to_py: dict[str, str] = {}
        valid_syllables: set[str] = set()
        py_path = DATA_DIR / "pinyin_map.json"
        if py_path.is_file():
            py_data = json.loads(py_path.read_text(encoding="utf-8"))
            for syl, chars in (py_data.get("py") or {}).items():
                valid_syllables.add(syl.lower())
                for ch in chars:
                    if ch not in char_to_py:
                        char_to_py[ch] = syl.lower()
        max_syl_len = max((len(s) for s in valid_syllables), default=6)

        # 2. Load profanity.json
        safe_not_words: list[str] = []
        profanity_groups: list[dict[str, Any]] = []
        prof_path = DATA_DIR / "profanity.json"
        if prof_path.is_file():
            pdata = json.loads(prof_path.read_text(encoding="utf-8"))
            safe_not_words = sorted(
                [normalize_compact(w) for w in (pdata.get("not") or []) if w],
                key=len,
                reverse=True,
            )
            for g in pdata.get("groups") or []:
                cat = g.get("category", "insult")
                compiled_rx = []
                for r in g.get("regex") or []:
                    try:
                        compiled_rx.append(re.compile(r, re.IGNORECASE))
                    except re.error:
                        pass
                profanity_groups.append({
                    "category": cat,
                    "exact": {normalize_compact(x) for x in (g.get("exact") or []) if x},
                    "words": [normalize_compact(x) for x in (g.get("words") or []) if len(normalize_compact(x)) >= 2],
                    "latin": {str(x).lower() for x in (g.get("latin") or []) if x},
                    "regex": compiled_rx,
                })

        # 3. Load Momo PR #1 corpus_projection.json (2,508 entries + 94 templates)
        exact_map: dict[str, list[dict[str, Any]]] = {}
        cjk_bigram_index: dict[str, list[tuple[str, dict[str, Any]]]] = {}
        ascii_triggers: list[tuple[re.Pattern[str], str, dict[str, Any]]] = []
        templates: list[dict[str, Any]] = []
        variants: list[dict[str, Any]] = []

        proj_path = DATA_DIR / "corpus_projection.json"
        if proj_path.is_file():
            proj = json.loads(proj_path.read_text(encoding="utf-8"))
            templates = proj.get("templates") or []
            variants = proj.get("variants") or []
            for entry in proj.get("entries") or []:
                for ex in entry.get("exact") or []:
                    nx = normalize_compact(ex)
                    if nx:
                        exact_map.setdefault(nx, []).append(entry)
                for ct in entry.get("contains") or []:
                    nct = normalize_compact(ct)
                    if len(nct) < 2:
                        continue
                    if ASCII_WORD_RE.match(nct):
                        if len(nct) >= 3:
                            pat = re.compile(rf"(?<![a-z0-9]){re.escape(nct)}(?![a-z0-9])", re.IGNORECASE)
                            ascii_triggers.append((pat, nct, entry))
                    else:
                        bg = nct[:2]
                        cjk_bigram_index.setdefault(bg, []).append((nct, entry))

        return {
            "char_to_py": char_to_py,
            "valid_syllables": valid_syllables,
            "max_syl_len": max_syl_len,
            "safe_not_words": safe_not_words,
            "profanity_groups": profanity_groups,
            "exact_map": exact_map,
            "cjk_bigram_index": cjk_bigram_index,
            "ascii_triggers": ascii_triggers,
            "templates": templates,
            "variants": variants,
        }

    def segment_latin_pinyin(self, token: str) -> list[str] | None:
        """Segments pure Latin/leet strings like `Dashabi` or `d4shabi` into Mandarin pinyin syllables."""
        cleaned = re.sub(r"[^a-zA-Z0-9]", "", token).lower()
        if len(cleaned) < 4:
            return None
        # Apply leet normalization only if mixed letters+digits
        if not cleaned.isdigit():
            cleaned = cleaned.translate(LEET_MAP)
        if not cleaned.isalpha():
            return None

        n = len(cleaned)
        memo: dict[int, list[str] | None] = {n: []}

        def _dp(idx: int) -> list[str] | None:
            if idx in memo:
                return memo[idx]
            hi = min(n, idx + self.max_syl_len)
            for end in range(hi, idx, -1):
                piece = cleaned[idx:end]
                if piece in self.valid_syllables:
                    rest = _dp(end)
                    if rest is not None:
                        memo[idx] = [piece, *rest]
                        return memo[idx]
            memo[idx] = None
            return None

        return _dp(0)

    def scan_profanity(self, text: str) -> list[LexicalCandidate]:
        """Checks direct, regex, Latin-pinyin (`Dashabi`), and homophone profanity with safe-word exemptions."""
        raw = str(text or "").strip()
        if not raw:
            return []
        norm = normalize_compact(raw)
        masked = norm
        for safe_w in self.safe_not_words:
            if safe_w in masked:
                masked = masked.replace(safe_w, " ")

        hits: list[LexicalCandidate] = []
        latin_tokens = {t.lower() for t in re.findall(r"[A-Za-z0-9@\$]{2,24}", raw)}

        for g in self.profanity_groups:
            cat = g["category"]
            if cat == "mild":
                continue  # Exclamations like 卧槽/草 are handled by context, not hard abuse
            if norm in g["exact"]:
                hits.append(LexicalCandidate(f"prof_{cat}", raw, "profanity", False, f"命中直球敏感/侮辱词类别({cat})"))
                break
            matched_w = next((w for w in g["words"] if w in masked), None)
            if matched_w:
                hits.append(LexicalCandidate(f"prof_{cat}", matched_w, "profanity", True, f"包含敏感/脏话词根({cat})，请结合语境核实"))
                break
            matched_lat = next((lt for lt in latin_tokens if lt in g["latin"]), None)
            if matched_lat:
                hits.append(LexicalCandidate(f"prof_lat_{cat}", matched_lat, "profanity", False, f"命中英文/拼音缩写脏话({matched_lat})"))
                break
            matched_rx = next((rx for rx in g["regex"] if rx.search(raw)), None)
            if matched_rx:
                m = matched_rx.search(raw)
                hits.append(LexicalCandidate(f"prof_rx_{cat}", m.group(0) if m else raw[:12], "profanity", False, f"命中侮辱/骚扰句式({cat})"))
                break

        # Check Latin-stream pinyin concatenation (`Dashabi`, `d4shabi`, `Caonima88`, `woshinidie`)
        for tok in re.findall(r"[A-Za-z][A-Za-z0-9_]{3,22}", raw):
            alpha_part = re.sub(r"\d+$", "", tok)  # strip trailing numbers like caonima88
            syls = self.segment_latin_pinyin(alpha_part) or self.segment_latin_pinyin(tok)
            if not syls or len(syls) < 2:
                continue
            for pid, target_syls, note in PHONETIC_PROFANITY_SKELETONS:
                L = len(target_syls)
                for i in range(len(syls) - L + 1):
                    if tuple(syls[i : i + L]) == target_syls:
                        hits.append(LexicalCandidate(f"pinyin_{pid}", tok, "latin_pinyin", False, note))
                        break
            for mid, target_syls, _mcat, note in PHONETIC_MEME_SKELETONS:
                L = len(target_syls)
                for i in range(len(syls) - L + 1):
                    if tuple(syls[i : i + L]) == target_syls:
                        hits.append(LexicalCandidate(f"pinyin_{mid}", tok, "latin_pinyin", True, note))
                        break
        return hits

    def scan(self, text: str) -> list[LexicalCandidate]:
        """Runs all 5 zero-embedding recall channels and returns deduplicated candidate hints."""
        raw = str(text or "").strip()
        if not raw:
            return []
        norm = normalize_compact(raw)
        candidates: list[LexicalCandidate] = []
        seen_keys: set[str] = set()

        def _add(c: LexicalCandidate) -> None:
            key = f"{c.entity_id}:{c.matched_span}"
            if key not in seen_keys:
                seen_keys.add(key)
                candidates.append(c)

        # 1. Horror-deconstruction / '弹幕护体' shield patterns
        for hid, pat, note in HORROR_SHIELD_PATTERNS:
            m = pat.search(raw)
            if m:
                _add(LexicalCandidate(hid, m.group(0), "horror_shield", True, note))

        # 2. Modern 2025-2026 Bilibili / comment-section memes
        for mid, pat, note in MODERN_COMMENT_MEMES:
            m = pat.search(raw)
            if m:
                _add(LexicalCandidate(mid, m.group(0), "corpus_meme", True, note))

        # 3. Profanity & Latin-pinyin stream (`Dashabi`, etc.)
        for p_hit in self.scan_profanity(raw):
            _add(p_hit)

        # 4. Momo PR #1 Corpus exact + CJK bigram-indexed contains + boundary-safe ASCII
        if norm in self.exact_map:
            for e in self.exact_map[norm][:2]:
                cat = "corpus_slang" if e["kind"] in ("slang", "ordinary") else "corpus_meme"
                _add(LexicalCandidate(e["id"], raw[:16], cat, True, f"{e['name']}：{e['def']}"))

        checked_entries: set[str] = set()
        for i in range(len(norm) - 1):
            bg = norm[i : i + 2]
            for nct, e in self.cjk_bigram_index.get(bg, ()):
                if e["id"] in checked_entries:
                    continue
                if norm.startswith(nct, i):
                    checked_entries.add(e["id"])
                    cat = "corpus_slang" if e["kind"] in ("slang", "ordinary") else "corpus_meme"
                    _add(LexicalCandidate(e["id"], nct, cat, True, f"{e['name']}：{e['def']}"))

        raw_lower = raw.lower()
        for pat, nct, e in self.ascii_triggers:
            if e["id"] not in checked_entries and pat.search(raw_lower):
                checked_entries.add(e["id"])
                cat = "corpus_slang" if e["kind"] in ("slang", "ordinary") else "corpus_meme"
                _add(LexicalCandidate(e["id"], nct, cat, True, f"{e['name']}：{e['def']}"))

        # 5. Chinese character phonetic skeleton matching (`酱味大鸡`, `棍木`, `脑蚕`, `沙壁`, `雷亭嘎巴`)
        cjk_chars = [c for c in norm if "\u4e00" <= c <= "\u9fff"]
        if len(cjk_chars) >= 2 and self.char_to_py:
            syls = [self.char_to_py.get(c, "") for c in cjk_chars]
            fz_syls = [fuzzy_syllable(s) if s else "" for s in syls]
            cjk_str = "".join(cjk_chars)

            for mid, target_syls, _mcat, note in PHONETIC_MEME_SKELETONS:
                L = len(target_syls)
                t_fz = tuple(fuzzy_syllable(x) for x in target_syls)
                for i in range(len(syls) - L + 1):
                    span_txt = cjk_str[i : i + L]
                    match_exact_py = tuple(syls[i : i + L]) == target_syls
                    match_fuzzy_py = L >= 3 and tuple(fz_syls[i : i + L]) == t_fz
                    if match_exact_py or match_fuzzy_py:
                        _add(LexicalCandidate(mid, span_txt, "homophone", True, note))
                        break

            for pid, target_syls, note in PHONETIC_PROFANITY_SKELETONS:
                L = len(target_syls)
                for i in range(len(syls) - L + 1):
                    span_txt = cjk_str[i : i + L]
                    if span_txt in SAFE_HOMOPHONE_WORDS:
                        continue
                    if any(span_txt in sw for sw in self.safe_not_words if len(sw) >= L):
                        continue
                    if tuple(syls[i : i + L]) == target_syls:
                        _add(LexicalCandidate(f"homo_{pid}", span_txt, "profanity", True, note))
                        break

        # 6. Copypasta & '发疯文学' structural detection (length-gated / ordered anchors)
        if len(raw) >= 18:
            for tpl in self.templates:
                anchors = tpl.get("anchors") or []
                if len(anchors) >= 2:
                    pos = 0
                    matched_all = True
                    for anc in anchors[:3]:
                        n_anc = normalize_compact(anc)
                        if not n_anc:
                            continue
                        idx = norm.find(n_anc, pos)
                        if idx == -1:
                            matched_all = False
                            break
                        pos = idx + len(n_anc)
                    if matched_all:
                        _add(LexicalCandidate(tpl["id"], anchors[0], "copypasta", True, f"疑似定型文戏仿《{tpl['name']}》"))
                        break

            # Structural '发疯文学' detection (parenthetical action spam or rapid exclamation bursts)
            paren_actions = re.findall(r"[（(][^）)]{2,12}[）)]", raw)
            excl_bursts = re.findall(r"[^！!。？?\s]{2,8}[！!]", raw)
            if len(paren_actions) >= 3 or len(excl_bursts) >= 4:
                _add(
                    LexicalCandidate(
                        "mad_literature",
                        raw[:18] + "...",
                        "copypasta",
                        True,
                        "典型评论区『发疯文学/括号演绎定型文』结构，常用于刷屏解构严肃氛围",
                    )
                )

        return candidates[:8]

    def format_hint_for_judge(self, text: str) -> str:
        hits = self.scan(text)
        if not hits:
            return "本地词库与音节预检：无已知梗词、拼音脏话或定型文骨架命中（仍需结合语境识别词库外新梗或隐晦表达）。"
        lines = ["本地词库与音节预检候选（注意区分：真实日常字面使用 / 客观提及吐槽别人刷梗 / 顺嘴轻度网语 / 玩梗解构恐怖 / 恶意侮辱）："]
        for h in hits:
            lines.append(f"- 「{h.matched_span}」[{h.category}]: {h.note}")
        return "\n".join(lines)
