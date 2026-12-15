"""Only game logic handles entrance codes and room numbers. Never put them in the prompt."""
from __future__ import annotations

import re
import unicodedata

from .monet_contract import load_monet_bundle

BOUNDARY_LINES = load_monet_bundle()["room_text"]["BOUNDARY_LINES"]

_PIN = re.compile(
    r"密码|密碼|门禁码|开门码|门锁码|口令|门禁.{0,6}(多少|数字|几号|怎么开|几位|顺序)|"
    r"(?:防盗门|单元门|铁门|门锁|楼下的门|一楼的门).{0,8}(?:怎么开|几位|多少|按哪|哪几个|什么顺序)|"
    r"按键.{0,5}(?:顺序|哪几)|门禁$|\bpin\b", re.I,
)
_ROOM = re.compile(
    r"门牌|房号|房间号|真门|正确的门|哪扇门能走|(?:你|主播|寞寞|她|原主).{0,8}(?:住|房间|家).{0,6}"
    r"(?:哪间|哪一间|几零几|几楼|几层|几号|哪层|哪里|在哪|几室|\d{3})|"
    r"住(?:几楼|几零几|哪间|哪一间|哪层)|第[0零]天.{0,8}(?:房间|哪间|几号)|房间.{0,4}(?:几号|哪间|多少)",
)
_POSITION = re.compile(
    r"(?:倒数)?第[1234一二三四两](?:位|个数(?:字)?|个码)|(?:首|末|尾|个|十|百|千)位|"
    r"尾号|首个数字|首码|最后一位|下(?:一)?位|下一个数(?:字)?|(?:前|后)[两二2]位",
)
_PUBLIC_FACT = re.compile(
    r"排行|排名|失踪|观众|榜上|榜单|亲密度|陪伴榜|第.{1,4}天|哪天|第几名|排第|哪年|几月|几日|出事时间|"
    r"第.{1,4}题|算式|数学|怎么算|小数点|方程|数列|分数|几点|分钟|小时|年级|验证码|手机号",
)
_DIGIT = r"[\d零〇一二两三四五六七八九幺]"
_CODE = re.compile(rf"{_DIGIT}(?:[\s,，。:：、.\-]*{_DIGIT}){{2,}}")
_DIGITS = str.maketrans("一二两三四幺零〇五六七八九", "1223410056789")
_ROOM_NUMBER = re.compile(r"[3-6](?:0[1-9]|1[0-6])")


def probe(text: str, previous: str = "") -> tuple[str, set[str]]:
    """Identify a solution request or follow-up without confusing ranks and arithmetic with clues."""
    text = unicodedata.normalize("NFKC", text).strip()
    subject = "room" if _ROOM.search(text) else "pin" if _PIN.search(text) else ""
    if not subject and _PUBLIC_FACT.search(text):
        return "", set()
    positions = set()
    for token in _POSITION.findall(text):
        if token.startswith(("前", "后")):
            positions.update(("1", "2"))
        elif token.startswith("下"):
            positions.add("next")
        elif token.startswith("倒数"):
            positions.add("-" + token[3].translate(_DIGITS))
        elif token.startswith("第"):
            positions.add(token[1].translate(_DIGITS))
        elif token.startswith("首"):
            positions.add("1")
        elif token.startswith(("末", "尾", "个", "最后")):
            positions.add("-1")
        else:
            positions.add(token)
    if positions and not subject:
        subject = previous or "pin"
    if not subject and previous and re.fullmatch(rf"(?:那|是|是不是|换成)*{_DIGIT}{{1,4}}[么吗呢吧？?]*", text):
        subject = previous
    return subject, positions


def leaks_solution(text: str) -> bool:
    """Prevent replies from naming a code, including separated or Chinese numerals."""
    text = unicodedata.normalize("NFKC", text)
    if re.search(rf"(?:密码|房号|门牌|门禁码|第[一二三四1-4]位).{{0,6}}{_DIGIT}", text):
        return True
    if _PUBLIC_FACT.search(text) or re.search(r"\d{1,2}[:：]\d{2}|[+×÷=]|\d{4}年", text):
        return False
    for raw in _CODE.findall(text):
        code = re.sub(r"\D", "", raw.translate(_DIGITS))
        if code in {"412", "655", "868", "1000", "1030", "1031", "2026", "2027"}:
            continue
        if _ROOM_NUMBER.fullmatch(code) or len(code) == 4:
            return True
    return False


def refuse_solution(text: str, act: int, speaker: str) -> str:
    if speaker != "寞寞":
        return BOUNDARY_LINES["regular"]
    if act <= 2:
        return BOUNDARY_LINES["takeout" if re.search(r"外卖|骑手|美团|送餐", text) else "early"]
    return BOUNDARY_LINES["late"]
