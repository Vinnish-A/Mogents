"""Offline regression tests for both dialogue surface cleaners."""

import pytest

from mogents.linter import ChineseSurfaceLinter
from mogents.personas import PunctuationPolicy
from mogents.v6_stage_engine import clean_v6_line


@pytest.mark.parametrize("line", [
    "我买了笔、橡皮、尺子，明天带过去；你带纸就行",
    "你先写;我去接杯水",
    "因为我出门晚了，所以没赶上车，不过雨停了，走回去也行。结果半路又下起来了",
    "哈哈哈，我把卷子拿反了😂",
    "加油！",
    "笑死，原来你也算成了负数～",
    "啊这，我还以为今天是周五呢~",
    "明天见👩‍💻",
    "我再算算(*^▽^*)",
    "我忘了乘以（x+1）",
])
def test_preserve_whole_line(line):
    policy = PunctuationPolicy(max_chars=3, max_lines=1, allow_comma=False, allow_period=False)
    result = ChineseSurfaceLinter().clean_with_policy(line, policy)
    assert result.cleaned == line
    assert result.violations == []
    assert clean_v6_line(line, act=1, speaker="寞寞", is_unpaid_cmd=False) == (line, [])


@pytest.mark.parametrize("line,expected", [
    ("（低头看卷子）我看错了", "我看错了"),
    ("行 就比划两下", "行，就比划两下"),
    ("一 二 三", "一 二 三"),
    ("你先写,我去接杯水", "你先写，我去接杯水"),
])
def test_intentional_corrections(line, expected):
    assert ChineseSurfaceLinter().clean_line(line).cleaned == expected
    assert clean_v6_line(line, act=1, speaker="寞寞", is_unpaid_cmd=False)[0] == expected


def test_story_constraints_still_apply():
    assert ChineseSurfaceLinter().clean_line("两个人一起送她走").hard_rejected
    assert ChineseSurfaceLinter().clean_line("希望对你有帮助").hard_rejected
    assert clean_v6_line("。", act=2, speaker="27", is_unpaid_cmd=False)[0] == "。"
    assert clean_v6_line("你听见了w？", act=3, speaker="芝士焗饭", is_unpaid_cmd=False)[0] == "你听见了?"
    assert clean_v6_line("还有人呀～", act=4, speaker="寞寞", is_unpaid_cmd=False)[0] == "还有人～"
    assert clean_v6_line("好！", act=1, speaker="寞寞", is_unpaid_cmd=True)[0] == ""
    assert clean_v6_line("给你唱一段", act=1, speaker="寞寞", is_unpaid_cmd=True)[0] == ""
    assert clean_v6_line("还在写定积分", act=1, speaker="寞寞", is_unpaid_cmd=False, allow_problem_prop=False)[0] == ""
