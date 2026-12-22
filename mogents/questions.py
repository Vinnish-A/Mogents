"""Only game logic handles entrance codes and room numbers. Never put them in the prompt."""

from __future__ import annotations

import re
import unicodedata

_DIGIT = r"[\d零〇一二两三四五六七八九幺]"
# 「试了三四次」「一百遍」里的数字不是密码。
_COUNTED = "[直次位下样定起点个些遍回边层楼天道条会切共旦向般扇张句十百千万]"
_GAP = r"[\s,，。:：、.\-]*"
_CODE = re.compile(rf"{_DIGIT}(?:{_GAP}{_DIGIT}){{2,}}")
_CLOCK = re.compile(r"\d{1,2}(?::\d{2}){1,2}")
_DIGITS = str.maketrans("一二两三四幺零〇五六七八九", "1223410056789")
_LOCK = "密码|房号|房间号|门牌|门禁"
# 直说密码或门牌是几，或逐位报数。「第一位死者是412」「密码试了一百遍」不算。
_NAMED = re.compile(
    rf"(?:{_LOCK}).{{0,6}}?(?P<code>{_DIGIT}(?:{_GAP}{_DIGIT})+)(?!{_COUNTED})"
    rf"|(?:第[一二三四1-4]位|首位|末位|尾号|最后一位)(?:数字?)?(?:就?是|为|:)\s*(?P<one>{_DIGIT})(?!{_DIGIT}|{_COUNTED}|号)"
)
_ASKED = re.compile(rf"{_LOCK}|几零几|几号房|哪间|哪一间|住几|住哪")
# 剧情里公开的天数和年份。
_PUBLIC = {"314", "412", "655", "868", "1000", "1024", "1027", "1029", "1030", "1031", "2026", "2027"}


def _digits(raw):
    return re.sub(r"\D", "", raw.translate(_DIGITS))


def _spans(text, pin, door):
    """Where the text states a code: this run's own, or anything presented as one."""
    clocks = [m.span() for m in _CLOCK.finditer(text)]
    # 真门正好是 412 时，三位的「412」还是那一天；写全 0412 或说「门牌412」才算。
    own = {door, door[1:]} - _PUBLIC
    found = []
    for m in _CODE.finditer(text):
        code = _digits(m[0])
        if (pin in code or code in own) and not any(a <= m.start() < b for a, b in clocks):
            found.append(m.span())
    for m in _NAMED.finditer(text):
        found.append(m.span("code" if m["code"] else "one"))
    return found


def leaks_solution(text: str, pin: str, door: str, asked: str = "") -> bool:
    """A reply may not name this run's code or door, nor make one up when he asked for it."""
    text = unicodedata.normalize("NFKC", text)
    if _spans(text, pin, door):
        return True
    return bool(_ASKED.search(asked)) and any(
        len(code := _digits(raw)) in (3, 4) and code not in _PUBLIC
        for raw in _CODE.findall(_CLOCK.sub("", text))
    )


def hide_solution(text: str, pin: str, door: str) -> str:
    """The speaker reads the player's words with only the code itself covered."""
    plain = unicodedata.normalize("NFKC", text)
    spans = _spans(plain, pin, door)
    if not spans:
        return text
    out, at = "", 0
    for a, b in sorted(spans):
        if a >= at:
            out += plain[at:a] + "某串数字"
        at = max(at, b)
    return out + plain[at:]
