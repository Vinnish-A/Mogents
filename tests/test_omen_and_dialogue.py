"""Story-scoped dialogue cleanup, omen planning and offence escalation."""
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from mogents import dialogue
from mogents.blackboard import Blackboard
from mogents.linter import ChineseSurfaceLinter
from mogents.monet_contract import load_monet_bundle
from mogents.schemas import UtteranceState
from mogents.slices.reference_slices import build_reference_router
from mogents.systems.anti_deconstruct import AntiDeconstructDirector, OMEN_OUTPUT_RULE, OmenPlan
from mogents.systems.ghost_pen import GhostPenEngine
from mogents.v6_stage_engine import clean_v6_line


@pytest.mark.parametrize("line", ["别说再见", "我在看着你", "别说拜拜", "不要打886"])
def test_dialogue_preserves_meaning(line):
    result = ChineseSurfaceLinter().clean_line(line, actor_name="寞寞")
    assert not result.hard_rejected and result.cleaned == line
    assert dialogue.clean_her([line])[0] == [line]
    assert clean_v6_line(line, act=3, speaker="寞寞", is_unpaid_cmd=False)[0] == line


def test_warning_about_cheese_uses_public_departure_only():
    scene = load_monet_bundle()["room_text"]["SCENE"]
    for acts in (["warn"], ["warn", "play_meme"]):
        request = UtteranceState(targets=["芝士焗饭"], speech_acts=acts)
        _, bucket = build_reference_router().route(request, Blackboard())
        assert scene["芝士焗饭:leave"] in bucket.actor_instruction
        assert scene["芝士焗饭:last"] not in bucket.actor_instruction
        assert bucket.fallback_reply == ""
    path = Path(dialogue.__file__).parent / "data/eval/realistic_stream_eval.jsonl"
    case = next(row for row in map(json.loads, path.read_text().splitlines()) if row["id"] == "RS_005")
    assert case["context"] == ["芝士焗饭: 太饿了，下去拿个外卖，很快回来"]


def test_ghost_pen_uses_facts_as_context_not_player_lines():
    llm = Mock()
    llm.chat.return_value.content = json.dumps({"candidates": ["刚才那句是谁发的"]})
    ghost = GhostPenEngine(llm)
    bb = Blackboard()
    bb.objective.paused_vod_868 = True
    assert all("芝士" not in line for line in ghost.generate(bb, use_llm=False).candidates)
    bb.objective.cheese_taken = True
    result = ghost.generate(bb)
    scene = load_monet_bundle()["room_text"]["SCENE"]["芝士焗饭:last"]
    assert scene in json.loads(llm.chat.call_args.kwargs["user_prompt"])["recent_triggers"]
    assert result.candidates == ["刚才那句是谁发的"]


def test_omen_prompt_is_for_an_already_confirmed_meme():
    assert "已确认玩梗" in OMEN_OUTPUT_RULE and "signals.omen" in OMEN_OUTPUT_RULE
    for rule in ("psychological_pierce", "停笔", "不带任何火气", "literal_omen",
                 "4 到 15", "hollow_parrot", "机械复读", "外层 replies"):
        assert rule in OMEN_OUTPUT_RULE
    assert "6 到 14" not in OMEN_OUTPUT_RULE
    assert "momo_line" not in OMEN_OUTPUT_RULE


@pytest.mark.parametrize("delay", [4, 15])
def test_literal_omen_schedules_without_generating_a_line(delay):
    bb = Blackboard()
    bb.objective.elapsed_sec = 181
    bb.objective.rooster_crowed = True
    plan = OmenPlan(mode="literal_omen", effectors=["lamp_cold_out", "cocoa_steam_stop"], delay_sec=delay)
    result = AntiDeconstructDirector().handle_meme_deconstruction("凉透了", bb, plan)
    assert result.lines == [] and result.tier == 0
    assert [s.delay_sec for s in result.scheduled_effectors] == [delay, delay]
    assert [s.effector_id for s in result.scheduled_effectors] == plan.effectors


@pytest.mark.parametrize("overrides", [
    {"delay_sec": 3}, {"delay_sec": 16}, {"effectors": ["invented_id"]}, {"effectors": []},
    {"effectors": ["lamp_cold_out", "cocoa_steam_stop", "ui_coin_josspaper"]},
    {"momo_line": "重复的回复"},
])
def test_omen_rejects_invalid_plans(overrides):
    plan = dict(mode="literal_omen", effectors=["lamp_cold_out"], delay_sec=6)
    with pytest.raises(ValidationError):
        OmenPlan.model_validate(plan | overrides)


def test_pre_gate_note_spam_retraction_and_pierce():
    bb = Blackboard()
    director = AntiDeconstructDirector()
    symbols = OmenPlan(mode="hollow_parrot", effectors=["pencil_inscribe"], delay_sec=1)
    first = director.handle_meme_deconstruction("666", bb, symbols)
    assert first.scheduled_effectors[0].effector_id == "pencil_inscribe"
    bb.objective.elapsed_sec = 240
    bb.objective.rooster_crowed = True
    second = director.handle_meme_deconstruction("666", bb, symbols)
    assert second.scheduled_effectors[0].effector_id == "chat_sync_parrot_retract"
    seen = OmenPlan(mode="psychological_pierce", effectors=["momo_pen_hard_freeze"], delay_sec=1)
    third = director.handle_meme_deconstruction("弹幕护体", bb, seen)
    assert third.embodied.uncanny == "pen_stop"
    assert third.embodied.eye_state == "gaze"
    assert not third.lines and director.abuse_tier == 0


def test_four_offence_tiers_and_cap():
    d = AntiDeconstructDirector()
    bb = Blackboard()
    assert d.abuse_tier == 0
    first = d.handle_hostile_abuse("起哄", bb, severe=False)
    assert first.tier == d.abuse_tier == 1
    assert [line.speaker for line in first.lines] == ["小满"]
    trust = bb.inferred.trust.copy()
    second = d.handle_hostile_abuse("挑衅", bb)
    assert second.tier == d.abuse_tier == 2
    assert second.scheduled_effectors[0].effector_id == "momo_pen_hard_freeze"
    for actor in ("夜航", "芝士焗饭", "小满"):
        assert bb.inferred.trust[actor] == trust[actor] - 20
    third = d.handle_hostile_abuse("挑衅", bb)
    assert third.tier == d.abuse_tier == 3
    assert third.ghost_input_hint and not third.kick_player
    for _ in range(2):
        last = d.handle_hostile_abuse("挑衅", bb)
        assert last.tier == d.abuse_tier == 4
        assert last.kick_player and last.departure_curse_tag == "被移出过"
    separate = AntiDeconstructDirector()
    assert separate.handle_hostile_abuse("重度辱骂", Blackboard()).tier == 2
