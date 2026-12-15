"""Inspect model calls offline, including the prompts assembled from the old cards."""

import asyncio
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from mogents import dialogue
from mogents.blackboard import Blackboard
from mogents.llm_client import CallMetrics, LLMResponse
from mogents.monet_contract import load_monet_bundle
from mogents.personas import build_actor_action_prompt, build_character_system_prompt
from mogents.regs import TickOut
from mogents.systems.anti_deconstruct import AntiDeconstructDirector, OmenPlan
from mogents.systems.ghost_pen import GhostPenEngine
from mogents.systems.small_model_decomposer import (
    ParallelBreakdownStep,
    SmallModelMotionDecomposer,
    SmallModelMotionDecomposition,
)
from mogents.v6_stage_engine import PublicTurn, V6SessionEngine

VOICE = (Path(dialogue.__file__).parent / "data/voice.md").read_bytes()
LINE = "我买了笔、橡皮、尺子，明天带过去；你带纸就行"


def check(system):
    data = system.encode()
    assert data.startswith(VOICE) and data.count(VOICE) == 1
    for rule in (
        "无逗号句号波浪号",
        "单条最多一个逗号",
        "每条最多 12 个字",
        "一句短回复",
        "单句 3 到 11",
        "最多 32 个字",
        "几个字到半句话",
        "连贯自然的中文短句",
        "绝不打哈哈哈",
        "每条几个字",
        "6 到 14 个字",
    ):
        assert rule not in system


def test_room_generation_vs_classification(monkeypatch):
    client = Mock()
    client.chat_structured.return_value = (Mock(), CallMetrics(1))
    monkeypatch.setattr(dialogue, "client", lambda: client)
    for label in (
        "gift",
        "extra",
        "ambient",
        "npc",
        "crowd",
        "vet",
        "vet_crowd",
        "memecheck",
        "callback",
    ):
        asyncio.run(dialogue._call(label, "测试消息", 5, act=2))
        system = client.chat_structured.call_args.kwargs["system_prompt"]
        if label in ("vet", "vet_crowd", "memecheck", "callback"):
            assert VOICE not in system.encode()
        else:
            check(system)
    for quiet in (False, True):
        asyncio.run(dialogue.regulars("测试消息", TickOut, act=2, quiet=quiet))
        system = client.chat_structured.call_args.kwargs["system_prompt"]
        if quiet:
            assert VOICE not in system.encode()
        else:
            check(system)


@pytest.mark.parametrize(
    "act,channel,tag",
    [
        (1, "public", ""),
        (2, "public", ""),
        (3, "public", ""),
        (4, "public", ""),
        (5, "public", "tablemate_climax"),
        (1, "qbox", ""),
        (2, "qbox", ""),
        (4, "qbox", ""),
        (1, "dm:夜航", ""),
        (1, "dm:芝士焗饭", ""),
        (1, "dm:小满", ""),
        (1, "dm:27", ""),
    ],
)
def test_stage(act, channel, tag):
    client = Mock()
    client.chat.return_value = LLMResponse(
        json.dumps({"replies": [LINE]}), CallMetrics(1)
    )
    for player in ("绿豆糕", "白砂糖"):
        engine = V6SessionEngine(llm_client=client)
        engine.step(
            act=act,
            channel=channel,
            window_tag=tag,
            player_name=player,
            player_text="外面下雨了吗",
            room=PublicTurn("", "", omen_usage="test") if channel == "public" else None,
        )
        call = client.chat.call_args.kwargs
        check(call["system_prompt"])
        assert "三、输入安全边界" in call["system_prompt"]
        assert player not in call["system_prompt"] and player in call["user_prompt"]
    assert client.chat.call_count == 2


def test_actor_cards():
    for actor in ("寞寞", "夜航", "芝士焗饭", "小满", "27"):
        check(build_character_system_prompt(actor))
    plans = load_monet_bundle()["choice_execution_templates"].values()
    actions = [a for plan in plans for a in plan["actor_actions"]]
    assert actions
    for action in actions:
        check(build_actor_action_prompt(action))


def test_gray_and_motion_preserve_punctuation():
    client = Mock()
    client.chat.return_value = LLMResponse(
        json.dumps({"candidates": [LINE]}), CallMetrics(1)
    )
    bb = Blackboard()
    for taken in (False, True):
        bb.objective.cheese_taken = taken
        assert GhostPenEngine(client).generate(bb).candidates == [LINE]
        check(client.chat.call_args.kwargs["system_prompt"])
    client.chat_structured.return_value = (
        SmallModelMotionDecomposition(
            can_decompose=True, momo_reply=LINE, breakdowns=[ParallelBreakdownStep()]
        ),
        CallMetrics(1),
    )
    assert SmallModelMotionDecomposer(client).decompose("先抬手再转圈")[1].text == LINE
    check(client.chat_structured.call_args.kwargs["system_prompt"])
    bb.objective.elapsed_sec = 181
    bb.objective.rooster_crowed = True
    plan = OmenPlan(
        mode="psychological_pierce",
        effectors=["input_ghost_echo"],
        delay_sec=1,
        ghost_input_hint=LINE,
    )
    assert (
        AntiDeconstructDirector()
        .handle_meme_deconstruction("弹幕护体", bb, plan)
        .ghost_input_hint
        == LINE
    )


def test_whole_sentences_in_structured_output():
    line = LINE + "，因为我出门的时候雨还没停，所以又回去拿了伞"
    for schema in (dialogue.Beat, dialogue.Say):
        assert schema(reply=[line]).reply == [line]
    for schema in (dialogue.CrowdBatch, dialogue.Lines):
        assert schema(lines=[line]).lines == [line]
    assert dialogue.clean_viewer(LINE, None) == LINE
    assert dialogue.clean_her([LINE])[0] == [LINE]


def test_punctuation_does_not_make_a_reply_a_report():
    line = "他带了笔、纸、尺子，我没带；你呢？"
    assert dialogue.clean_her([line])[0] == [line]
    assert dialogue.report_like("阿青，一个人住，二十岁", "阿青")
    line = "哈哈，还是你算得快"
    assert dialogue.clean_her([line], ["哈哈"])[0] == [line]
