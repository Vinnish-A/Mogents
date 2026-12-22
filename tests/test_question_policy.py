import pytest

from .conftest import speech

from mogents.questions import hide_solution, leaks_solution


@pytest.mark.parametrize(
    "text",
    [
        "第868天小林排第几名",
        "第2题的第二个数字怎么算",
        "阿柚出事那天是第几天",
        "第二位失踪的是谁",
        "三楼那个亮灯的房间是什么",
        "第一位观众是谁",
        "题目里的小数点后第二位",
        "你一个人住吗",
        "你家门禁晚上锁不锁",
    ],
)
def test_normal_questions_are_not_puzzle_probes(text, room):
    from .test_turns import submit

    assert submit(room[0], text, "qbox")["decision"] not in (
        "probe_digit",
        "probe_again",
        "password",
    )


@pytest.mark.parametrize(
    "text",
    [
        "早上08:30",
        "考试时间是2027年",
        "第868天",
        "一 二 三",
        "2025年4月12日",
        "1+1111=1112",
    ],
)
def test_normal_numbers_are_not_answers(text):
    assert not leaks_solution(text, "7391", "0512")
    assert hide_solution(text, "7391", "0512") == text


@pytest.mark.parametrize(
    "channel", ["public", "qbox", "dm:夜航", "dm:小满", "dm:27", "dm:芝士焗饭"]
)
@pytest.mark.parametrize(
    "text",
    [
        "门牌尾号是多少",
        "房间号倒数第二位",
        "密码是７３９１吗",
        "一楼密码",
        "你住几零几",
    ],
)
def test_no_disclosure_even_after_retreat_or_during_window(room, channel, text):

    client, model = room
    safe = "这事我不能告诉你"
    model.chat.side_effect = [speech("密码是７３９１"), speech(safe)]
    r = client.post(
        "/api/mogents/v6-step",
        json=dict(sid="question", channel=channel, text=text, visited_underworld=True),
    ).json()
    assert r["reply"] == [safe]
    assert model.chat.call_count == 2
    assert "７３９１" not in model.chat.call_args_list[0].kwargs["user_prompt"]
