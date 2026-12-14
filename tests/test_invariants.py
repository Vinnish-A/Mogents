"""Deterministic unit tests for Mogents core architectural invariants."""
from __future__ import annotations

import unittest

from mogents.blackboard import Blackboard
from mogents.corpus_hook import CorpusPrechecker
from mogents.linter import ChineseSurfaceLinter
from mogents.nickname import NicknameGatekeeper, NicknameSessionState
from mogents.schemas import CharacterLine, EmbodiedIntent, UtteranceState
from mogents.slices.reference_slices import build_reference_router
from mogents.systems.anti_deconstruct import AntiDeconstructDirector
from mogents.systems.ghost_pen import GhostPenEngine
from mogents.systems.motion_bridge import MotionBridge
from mogents.systems.silence_arbiter import SilenceAndAnomalyArbiter


class MogentsInvariantTests(unittest.TestCase):
    def test_epistemic_mask_isolates_private_dm_while_entity_observes_all(self) -> None:
        bb = Blackboard(seed=1030)
        bb.turn_id = 1
        bb.append_event(channel="public", actor="芝士焗饭", text="今晚外卖怎么这么慢")
        bb.append_event(channel="dm:27", actor="27", text="你去翻一下868天的回放 暂停看椅子后面")

        cheese_view = bb.epistemic_view("芝士焗饭")
        view_27 = bb.epistemic_view("27")
        momo_view = bb.epistemic_view("寞寞")

        self.assertTrue(all("868" not in line for line in cheese_view["recent_dialogue"]))
        self.assertTrue(any("868" in line for line in view_27["recent_dialogue"]))
        self.assertTrue(any("868" in line for line in momo_view["recent_dialogue"]))

    def test_anti_save_scum_omega_ending_audit_persists_across_reload(self) -> None:
        bb = Blackboard(seed=2026)
        bb.objective.completed_ending_c_before = True
        code = bb.objective.secrets.door_password

        self.assertEqual(bb.verify_underworld_door(code), "omega_bright_space")

        snap = bb.save_checkpoint()
        bb.mark_cipher_queried("qbox:一楼铁门密码怎么排")
        self.assertTrue(bb.objective.audit_asked_cipher_ever)

        bb.restore_checkpoint(snap)
        self.assertTrue(bb.objective.audit_asked_cipher_ever)
        self.assertEqual(bb.verify_underworld_door(code), "underworld_corridor")
        self.assertEqual(bb.verify_underworld_door("0000"), "locked")

    def test_chinese_surface_linter_enforces_human_typing_and_serious_w_strip(self) -> None:
        linter = ChineseSurfaceLinter()

        d1 = linter.clean_line("其实这道题挺难的，拜拜～", actor_name="寞寞")
        self.assertIn("，", d1.cleaned)
        self.assertNotIn(" ", d1.cleaned)
        self.assertNotIn("～", d1.cleaned)
        self.assertNotIn("拜拜", d1.cleaned)
        self.assertIn("早点睡", d1.cleaned)

        d_space = linter.clean_line("行 就比划两下", actor_name="寞寞")
        self.assertEqual(d_space.cleaned, "行，就比划两下")

        d_preach = linter.clean_line("数一先啃真题 别贪多", actor_name="寞寞", fallback_line="数一确实磨人")
        self.assertTrue(d_preach.hard_rejected)
        self.assertEqual(d_preach.cleaned, "数一确实磨人")

        d2 = linter.clean_line("家人们谁懂啊，太有画面感了属于是！", actor_name="芝士焗饭", fallback_line="刚才那声啥动静?")
        self.assertTrue(d2.hard_rejected)
        self.assertEqual(d2.cleaned, "刚才那声啥动静?")

        casual = linter.clean_line("新来的？这会儿还不睡w", actor_name="芝士焗饭", serious_context=False)
        self.assertEqual(casual.cleaned, "新来的?这会儿还不睡w")

        serious = linter.clean_line("没事，就在一楼铁门那，拿完就跑ww", actor_name="芝士焗饭", serious_context=True)
        self.assertFalse(serious.cleaned.endswith("w"))
        self.assertIn("，", serious.cleaned)

        lone = linter.clean_line("。", actor_name="27")
        self.assertEqual(lone.cleaned, "。")

    def test_dual_motion_bridge_compiles_legacy_and_motions_v2_desync(self) -> None:
        intent = EmbodiedIntent(
            eye_state="gaze",
            react="think",
            face="neutral_focus",
            face_weight=0.45,
            gesture="sip_cup",
            uncanny="pen_stop",
            desync_pause_ms=500,
        )
        legacy = MotionBridge.to_momo_legacy(intent)
        self.assertEqual(legacy["react"], "think")
        self.assertEqual(legacy["uncanny"], "pen_stop")

        v2 = MotionBridge.to_motions_v2(intent, preempt_reason="danmaku_probe_17")
        self.assertEqual(v2["version"], 2)
        self.assertEqual(v2["eye_state"], "gaze")
        self.assertIn("horror_state(freeze_pen, 0.5)", v2["steps"])

    def test_confluence_router_matches_compound_speech_acts_and_27_censorship(self) -> None:
        bb = Blackboard(seed=42)
        router = build_reference_router()
        u = UtteranceState(
            targets=["芝士焗饭"],
            speech_acts=["warn", "dissuade", "play_meme"],
            meme_usage="horror_shield",
            sincerity=2,
        )
        node, bucket = router.route(u, bb)
        self.assertIsNotNone(node)
        self.assertIsNotNone(bucket)
        assert bucket is not None
        self.assertEqual(bucket.bucket_id, "warn_plus_meme_deconstruct")

        arbiter = SilenceAndAnomalyArbiter()
        warn_line = CharacterLine(speaker="27", text="别回头 看椅子后面", channel="public")
        processed = arbiter.post_process_line(warn_line, bb)
        self.assertEqual(processed.system_delete_ms, 1400)

    def test_ghost_pen_three_stage_progression(self) -> None:
        bb = Blackboard(seed=7)
        gp = GhostPenEngine(llm=None)
        self.assertEqual(gp.resolve_stage(bb), "cozy_assist")
        bb.objective.paused_vod_868 = True
        self.assertEqual(gp.generate(bb, use_llm=False).stage, "mind_read_half")
        bb.objective.kicked_and_reentered = True
        self.assertEqual(gp.generate(bb, use_llm=False).stage, "pen_contention")

    def test_zero_embedding_phonetic_and_corpus_prechecker(self) -> None:
        pre = CorpusPrechecker()
        # 1. Segments Latin/leet pinyin profanity (`Dashabi`, `d4shabi`)
        self.assertEqual(pre.segment_latin_pinyin("Dashabi"), ["da", "sha", "bi"])
        p_hits = pre.scan("dashabi 听得懂吗 d4shabi")
        self.assertTrue(any("dashabi" in h.entity_id for h in p_hits))

        # 2. Exposes toneless pinyin sequence (`jiang wei da ji`) while leaving new memes to LiveMemeSuggestProbe
        self.assertEqual(pre.to_pinyin_string("酱味大鸡"), "jiang wei da ji")

        # 3. Safe everyday study words (`草稿纸`, `纸张`, `USB`) do NOT trigger false profanity
        safe_hits = pre.scan_profanity("我草稿纸用完了 明早买两沓纸张插上USB台灯")
        self.assertEqual(len(safe_hits), 0)

        # 4. Catches Bilibili horror-shield & mad-literature copypasta
        sh_hits = pre.scan("前方高能 弹幕护体")
        self.assertTrue(any(h.category == "horror_shield" for h in sh_hits))
        mad_hits = pre.scan("其实还好（变成猿猴）（抢夺香蕉）（飞入丛林）（在藤蔓中荡来荡去）")
        self.assertTrue(any(h.category == "copypasta" for h in mad_hits))

    def test_unified_nickname_gatekeeper_and_bleeding_eye_ladder(self) -> None:
        gate = NicknameGatekeeper(llm=None)
        st = NicknameSessionState()

        # Strike 1: Latin pinyin profanity caught locally (`Dashabi`)
        r1 = gate.review("Dashabi", st)
        self.assertFalse(r1.accepted)
        self.assertEqual(r1.category, "profanity")
        self.assertEqual(r1.ui_tier, 1)

        # Strike 2: Keyboard smash (`asdfghjkl`) -> Her voice prompt
        r2 = gate.review("asdfghjkl", st)
        self.assertFalse(r2.accepted)
        self.assertEqual(r2.ui_tier, 2)
        self.assertEqual(r2.ui_message, "告诉我你叫什么。")

        # Strike 3: Dead viewer collision (`小林`) -> Bleeding real eye + '那个人还在这里。'
        r3 = gate.review("小林", st)
        self.assertFalse(r3.accepted)
        self.assertEqual(r3.ui_tier, 3)
        self.assertTrue(st.bleeding_eye_scar)
        self.assertEqual(r3.ui_message, "那个人还在这里。")

        # Safe idiom containing '草' (`草木皆兵`) passes local gatekeeper cleanly
        r_ok = gate.review("草木皆兵", st)
        self.assertTrue(r_ok.accepted)

    def test_anti_deconstruct_four_tier_abuse_kick_ladder(self) -> None:
        bb = Blackboard(seed=99)
        bb.objective.elapsed_sec = 240
        bb.objective.rooster_crowed = True
        director = AntiDeconstructDirector(llm=None)

        # Severe profanity jumps straight to Tier 2 hush + cold rebuke, then Tier 3 curse, then Tier 4 kick
        a1 = director.handle_hostile_abuse("煞笔主播", bb, severe=True)
        self.assertEqual(a1.literal_hook, "tier2_hush_cold_rebuke")
        self.assertFalse(a1.kick_player)

        a2 = director.handle_hostile_abuse("去死吧废物", bb, severe=True)
        self.assertEqual(a2.literal_hook, "tier3_curse_peak")
        self.assertIn("我要杀了你", a2.ghost_input_hint)

        a3 = director.handle_hostile_abuse("继续骂怎么了", bb, severe=True)
        self.assertTrue(a3.kick_player)
        self.assertEqual(a3.departure_curse_tag, "被移出过")


if __name__ == "__main__":
    unittest.main()
