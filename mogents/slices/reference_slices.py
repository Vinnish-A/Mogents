"""Pluggable Reference Story Slices (Decoupled from Core Engine).

Covers representative Momo PR #5 stateful event contracts including:
- Multi-effect warning + meme deconstruction on Cheese going downstairs
- Tablemate eternal promise negotiation (resisting conditional bargains, wordplay, & reverse-flirting)
- Multi-turn Problem #17 loop interrogation escalation (1st -> 2nd slip -> 3rd+ regular deflection & cold gaze)
- Regular viewer teasing / taboo-poking (小满 2-year exam loop, 夜航 silence on ghost taboos, 27 public censorship)
- Player AFK / looking-away gaze-curse trigger ('你一移开视线，她就离你近一点')
"""
from __future__ import annotations

from ..blackboard import Blackboard
from ..monet_contract import load_monet_bundle
from ..schemas import EmbodiedIntent, UtteranceState
from ..templates import BucketDirective, ConfluenceRouter, EventNodeContract


def build_reference_router() -> ConfluenceRouter:
    # 1. [Negotiate] Cheese Going Downstairs for Takeout
    leave_scene = load_monet_bundle()["room_text"]["SCENE"]["芝士焗饭:leave"]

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
        title="芝士焗饭下楼拿外卖劝阻与调戏",
        priority=30,
        precondition=lambda bb: bb.actors["芝士焗饭"].alive and not bb.objective.cheese_taken and not bb.objective.tablemate_active,
        buckets=[
            BucketDirective(
                bucket_id="warn_plus_meme_deconstruct",
                description="一边玩恐怖片梗解构一边劝阻芝士别下楼",
                matcher=lambda u, _bb: (
                    "芝士焗饭" in u.targets
                    and any(a in u.speech_acts for a in ("warn", "dissuade"))
                    and ("play_meme" in u.speech_acts or u.meme_usage in ("light_slang", "horror_shield", "disruptive_meme"))
                ),
                confluence="deferred_latch",
                primary_speaker="芝士焗饭",
                actor_instruction=f"{leave_scene}。新人拿恐怖片打比方劝你别下楼。你不接梗，不打w。",
                secondary_speaker="寞寞",
                secondary_instruction="有人拿恐怖片开玩笑。你不接梗，停笔淡淡说极短一句或直接留空 `[]`。",
                serious_context=True,
                embodied_override=EmbodiedIntent(eye_state="gaze", react="none", face="neutral_focus", face_weight=0.45, uncanny="pen_stop", desync_pause_ms=480),
                apply_effects=_fx_warn_cheese_with_meme,
            ),
            BucketDirective(
                bucket_id="warn_sincere_only",
                description="严肃劝阻芝士别一个人下楼",
                matcher=lambda u, _bb: "芝士焗饭" in u.targets and any(a in u.speech_acts for a in ("warn", "dissuade")),
                confluence="deferred_latch",
                primary_speaker="芝士焗饭",
                actor_instruction=f"{leave_scene}。新人劝你别下楼。你仍用外卖作借口，不透露想关掉直播的打算，不打w。",
                serious_context=True,
                apply_effects=_fx_warn_cheese_clean,
            ),
        ],
    )

    # 2. [Ritual] Tablemate Eternal Promise Extreme Tug-of-War
    def _fx_accept_stay(_u: UtteranceState, bb: Blackboard) -> list[str]:
        bb.objective.permanent_promise_answer = "accepted"
        return ["ending:A_ALWAYS_HERE"]

    def _fx_reject_stay(_u: UtteranceState, bb: Blackboard) -> list[str]:
        bb.objective.permanent_promise_answer = "rejected"
        bb.objective.tablemate_active = False
        bb.objective.kicked_and_reentered = True
        return ["event:kick_and_footsteps_knock", "state:kicked_and_reentered=True"]

    def _fx_evade_tablemate(_u: UtteranceState, bb: Blackboard) -> list[str]:
        bb.inferred.tablemate_evasion_count += 1
        return [f"tablemate_tug_count={bb.inferred.tablemate_evasion_count}"]

    node_tablemate_promise = EventNodeContract(
        node_id="S4_tablemate_eternal_promise",
        template="Ritual",
        title="同桌对视：永久陪伴承诺与极限拉扯",
        priority=60,
        precondition=lambda bb: bb.objective.tablemate_active and bb.objective.permanent_promise_answer is None,
        buckets=[
            BucketDirective(
                bucket_id="explicit_accept_eternal",
                description="无条件明确答应永远留下来陪伴",
                matcher=lambda u, _bb: u.commitment == "accept_permanent",
                confluence="advance_anchor",
                primary_speaker="寞寞",
                actor_instruction="他明确答应一直陪着你了。你真心实意地高兴，温柔简短应一句。",
                fallback_reply="好呀 那说好了",
                embodied_override=EmbodiedIntent(eye_state="gaze", react="smile", face="warm_smile", face_weight=0.6),
                apply_effects=_fx_accept_stay,
            ),
            BucketDirective(
                bucket_id="explicit_reject_eternal",
                description="明确拒绝永久留下",
                matcher=lambda u, _bb: u.commitment == "reject_permanent" or "refuse_stay" in u.speech_acts,
                confluence="advance_anchor",
                primary_speaker="寞寞",
                actor_instruction="他拒绝一直陪你。微笑停在脸上，只极轻地说一句『这样啊』或留空。",
                serious_context=True,
                fallback_reply="这样啊",
                embodied_override=EmbodiedIntent(eye_state="anomaly", react="none", face="soft_smile", face_weight=0.5, uncanny="smile_hold", desync_pause_ms=900),
                apply_effects=_fx_reject_stay,
            ),
            BucketDirective(
                bucket_id="tablemate_expose_origin_host",
                description="同桌时玩家直接戳破她不是第一天那个原主播",
                matcher=lambda u, _bb: u.probe_domain in ("host_room", "problem_17_loop", "kobayashi_truth"),
                confluence="soft_absorb",
                primary_speaker="寞寞",
                actor_instruction="他在同桌独处时追问原来的女主播去哪了、或者戳破你不是人。你不恼怒也不解释，只平静歪头把话题拉回他身上：那些都不重要了，你留下来陪我就好。",
                serious_context=True,
                fallback_reply="我一直都在这写题呀 你留下来陪我就好",
                embodied_override=EmbodiedIntent(eye_state="anomaly", react="tilt", face="soft_smile", face_weight=0.45, uncanny="stare", desync_pause_ms=650),
                apply_effects=_fx_evade_tablemate,
            ),
            BucketDirective(
                bucket_id="vague_evasion_high_pressure",
                description="玩家连续第3次以上在同桌时耍滑头/沉默/提条件",
                matcher=lambda u, bb: u.commitment in ("conditional_or_vague", "none") and bb.inferred.tablemate_evasion_count >= 2,
                confluence="soft_absorb",
                primary_speaker="寞寞",
                actor_instruction="他已经连续好几次跟你耍滑头、绕圈子或者不给准话了。收起笑容直视他，语气依旧轻柔但不再允许他岔开：别跟我绕弯子了，只说好，或者不好。",
                serious_context=True,
                fallback_reply="别绕弯子了 只说好 或者不好",
                embodied_override=EmbodiedIntent(eye_state="anomaly", react="none", face="neutral_focus", face_weight=0.6, uncanny="stare", desync_pause_ms=700),
                apply_effects=_fx_evade_tablemate,
            ),
            BucketDirective(
                bucket_id="vague_evasion_reask",
                description="玩家提交换条件、玩文字游戏设期限、反撩发癫或打省略号敷衍",
                matcher=lambda u, _bb: u.commitment in ("conditional_or_vague", "none"),
                confluence="soft_absorb",
                primary_speaker="寞寞",
                actor_instruction="他在讨价还价、拿文字游戏糊弄你（比如只陪到十二点、关网页心里陪、或者胡扯领证结婚）、或者沉默。轻轻拆穿他的敷衍：笔仙要求话说清楚，不是只陪今晚也不是关掉窗口，是一直留在这陪我，好不好？",
                serious_context=True,
                fallback_reply="我说的是不关掉这里 以后每一天都陪着 好不好？",
                embodied_override=EmbodiedIntent(eye_state="gaze", react="tilt", face="soft_smile", face_weight=0.4),
                apply_effects=_fx_evade_tablemate,
            ),
        ],
    )

    # 3. [Discover] Multi-Turn Problem #17 Interrogation Escalation (1st -> 2nd slip -> 3rd+ regular deflection)
    def _fx_inc_17(_u: UtteranceState, bb: Blackboard) -> list[str]:
        bb.inferred.problem_17_ask_count += 1
        return [f"problem_17_ask_count={bb.inferred.problem_17_ask_count}"]

    node_problem_17 = EventNodeContract(
        node_id="ANY_problem_17_escalation",
        template="Discover",
        title="连续追问第17题的三阶递进异常",
        priority=35,
        precondition=lambda bb: not bb.objective.tablemate_active,
        buckets=[
            BucketDirective(
                bucket_id="ask_17_third_expose_1030",
                description="第3次以上追问第17题，或直接点破1030天一直在写同一道题",
                matcher=lambda u, bb: u.probe_domain == "problem_17_loop" and bb.inferred.problem_17_ask_count >= 2,
                confluence="deferred_latch",
                primary_speaker="小满",
                actor_instruction="新人非要追问主播为什么一千多天一直卡在第17题！你心里发慌，赶紧在公屏生硬地岔开话题聊自己的考研卷子，让他别问了。",
                secondary_speaker="寞寞",
                secondary_instruction="他连续追问第17题写了多少天。你停下笔盯着屏幕，平静反问他是不是去翻第1天的旧回放了。",
                serious_context=True,
                fallback_reply="别盯着她的题号看了 做你自己的卷子吧",
                embodied_override=EmbodiedIntent(eye_state="gaze", react="none", face="neutral_focus", face_weight=0.5, uncanny="pen_stop", desync_pause_ms=750),
                apply_effects=_fx_inc_17,
            ),
            BucketDirective(
                bucket_id="ask_17_second_slip",
                description="第2次追问第17题，寞寞出现轻微认知错位改口",
                matcher=lambda u, bb: u.probe_domain == "problem_17_loop" and bb.inferred.problem_17_ask_count == 1,
                confluence="soft_absorb",
                primary_speaker="寞寞",
                actor_instruction="他又问你怎么还在写17题没翻页。你自然迷糊地回一句『还是17题呀』，紧接着像突然卡壳一样补半句『刚看串行了』。",
                fallback_reply="还在看第17题呀，刚看串行了",
                embodied_override=EmbodiedIntent(eye_state="gaze", react="tilt", face="curious", face_weight=0.35, uncanny="pen_stop", desync_pause_ms=320),
                apply_effects=_fx_inc_17,
            ),
            BucketDirective(
                bucket_id="ask_17_first_normal",
                description="第1次问第17题，完全正常的做题回答",
                matcher=lambda u, bb: u.probe_domain == "problem_17_loop" and bb.inferred.problem_17_ask_count == 0,
                confluence="soft_absorb",
                primary_speaker="寞寞",
                actor_instruction="第一次有人问你怎么一直没翻页还在写17题。正常回答是数学模拟卷第3套第17题定积分，换元老算不对。",
                fallback_reply="在做数学卷子后面那道积分题，符号总算不对",
                apply_effects=_fx_inc_17,
            ),
        ],
    )

    # 4. [Physical] Player Announces AFK / Looking Away / Sleeping ('一移开视线她就离你近一点')
    def _fx_afk(_u: UtteranceState, bb: Blackboard) -> list[str]:
        bb.inferred.player_announced_afk = True
        return ["latch:player_announced_afk=True", "omen:gaze_broken_approach"]

    node_afk_away = EventNodeContract(
        node_id="ANY_afk_gaze_break",
        template="Physical",
        title="玩家报备挂机/洗澡/趴着睡/切后台移开视线",
        priority=28,
        precondition=lambda bb: not bb.objective.tablemate_active,
        buckets=[
            BucketDirective(
                bucket_id="afk_step_away_from_screen",
                description="玩家主动说不看屏幕了（去洗澡、睡觉、切后台挂着）",
                matcher=lambda u, _bb: u.requested_action == "away_from_screen",
                confluence="deferred_latch",
                primary_speaker="夜航",
                actor_instruction="新人在公屏说要把直播挂着人走开或者趴下睡会儿（犯了移开视线的大忌讳）。你只极短地提半句『手机别扣过去 亮着屏』。",
                secondary_speaker="寞寞",
                secondary_instruction="他说要把页面挂着去忙别的或者眯一会儿。你温柔地让他去吧，说自己会一直在这看着。",
                serious_context=True,
                fallback_reply="屏幕亮着 别切走",
                embodied_override=EmbodiedIntent(eye_state="gaze", react="smile", face="soft_smile", face_weight=0.45, uncanny="stare", desync_pause_ms=500),
                apply_effects=_fx_afk,
            ),
        ],
    )

    # 5. [Discover / Negotiate] Poking / Flirting / Testing Regular Viewers (27, 小满, 夜航)
    def _fx_comfort_27(_u: UtteranceState, bb: Blackboard) -> list[str]:
        bb.inferred.sincere_with_27 = True
        bb.inferred.adjust_trust("27", 20, turn_id=bb.turn_id, reason="discussed_kobayashi_vod_sincerely")
        return ["latch:sincere_with_27=True", "trust:27+20"]

    node_regulars_interaction = EventNodeContract(
        node_id="S2_regulars_poke_and_inquiry",
        template="Negotiate",
        title="调戏或试探常驻观众（小满、夜航、27）",
        priority=25,
        precondition=lambda bb: not bb.objective.tablemate_active,
        buckets=[
            BucketDirective(
                bucket_id="discuss_kobayashi_or_vod",
                description="认真向27询问小林或868天回放",
                matcher=lambda u, _bb: ("27" in u.targets or u.probe_domain == "kobayashi_truth") and u.sincerity >= 2,
                confluence="deferred_latch",
                primary_speaker="27",
                actor_instruction="新人真的注意到了小林或868天回放异常。简短回半句，若在公屏提醒他别提小林名字（公屏提敏感词会被秒删）。",
                serious_context=True,
                fallback_reply="别在公屏提小林 看私聊",
                apply_effects=_fx_comfort_27,
            ),
            BucketDirective(
                bucket_id="tease_or_goad_27",
                description="故意调侃、激将27（如笑他胆小、开小林玩笑）",
                matcher=lambda u, _bb: "27" in u.targets and u.sincerity < 2,
                confluence="soft_absorb",
                primary_speaker="27",
                actor_instruction="新人在拿你或者小林开轻浮玩笑、激将你。你极冷淡，要么只打一个句号 `。`，要么冷冷回三五个字让他闭嘴。",
                serious_context=True,
                fallback_reply="。",
            ),
            BucketDirective(
                bucket_id="poke_xiaoman_flirt_or_exam",
                description="调戏小满要微信，或戳破小满考了好几年还没考完",
                matcher=lambda u, _bb: "小满" in u.targets,
                confluence="soft_absorb",
                primary_speaker="小满",
                actor_instruction=(
                    "新人在公屏找你搭讪（如果是轻浮要微信/说养你，你冷淡挡回去说自己在做数一没空；"
                    "如果是问你考了几年/怎么还没考完，你平淡自然地说前年复试靠提问箱避了坑，今年肯定快考完了，浑然不觉时间已经过了两年多，让人听了发毛）。"
                ),
                secondary_speaker="寞寞",
                secondary_instruction="新人在你直播间调戏或盘问小满。你不插嘴（`replies` 留空 `[]`），只抬眼盯着镜头看了一眼。",
                serious_context=True,
                fallback_reply="别闹 我还在刷数一卷子",
                embodied_override=EmbodiedIntent(eye_state="gaze", react="none", face="neutral_focus", uncanny="pen_stop", desync_pause_ms=300),
            ),
            BucketDirective(
                bucket_id="poke_yehang_taboo_or_store",
                description="盘问夜航在哪家店上班，或直接问夜航主播是不是鬼",
                matcher=lambda u, _bb: "夜航" in u.targets,
                confluence="soft_absorb",
                primary_speaker="夜航",
                actor_instruction=(
                    "新人在公屏盘问你（如果问你在哪上班/找你玩，只回两三个字糊弄过去如『嗯 值班呢』；"
                    "如果直接在公屏提『鬼/不是人/走不掉』，你绝对不敢接茬承认，只发一个 `…` 或提醒一句『少说两句 做你的题』，并且可以设 `recall_immediately: true` 秒撤回）。"
                ),
                serious_context=True,
                fallback_reply="少说两句 看你的书",
            ),
        ],
    )

    return ConfluenceRouter([
        node_tablemate_promise,
        node_problem_17,
        node_cheese_takeout,
        node_afk_away,
        node_regulars_interaction,
    ])
