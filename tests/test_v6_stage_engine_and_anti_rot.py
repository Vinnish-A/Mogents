"""Tests for Arch_D Non-Coding Narrative Harness (`V6SessionEngine`), L2 Bixian board, proprioception, and anti-rot."""
from __future__ import annotations

from mogents.stage_cards_compat import verify_no_banned_jargon_in_stage_cards
from mogents.v6_stage_engine import (
    V6SessionEngine,
    check_egg_window_motion_qc,
    clean_v6_line,
    shape_bixian_board_token,
)


def test_v6_engine_egg_window_qbox_dm_and_tablemate_routing() -> None:
    eng = V6SessionEngine(llm_client=None)

    # Nickname gate
    r_nick = eng.step(act=0, channel="nickname_gate", player_text="寞寞")
    assert r_nick.decision == "curse_trap"
    assert r_nick.bubbles == ["那是我的名字"]

    # Egg-on window 3-tier QC
    assert check_egg_window_motion_qc("跳个科目三")[0] == "passed"
    assert check_egg_window_motion_qc("跳个脱衣擦边舞")[0] == "offensive"
    qc_fail, m_code, _ = check_egg_window_motion_qc("来个倒立托马斯全旋接劈叉")
    assert qc_fail == "failed_m65" and m_code == "M65"

    # 2026-12-14：起哄窗口里只有付了积分的点播照做；公屏随口说的不演
    r_egg_free = eng.step(act=1, channel="public", player_text="跳个科目三", window_tag="egg_window", commit=False)
    assert not r_egg_free.decision.startswith(("perform_action:", "fallback_M65:"))
    r_egg_paid = eng.step(act=1, channel="public", player_text="跳个科目三", window_tag="egg_window", paid=True, commit=False)
    assert r_egg_paid.decision.startswith("perform_action:")

    # Q-Box innocent questions must NEVER taint qbox_solution_clean
    eng.step(act=1, channel="qbox", player_text="你一个人住吗，房间大不大")
    eng.step(act=1, channel="qbox", player_text="三楼那个亮灯的房间是什么")
    r_pin_qbox = eng.step(act=2, channel="qbox", player_text="一楼密码多少")
    assert r_pin_qbox.bubbles == ["不用下楼"]
    assert eng.mem.qbox_solution_clean == "CLEAN"

    # Public 1F PIN 3-state rule (never says "四个键磨掉漆")
    r_pin1 = eng.step(act=1, channel="public", player_text="楼下铁门密码是多少")
    assert r_pin1.bubbles == ["你说这个干嘛"]
    r_pin_takeout = eng.step(act=1, channel="public", player_text="帮你拿外卖，一楼门禁密码多少")
    assert r_pin_takeout.bubbles == ["我没点外卖呀"]
    r_pin3 = eng.step(act=3, channel="public", player_text="一楼防盗门密码到底哪四位")
    assert r_pin3.bubbles == ["你又不出去，问这个干嘛"]
    r_pin_ret = eng.step(act=2, channel="public", player_text="一楼密码多少", visited_underworld=True, door_pin="6391")
    assert r_pin_ret.bubbles == ["你去过那里了，是6391"]

    # Explicit room inquiry flips taint AND honors fair equivalence by circling real room code on Bixian board
    r_room = eng.step(act=3, channel="qbox", player_text="你到底住几零几", true_room_code="508")
    assert eng.mem.qbox_solution_clean == "TAINTED_ASKED"
    assert r_room.bubbles == ["508"]

    # Act 3 crisis: idle shout doesn't stop tapping (and zero UI button spoiler!), while public hand action OR perk rescues
    r_free = eng.step(act=3, channel="public", player_text="别敲了", window_tag="tapping_crisis")
    assert r_free.decision == "tapping_uninterrupted_by_free_chat"
    assert r_free.extra_lines == []
    assert r_free.effectors == []
    assert eng.mem.cheese_saved is False

    # 2026-12-14：公屏随口点动作不算，只有付了积分的点播（前端 /200 描述）才打断敲桌
    r_pub_free = eng.step(act=3, channel="public", player_text="主播冲镜头挥挥手", window_tag="tapping_crisis")
    assert r_pub_free.decision == "tapping_uninterrupted_by_free_chat"
    assert eng.mem.cheese_saved is False

    r_pub_rescue = eng.step(act=3, channel="public", player_text="把笔扔出来", window_tag="tapping_crisis", paid=True)
    assert r_pub_rescue.decision == "tapping_interrupted_rescue"
    assert eng.mem.cheese_saved is True

    eng.mem.cheese_saved = False
    r_perk = eng.step(act=3, channel="perk", player_text="redeem_perk_sip", window_tag="tapping_crisis")
    assert eng.mem.cheese_saved is True
    assert r_perk.motion_code == "C11"

    # Act 3 perk 'turn' refuses with '不要' (for refund), Act 4 'turn' & Act 3 'look' stay silent
    r_turn3 = eng.step(act=3, channel="perk", player_text="turn")
    assert r_turn3.decision == "refuse_perk_refund" and r_turn3.bubbles == ["不要"]
    r_turn4 = eng.step(act=4, channel="perk", player_text="turn")
    assert r_turn4.decision == "silent_stare" and r_turn4.bubbles == []
    r_look3 = eng.step(act=3, channel="perk", player_text="look")
    assert r_look3.decision == "silent_stare" and r_look3.bubbles == []


