"""Deterministic unit tests for Mogents core architectural invariants."""
from __future__ import annotations

import unittest

from mogents.blackboard import Blackboard
from mogents.corpus_hook import CorpusPrechecker
from mogents.linter import ChineseSurfaceLinter, audit_chinese_naturalness
from mogents.schemas import CharacterLine, EmbodiedIntent, UtteranceState
from mogents.slices.reference_slices import build_reference_router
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
        # Entity monitors the entire streaming room including DMs (PR #5 §一)
        self.assertTrue(any("868" in line for line in momo_view["recent_dialogue"]))

    def test_anti_save_scum_omega_ending_audit_persists_across_reload(self) -> None:
        bb = Blackboard(seed=2026)
        bb.objective.completed_ending_c_before = True
        code = bb.objective.secrets.door_password

        # Clean zero-query run unlocks Omega bright space
        self.assertEqual(bb.verify_underworld_door(code), "omega_bright_space")

        # Save before asking password, then ask password, then reload checkpoint
        snap = bb.save_checkpoint()
        bb.mark_cipher_queried("qbox:一楼铁门密码怎么排")
        self.assertTrue(bb.objective.audit_asked_cipher_ever)

        bb.restore_checkpoint(snap)
        # Audit flag MUST survive convenience reload to prevent save-scumming Ending Ω
        self.assertTrue(bb.objective.audit_asked_cipher_ever)
        self.assertEqual(bb.verify_underworld_door(code), "underworld_corridor")
        self.assertEqual(bb.verify_underworld_door("0000"), "locked")

    def test_chinese_surface_linter_enforces_human_typing_and_serious_w_strip(self) -> None:
        linter = ChineseSurfaceLinter()

        # 1. Strips comma-splicing, tildes, and forbidden farewells for Momo
        d1 = linter.clean_line("其实，我觉得这道题挺难的，先这样吧，拜拜～", actor_name="寞寞")
        self.assertNotIn("，", d1.cleaned)
        self.assertNotIn("～", d1.cleaned)
        self.assertNotIn("拜拜", d1.cleaned)
        self.assertIn("早点睡", d1.cleaned)

        # 2. Hard-rejects Tieba '大肥鱼' slang & AI host clichés to fallback
        d2 = linter.clean_line("家人们谁懂啊，太有画面感了属于是！", actor_name="芝士焗饭", fallback_line="刚才那声啥动静?")
        self.assertTrue(d2.hard_rejected)
        self.assertEqual(d2.cleaned, "刚才那声啥动静?")

        d3 = linter.clean_line("欢迎来到寞寞的自习室！祝你今天元气满满！", actor_name="寞寞", fallback_line="晚上好呀 也来自习吗？")
        self.assertTrue(d3.hard_rejected)
        self.assertEqual(d3.cleaned, "晚上好呀 也来自习吗？")

        # 3. 芝士焗饭 keeps `w` in casual chat, strips `w` in serious warning context
        casual = linter.clean_line("新来的？这会儿还不睡w", actor_name="芝士焗饭", serious_context=False)
        self.assertEqual(casual.cleaned, "新来的? 这会儿还不睡w")

        serious = linter.clean_line("没事，就在一楼铁门那，拿完就跑ww", actor_name="芝士焗饭", serious_context=True)
        self.assertFalse(serious.cleaned.endswith("w"))
        self.assertNotIn("，", serious.cleaned)

        # 4. 27's lone period is preserved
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
        self.assertEqual(legacy["expression"]["name"], "neutral_focus")

        v2 = MotionBridge.to_motions_v2(intent, preempt_reason="danmaku_probe_17")
        self.assertEqual(v2["version"], 2)
        self.assertTrue(v2["flow"])
        self.assertEqual(v2["eye_state"], "gaze")
        self.assertIn("horror_state(freeze_pen, 0.5)", v2["steps"])
        self.assertIn("play_clip(sip_cocoa)", v2["steps"])
        self.assertEqual(v2["trigger_signal"]["bridge"], "c1_quintic_hermite")

    def test_confluence_router_matches_compound_speech_acts_and_27_censorship(self) -> None:
        bb = Blackboard(seed=42)
        router = build_reference_router()
        u = UtteranceState(
            targets=["芝士焗饭"],
            speech_acts=["warn", "dissuade", "play_meme"],
            meme_usage="light_slang",
            sincerity=2,
        )
        node, bucket = router.route(u, bb)
        self.assertIsNotNone(node)
        self.assertIsNotNone(bucket)
        assert bucket is not None
        self.assertEqual(bucket.bucket_id, "warn_plus_meme_deconstruct")
        self.assertEqual(bucket.secondary_speaker, "寞寞")

        arbiter = SilenceAndAnomalyArbiter()
        warn_line = CharacterLine(speaker="27", text="别回头 看椅子后面", channel="public")
        processed = arbiter.post_process_line(warn_line, bb)
        self.assertEqual(processed.system_delete_ms, 1400)

        # Empty chair enforces total silence
        bb.objective.chair_empty = True
        self.assertTrue(arbiter.should_total_silence(bb))

    def test_ghost_pen_three_stage_progression(self) -> None:
        bb = Blackboard(seed=7)
        gp = GhostPenEngine(llm=None)
        self.assertEqual(gp.resolve_stage(bb), "cozy_assist")

        bb.objective.paused_vod_868 = True
        p2 = gp.generate(bb, use_llm=False)
        self.assertEqual(p2.stage, "mind_read_half")
        self.assertTrue(all(not c.endswith(("？", "。", "?")) for c in p2.candidates))

        bb.objective.kicked_and_reentered = True
        p3 = gp.generate(bb, use_llm=False)
        self.assertEqual(p3.stage, "pen_contention")
        self.assertTrue(any(step["op"] == "backspace" for step in p3.contention_script))

    def test_corpus_prechecker_flags_homographs_as_context_required(self) -> None:
        pre = CorpusPrechecker()
        hits = pre.scan("砌墙师傅用滚木把石块挪到门口")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].entity_id, "gunmu")
        self.assertTrue(hits[0].context_required)


if __name__ == "__main__":
    unittest.main()
