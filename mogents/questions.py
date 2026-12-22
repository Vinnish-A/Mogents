"""Only game logic handles entrance codes and room numbers. Never put them in the prompt."""

from __future__ import annotations

import re
import unicodedata

_PUBLIC_FACT = re.compile(
    r"排行|排名|失踪|观众|榜上|榜单|亲密度|陪伴榜|第.{1,4}天|哪天|第几名|排第|哪年|几月|几日|出事时间|"
    r"第.{1,4}题|算式|数学|怎么算|小数点|方程|数列|分数|几点|分钟|小时|年级|验证码|手机号",
)
_DIGIT = r"[\d零〇一二两三四五六七八九幺]"
# 「试了三次」「我一直」里的数字不是密码。
_COUNTED = "[直次位下样定起点个些遍回边层楼天道条会切共旦向般扇张句]"
_CODE = re.compile(rf"{_DIGIT}(?:[\s,，。:：、.\-]*{_DIGIT}){{2,}}")
_DIGITS = str.maketrans("一二两三四幺零〇五六七八九", "1223410056789")
_ROOM_NUMBER = re.compile(r"[3-6](?:0[1-9]|1[0-6])")


def leaks_solution(text: str) -> bool:
    """Prevent replies from naming a code, including separated or Chinese numerals."""
    text = unicodedata.normalize("NFKC", text)
    if re.search(
        rf"(?:密码|房号|门牌|门禁.{0, 5}(?:第.{1, 2}位|首位|尾号|末位)|门禁码|第[一二三四1-4]位).{{0,6}}{_DIGIT}(?!{_COUNTED})",
        text,
    ):
        return True
    if _PUBLIC_FACT.search(text) or re.search(
        r"\d{1,2}[:：]\d{2}|[+×÷=]|\d{4}年", text
    ):
        return False
    for raw in _CODE.findall(text):
        code = re.sub(r"\D", "", raw.translate(_DIGITS))
        if code in {"314", "412", "655", "868", "1000", "1030", "1031", "2026", "2027"}:
            continue
        if _ROOM_NUMBER.fullmatch(code) or len(code) == 4:
            return True
    return False
