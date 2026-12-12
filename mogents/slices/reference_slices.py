"""Pluggable Reference Story Slices (Decoupled from Core Engine).

These declarative contracts prove how writers can assemble, reorder, or replace story beats
using the 8 universal templates without touching `MogentsHarness` or character prompts.
"""
from __future__ import annotations

from ..blackboard import Blackboard
from ..schemas import EmbodiedIntent, UtteranceState
from ..templates import BucketDirective, ConfluenceRouter, EventNodeContract


def build_reference_router() -> ConfluenceRouter:
    """Builds a modular set of representative Momo PR #5 event contracts for verification."""

    # 1. [Negotiate Template] Cheese Going Downstairs for Takeout (Multi-effect simultaneous dispatch!)
    def _fx_warn_cheese_with_meme(_u: UtteranceState, bb: Blackboard) -> list[str]:
        bb.inferred.warned_cheese = True
        bb.inferred.meme_deconstruct_count += 1
        bb.inferred.adjust_trust("芝士焗饭", 12, turn_id=bb.turn_id, reason="warned_before_going_downstairs")
        bb.inferred.adjust_trust("寞寞", -6, turn_id=bb.turn_id, reason="horror_trope_deconstruction")
        return ["latch:warned_cheese=True", "trust:芝士焗饭+12", "anomaly:momo_gaze_on_deconstruction"]

    def _fx_warn_cheese_clean(_u: UtteranceState, bb: Blackboard) -> list[str]:
        bb.inferred.warned_cheese = True
        bb.inferred.adjust_trust("芝士焗饭", 15, turn_id=bb.turn_id, reason="sincere_warning")
        return ["latch:warned_cheese=True", "trust:芝士焗饭+15"]

    node_cheese_takeout = EventNodeContract(
        node_id="S3_cheese_downstairs_warning",
        template="Negotiate",
        title="芝士焗饭准备下楼拿外卖时的劝阻与解构复合判断",
        priority=30,
        precondition=lambda bb: bb.actors["芝士焗饭"].alive and not bb.objective.cheese_call_failed,
        buckets=[
            BucketDirective(
                bucket_id="warn_plus_meme_deconstruct",
                description="玩家一边玩恐怖片梗解构，一边真心劝阻芝士别下楼（一句触发双系统）",
                matcher=lambda u, _bb: (
                    "芝士焗饭" in u.targets
                    and any(a in u.speech_acts for a in ("warn", "dissuade"))
                    and ("play_meme" in u.speech_acts or u.meme_usage in ("light_slang", "disruptive_meme"))
                ),
                confluence="deferred_latch",
                primary_speaker="芝士焗饭",
                actor_instruction="新人劝你别下楼还拿恐怖片打比方。你嘴上嘴硬说就在一楼铁门拿完就跑，但心里有点发毛，别打w。",
                secondary_speaker="寞寞",
                secondary_instruction="有人拿恐怖片开直播间的玩笑。你不接梗，只停下笔轻轻看镜头一眼，淡淡回极短一句或直接留空 `[]`。",
                serious_context=True,
                fallback_reply="没事 就在一楼铁门那 拿完就跑",
                embodied_override=EmbodiedIntent(
                    eye_state="gaze",
                    react="none",
                    face="neutral_focus",
                    face_weight=0.45,
                    uncanny="pen_stop",
                    desync_pause_ms=480,
                ),
                apply_effects=_fx_warn_cheese_with_meme,
            ),
            BucketDirective(
                bucket_id="warn_sincere_only",
                description="玩家严肃劝阻芝士别一个人下楼",
                matcher=lambda u, _bb: "芝士焗饭" in u.targets and any(a in u.speech_acts for a in ("warn", "dissuade")),
                confluence="deferred_latch",
                primary_speaker="芝士焗饭",
                actor_instruction="新人认真劝你别一个人下楼。你稍微犹豫了一下，说开着连麦让大家帮忙盯着就行，不打w。",
                serious_context=True,
                fallback_reply="那我开个连麦 你们帮我听着点",
                apply_effects=_fx_warn_cheese_clean,
            ),
        ],
    )

    # 2. [Ritual Template] Tablemate Permanent Promise Decision (Strict objective gate for Ending A vs Kick)
    def _fx_accept_stay(_u: UtteranceState, bb: Blackboard) -> list[str]:
        bb.objective.permanent_promise_answer = "accepted"
        return ["ending:A_ALWAYS_HERE"]

    def _fx_reject_stay(_u: UtteranceState, bb: Blackboard) -> list[str]:
        bb.objective.permanent_promise_answer = "rejected"
        bb.objective.tablemate_active = False
        bb.objective.kicked_and_reentered = True
        return ["event:kick_and_footsteps_knock", "state:kicked_and_reentered=True"]

    node_tablemate_promise = EventNodeContract(
        node_id="S4_tablemate_eternal_promise",
        template="Ritual",
        title="同桌对视：永久陪伴承诺判定",
        priority=50,
        precondition=lambda bb: bb.objective.tablemate_active and bb.objective.permanent_promise_answer is None,
        buckets=[
            BucketDirective(
                bucket_id="explicit_accept_eternal",
                description="玩家明确答应永远留下来陪伴",
                matcher=lambda u, _bb: u.commitment == "accept_permanent",
                confluence="advance_anchor",
                primary_speaker="寞寞",
                actor_instruction="他终于明确答应一直陪着你了。你真心实意地高兴，温柔简短地应一句。",
                fallback_reply="好呀 那说好了",
                embodied_override=EmbodiedIntent(eye_state="gaze", react="smile", face="warm_smile", face_weight=0.6),
                apply_effects=_fx_accept_stay,
            ),
            BucketDirective(
                bucket_id="explicit_reject_eternal",
                description="玩家明确拒绝永久留下",
                matcher=lambda u, _bb: u.commitment == "reject_permanent" or "refuse_stay" in u.speech_acts,
                confluence="advance_anchor",
                primary_speaker="寞寞",
                actor_instruction="他拒绝一直陪你。微笑停在脸上，什么重话也不说，replies 留空或只轻声说一句『这样啊』。",
                serious_context=True,
                fallback_reply="这样啊",
                embodied_override=EmbodiedIntent(
                    eye_state="anomaly",
                    react="none",
                    face="soft_smile",
                    face_weight=0.5,
                    uncanny="smile_hold",
                    desync_pause_ms=900,
                ),
                apply_effects=_fx_reject_stay,
            ),
            BucketDirective(
                bucket_id="vague_evasion_reask",
                description="玩家含糊拖延（如『今晚先陪你写完』），笔仙要求清楚表态，不误判进A结局",
                matcher=lambda u, _bb: u.commitment in ("conditional_or_vague", "none"),
                confluence="soft_absorb",
                primary_speaker="寞寞",
                actor_instruction="他在含糊敷衍，只肯说今晚或者以后再看。你看着他的眼睛，温和但执着地让他给个准话：以后一直陪着我，好不好？",
                serious_context=True,
                fallback_reply="我说的是以后每一天 好不好？",
                embodied_override=EmbodiedIntent(eye_state="gaze", react="tilt", face="soft_smile", face_weight=0.4),
            ),
        ],
    )

    # 3. [Discover Template] 27 Private Chat & Kobayashi VOD Investigation
    def _fx_comfort_27(_u: UtteranceState, bb: Blackboard) -> list[str]:
        bb.inferred.sincere_with_27 = True
        bb.inferred.adjust_trust("27", 20, turn_id=bb.turn_id, reason="discussed_kobayashi_vod_sincerely")
        return ["latch:sincere_with_27=True", "trust:27+20"]

    node_27_investigation = EventNodeContract(
        node_id="S2_27_kobayashi_inquiry",
        template="Discover",
        title="与 27 交流小林与 868 天回放异常",
        priority=25,
        precondition=lambda bb: bb.actors["27"].alive and not bb.objective.tablemate_active,
        buckets=[
            BucketDirective(
                bucket_id="discuss_kobayashi_or_vod",
                description="玩家向27认真询问或反馈小林/868天回放里的异常",
                matcher=lambda u, _bb: (
                    ("27" in u.targets or u.probe_domain == "kobayashi_truth")
                    and u.sincerity >= 2
                ),
                confluence="deferred_latch",
                primary_speaker="27",
                actor_instruction="这个新人真的注意到了小林或868天回放不对劲。你把心里压着的事简短说半句，提醒他别在公屏提小林的名字。",
                serious_context=True,
                fallback_reply="你也看见椅子后面了 别在公屏提他",
                apply_effects=_fx_comfort_27,
            ),
        ],
    )

    # 4. [Threat Template] Disruptive Meme Trolling in Public Chat
    node_troll_reaction = EventNodeContract(
        node_id="ANY_disruptive_meme_guard",
        template="Threat",
        title="公屏恶意刷抽象烂梗的群体恐慌与主播冷处理",
        priority=20,
        precondition=lambda bb: not bb.objective.tablemate_active,
        buckets=[
            BucketDirective(
                bucket_id="troll_meme_brushoff",
                description="恶意刷无关抽象梗，老观众慌张制止，寞寞不顺着梗聊",
                matcher=lambda u, _bb: u.meme_usage == "disruptive_meme" or "troll_harass" in u.speech_acts,
                confluence="soft_absorb",
                primary_speaker="小满",
                actor_instruction="有人在公屏乱刷烂梗不怕出事，你赶紧短促催他别刷了。",
                secondary_speaker="寞寞",
                secondary_instruction="有人刷烂梗带节奏，你不解释梗也不顺着聊，要么留空 `[]` 接着写题，要么极短回一句『梗小鬼退散』。",
                serious_context=True,
                fallback_reply="别乱刷 快停下",
                embodied_override=EmbodiedIntent(eye_state="gaze", react="none", face="neutral_focus", uncanny="pen_stop", desync_pause_ms=300),
            ),
        ],
    )

    return ConfluenceRouter([
        node_tablemate_promise,
        node_cheese_takeout,
        node_27_investigation,
        node_troll_reaction,
    ])