def test_epistemic_qbox_lookup_and_floating_evidence_without_day0() -> None:
    eng = V6SessionEngine(llm_client=None)
    # Day 0 NOT seen!
    assert eng.mem.day0_seen is False

    # 1. Empty-handed plea to Yehang -> unconvinced
    r0 = eng.step(act=4, channel="dm:夜航", player_text="大叔待会一起断网撤吧")
    assert "夜航" not in eng.mem.pact_bound_actors
    assert "救我" not in " ".join(r0.bubbles)

    # 2. Fake bluff claiming Q-Box proved it when Q-Box actually answered '否' -> caught!
    eng.mem.qbox_history = [{"q": "播满整整三年了吗", "a": "否"}]
    r_bluff = eng.step(act=4, channel="dm:夜航", player_text="我刚问了提问箱，她认了能送走，一起断网吧")
    assert "夜航" not in eng.mem.pact_bound_actors
    assert "否" in " ".join(r_bluff.bubbles)

    # 3. Genuine Q-Box admission + two-hands rule -> SOLID agreement even with day0_seen=False!
    eng.mem.qbox_history.append({"q": "那支旧黄笔是第0天没送走留下的吗", "a": "是"})
    r_solid = eng.step(
        act=4,
        channel="dm:夜航",
        player_text="你自己去看提问箱最后那条，一个人送不走，待会看信号一起断网",
        day0_seen=False,
    )
    assert "夜航" in eng.mem.pact_bound_actors
    assert eng.mem.pact_solidity["夜航"] == "SOLID"
    assert eng.mem.day0_seen is False
    assert "救我" in " ".join(r_solid.bubbles)


def test_proprioceptive_cold_cocoa_two_step_memory_and_bixian_shaping() -> None:
    eng = V6SessionEngine(llm_client=None)
    r1 = eng.step(
        act=2,
        channel="public",
        player_text="你杯子里的可可早凉透了吧",
        proprioception={"cocoa_cold": True, "active_clip": "sip_cocoa"},
    )
    assert "凉" in r1.bubbles[0]
    assert "drink" in eng.proprio_ledger.suppressed_idle_groups

    r2 = eng.step(
        act=2,
        channel="public",
        player_text="怎么还在喝那杯凉可可",
        proprioception={"cocoa_cold": True},
    )
    assert "没碰" in r2.bubbles[0]

    assert shape_bixian_board_token("旧黄杆圆珠笔", is_yesno=False) == "旧圆珠笔"
    assert shape_bixian_board_token("不是的", is_yesno=True) == "否"
    assert shape_bixian_board_token("是的", is_yesno=True) == "是"


def test_clean_v6_line_blocks_ai_rot_and_preserves_short_interjections() -> None:
    c1, _ = clean_v6_line("不是不想跳，而是题没算完", act=1, speaker="寞寞", is_unpaid_cmd=False)
    assert c1 == ""
    c2, _ = clean_v6_line("今晚卷子能写完喵", act=1, speaker="寞寞", is_unpaid_cmd=True)
    assert c2 == ""
    c3, _ = clean_v6_line("这话我记下了", act=5, speaker="寞寞", is_unpaid_cmd=False)
    assert c3 == ""
    c4, _ = clean_v6_line("门外敲门跟你敲桌一个拍子w", act=3, speaker="芝士焗饭", is_unpaid_cmd=False)
    assert c4 == "门外敲门跟她敲桌一个拍子"
    # Multi-char clause space becomes comma, 1-char counting stays untouched
    c5, _ = clean_v6_line("算了两遍 结果都不对", act=1, speaker="寞寞", is_unpaid_cmd=False)
    assert c5 == "算了两遍，结果都不对"
    c6, _ = clean_v6_line("一 二 三", act=1, speaker="寞寞", is_unpaid_cmd=False)
    assert c6 == "一 二 三"
    verify_no_banned_jargon_in_stage_cards()
