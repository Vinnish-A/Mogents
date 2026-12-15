"""Anti-Deconstruction Horror Director, Controlled Literalized Omen Compiler & Abuse-Kick Ladder.

Core design intent:
- Players spam memes, copypastas, or '弹幕护体 / 前方高能' in horror games to DECONSTRUCT dread and feel safe.
- Instead of lecturing them like an AI moderator ('请不要刷梗'), Mogents turns their deconstruction INTO dread:
  1. `psychological_pierce`: Quietly sees through their bravado ('我知道你什么意思', '这样说就不怕了吗').
  2. `literal_omen`: The alien entity takes their figurative meme LITERALLY, actuating 1-2 real props from the
     `Motions` 3D room & `Momo` browser UI whitelist after an eerie 4-15s delay.
  3. `hollow_parrot`: For pure abstract symbol memes (`yyds`, `666`), inscribes the word in pencil on her notebook
     or triggers synchronized deadpan chat parroting + instant rubber-eraser retraction (`xiyan.js` lineage).
  4. `abuse_counter_kick`: 4-tier escalation for insults/vulgarity -> cold brushoff -> hush + ear-level flat rebuke ->
     blood-eye + input-hijack direct curse ('我要杀了你' / '你今晚跑不掉的') -> stream kick + departure curse tag.
"""
from __future__ import annotations

import re
from random import randint

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..blackboard import Blackboard
from ..schemas import CharacterLine, EmbodiedIntent

AntiDeconstructMode = Literal[
    "none",
    "psychological_pierce",
    "literal_omen",
    "hollow_parrot",
    "abuse_counter_kick",
]


@dataclass(frozen=True)
class EffectorSpec:
    effector_id: str
    layer: Literal["room_3d", "momo_body", "browser_ui"]
    min_phase_unlocked: bool  # True = requires opening 180s + rooster horror gate
    cooldown_sec: int
    sound_id: str
    description: str


# Authoritative whitelist of controllable effectors grounded in `Motions/site/room.js` & `Momo/site/js/`
EFFECTOR_WHITELIST: dict[str, EffectorSpec] = {
    "lamp_cold_out": EffectorSpec("lamp_cold_out", "room_3d", True, 45, "bulb_click_low", "书桌暖光台灯悄然熄灭，只剩雨夜冷窗蓝光（适配：凉了/心拔凉/熄火/冷）"),
    "lamp_tungsten_red": EffectorSpec("lamp_tungsten_red", "room_3d", True, 45, "hum_elec", "台灯钨丝慢慢渗成暗红色（适配：红温/燃起来/急了/CPU干烧/火）"),
    "curtain_cloth_press": EffectorSpec("curtain_cloth_press", "room_3d", True, 60, "cloth_rub", "后方缩短版3D窗帘缓缓鼓出一个人形挤压轮廓（适配：背后有人/窗外/风大/躲猫猫/偷看）"),
    "curtain_peek_hand": EffectorSpec("curtain_peek_hand", "room_3d", True, 90, "wood_creak", "窗帘右下缝隙探出半只惨白手指扒住布边（适配：开门/出来/看看是谁/手）"),
    "monitor_flash_text": EffectorSpec("monitor_flash_text", "room_3d", True, 30, "cd_tick", "右侧朝向寞寞的副屏待办区突然闪出玩家刚刷的定型文残影或倒计时乱码（适配：长篇定型文/发疯文学/卡帧）"),
    "mic_ghost_meter": EffectorSpec("mic_ghost_meter", "room_3d", True, 45, "yq_hiss", "平时绝不开麦的桌面麦克风绿环突然自亮，副屏音量条无声狂跳（适配：开麦/说话/听见没/唱歌/曼波）"),
    "cocoa_steam_stop": EffectorSpec("cocoa_steam_stop", "room_3d", False, 30, "none", "桌面热可可杯上方的白气瞬间静止消失（适配：喝水/奶茶/绿豆/肯德基/吃喝梗）"),
    "momo_smile_eye_desync": EffectorSpec("momo_smile_eye_desync", "momo_body", True, 35, "none", "嘴角弯起标准微笑，但眼睛切入死冷 anomaly 一动不动锁死镜头（适配：笑死/难蚌/哈哈哈/乐）"),
    "momo_pen_hard_freeze": EffectorSpec("momo_pen_hard_freeze", "momo_body", False, 20, "pen_tap", "写字的手像卡死一样悬停4秒不动，只有眼珠慢慢转向屏幕（适配：硬控/麻了/卡住/木头人）"),
    "momo_face_scan_tear": EffectorSpec("momo_face_scan_tear", "momo_body", True, 50, "glitch_short", "脸部闪过0.4秒极轻微的扫描线错位撕裂（适配：裂开/破防/崩了/人机）"),
    "pencil_inscribe": EffectorSpec("pencil_inscribe", "momo_body", False, 15, "pencil_glide", "全场静默，她低头用铅笔把玩家刷的梗词一笔一划写在草稿纸上（适配：无具体物理意象的符号梗）"),
    "ui_coin_josspaper": EffectorSpec("ui_coin_josspaper", "browser_ui", True, 60, "yq_rustle", "页面右上角积分金币闪一帧变成方孔纸钱（适配：V我50/打钱/富贵/金钱梗）"),
    "ui_board_memorial": EffectorSpec("ui_board_memorial", "browser_ui", True, 75, "yq_hiss", "陪伴榜上玩家自己的名字闪一帧黑底白字牌位框（适配：吃席/寄了/走得很安详/埋了）"),
    "audio_delayed_knock": EffectorSpec("audio_delayed_knock", "browser_ui", True, 90, "knock_ear_right", "延迟14秒后单侧耳机响起两下极轻的敲门声，画面里寞寞头都没抬（适配：开门/外卖/查水表/有人吗）"),
    "chat_sync_parrot_retract": EffectorSpec("chat_sync_parrot_retract", "browser_ui", True, 45, "eraser_wipe", "公屏所有常驻用完全相同的毫秒间隔复读玩家这句梗，随后一声橡皮响全部撤回（适配：重复刷梗第2次）"),
    "input_ghost_echo": EffectorSpec("input_ghost_echo", "browser_ui", False, 25, "none", "玩家输入框灰字自动浮现该定型文的下半句或看穿心理的短句（适配：定型文粘贴/护体弹幕）"),
}

OMEN_OUTPUT_RULE = """本轮语境裁决已确认玩梗。只安排演出，不再判断是否玩梗，不修改语境裁决。
寞寞不解释梗，不跟着起哄，也不训人。只选一种克制的回应，在 signals.omen 给出演出计划。
台词只写在外层 replies。输入框浅灰字写在 ghost_input_hint，不把两者重复展示。无台词时 replies 为 []。

1. 看破壮胆（psychological_pierce）
玩家用弹幕护体、前方高能、恐怖片套路吐槽或念经驱鬼给自己壮胆。让寞寞停笔看着他，选 momo_pen_hard_freeze。
用极平淡、不带任何火气的 6 到 14 个字点破他在害怕，不带标点。例如「这样说就不怕了吗」「以前也有人爱刷这句」。
可以改在 ghost_input_hint 里点破，选 input_ghost_echo，此时 replies 留空。

2. 一语成谶（literal_omen）
梗或定型文里有能按字面演出的物理、身体、金钱、生死、冷热或声音意象。按字面挑 1 到 2 个最贴切的执行器。
后台延迟 4 到 15 秒，慢半拍兑现。replies 留空，或只平平重复其中的字面词，不解释梗，不提前说出异变。

3. 空洞复读（hollow_parrot）
纯符号或无具体意象的梗，如 yyds、666、awsl。选 pencil_inscribe，在草稿纸记下一笔，让直播间机械复读、撤回。
不编造字面意象，不替常驻写笑话，replies 留空。看破和复读都在一秒后出现。

【受控执行器ID白名单（只能从中选）】
- lamp_cold_out (台灯灭成冷窗光：凉/冷/熄火)
- lamp_tungsten_red (台灯钨丝渗暗红：红温/燃/急/烧)
- curtain_cloth_press (3D窗帘鼓出人形：背后/窗外/风/躲/看)
- curtain_peek_hand (窗帘缝探出惨白手指：手/出来/谁在)
- monitor_flash_text (右侧副屏闪现定型文残影：长篇定型文/发疯文学/卡帧)
- mic_ghost_meter (未开麦的麦克风绿灯自亮电平狂跳：声音/唱歌/哈基米曼波/开麦)
- cocoa_steam_stop (热可可杯白气骤停：吃喝/肯德基/绿豆/奶茶)
- momo_smile_eye_desync (嘴笑但眼神死冷锁镜头：笑死/难蚌/哈哈哈/乐)
- momo_pen_hard_freeze (握笔手定格卡死4秒：硬控/麻了/木头人/卡住)
- momo_face_scan_tear (脸部0.4s扫描撕裂：裂开/破防/崩了)
- pencil_inscribe (铅笔在草稿纸上一笔一划写下：通用记名)
- ui_coin_josspaper (积分金币闪变纸钱：V我50/钱/富贵)
- ui_board_memorial (陪伴榜自己名字闪牌位黑框：吃席/寄了/埋了/安详)
- audio_delayed_knock (延迟单侧耳机轻敲门声：敲门/外卖/楼下)
- input_ghost_echo (输入框灰字续写后半句或点破：定型文/护体)

输出完整的 JSON 对象。signals.omen 只填写按字面可兑现的执行器 ID 数组，没有物理意象或看破壮胆时填 []。模式、重复次数和时间由后台处理。示例
{"decision":"silent_stare","replies":[],"signals":{"omen":["ui_coin_josspaper"],"ghost_input_hint":""}}"""


class OmenPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["psychological_pierce", "literal_omen", "hollow_parrot"]
    literal_hook: str = ""
    effectors: list[str] = Field(min_length=1, max_length=2)
    delay_sec: int
    ghost_input_hint: str = ""

    @classmethod
    def for_turn(cls, usage: str, signals: dict) -> OmenPlan:
        """The stage supplies literal imagery. Timing and escalation belong to the session."""
        hint = signals.get("ghost_input_hint", "")
        if usage == "horror_shield":
            effect = "input_ghost_echo" if hint else "momo_pen_hard_freeze"
            return cls(mode="psychological_pierce", effectors=[effect], delay_sec=1, ghost_input_hint=hint)
        images = signals.get("omen", [])
        if not images or images == ["pencil_inscribe"]:
            return cls(mode="hollow_parrot", effectors=["pencil_inscribe"], delay_sec=1)
        return cls(mode="literal_omen", effectors=images, delay_sec=randint(4, 15), ghost_input_hint=hint)

    @field_validator("effectors")
    @classmethod
    def check_effectors(cls, ids: list[str]) -> list[str]:
        if any(eid not in EFFECTOR_WHITELIST for eid in ids):
            raise ValueError("Unknown omen effector")
        return ids

    @model_validator(mode="after")
    def check_delay(self) -> OmenPlan:
        if self.mode == "literal_omen" and not 4 <= self.delay_sec <= 15:
            raise ValueError("A literal omen takes 4–15 seconds")
        return self


@dataclass
class ScheduledEffectorAction:
    effector_id: str
    layer: str
    delay_sec: int
    sound_id: str
    description: str


@dataclass
class AntiDeconstructOutcome:
    mode: AntiDeconstructMode
    literal_hook: str = ""
    scheduled_effectors: list[ScheduledEffectorAction] = field(default_factory=list)
    lines: list[CharacterLine] = field(default_factory=list)
    embodied: EmbodiedIntent = field(default_factory=EmbodiedIntent)
    ghost_input_hint: str = ""
    kick_player: bool = False
    departure_curse_tag: str | None = None

    tier: int = 0


_MOCK_RITUAL = re.compile(
    r"(?:笔仙|寞寞|芝士焗饭|小林|阿柚|橘子汽水).{0,8}(?:笑死|哈哈哈|活该|死得好|小丑|出来搞笑|算个屁|是假货|是个梗|就是个梗|太搞笑|当笑话|给爷|跳个舞|出来表演)|"
    r"(?:笑死|哈哈哈|活该|拿来玩梗|整蛊|戏弄|嘲笑|嘲讽).{0,6}(?:笔仙|小林|阿柚|橘子汽水|芝士焗饭)|"
    r"^(?:弹幕护体|弹幕保命|前方高能|高能预警)[！!啊呀哈]*$"
)


def mocks_ritual(text: str) -> bool:
    """Overt taunts only. Contextual jokes go to the regular semantic judge."""
    return bool(_MOCK_RITUAL.search(text)) and not re.search(r"别拿|不要拿|别说|为什么说|不应该|别嘲笑", text)


class AntiDeconstructDirector:
    """Orchestrates anti-meme dread responses, literalized room/UI omens, and the 4-tier abuse-kick ladder."""

    def __init__(self) -> None:
        self._meme_count: int = 0
        self._abuse_strikes: int = 0
        self._last_effector_turn: dict[str, int] = {}

    @property
    def abuse_tier(self) -> int:
        return min(4, self._abuse_strikes)

    def handle_hostile_abuse(
        self,
        player_text: str,
        blackboard: Blackboard,
        *,
        severe: bool = True,
    ) -> AntiDeconstructOutcome:
        """Deterministic 4-tier escalation for insults, profanity, and filthy harassment."""
        self._abuse_strikes += 2 if severe and self._abuse_strikes == 0 else 1
        strike = self.abuse_tier

        # Tier 1: Mild jab / initial troll -> cold silence from Momo + anxious warning from regular
        if strike <= 1:
            return AntiDeconstructOutcome(
                mode="abuse_counter_kick",
                tier=strike,
                literal_hook="tier1_cold_ignore",
                lines=[CharacterLine(speaker="小满", text="别这么说话 快撤回", channel="public")],
                embodied=EmbodiedIntent(eye_state="daily", react="none", face="neutral_focus", uncanny="pen_stop", desync_pause_ms=300),
            )

        # Tier 2: First clear profanity / insult -> total room hush + flat ear-level cold rebuke
        if strike == 2:
            for reg in ("夜航", "芝士焗饭", "小满"):
                blackboard.inferred.adjust_trust(reg, -20, turn_id=blackboard.turn_id, reason="filthy_abuse_in_stream")
            return AntiDeconstructOutcome(
                mode="abuse_counter_kick",
                tier=strike,
                literal_hook="tier2_hush_cold_rebuke",
                scheduled_effectors=[
                    ScheduledEffectorAction("momo_pen_hard_freeze", "momo_body", 0, "pen_tap", "写字声骤停，全场死寂"),
                ],
                lines=[CharacterLine(speaker="寞寞", text="你说话真难听 我把你名字记下来了", channel="public")],
                embodied=EmbodiedIntent(eye_state="gaze", react="none", face="neutral_focus", face_weight=0.6, uncanny="stare", desync_pause_ms=800),
            )

        # Tier 3: Repeat abuse -> blood-eye / black-face flash + direct lethal curse hijacked into player's gray input box
        if strike == 3:
            return AntiDeconstructOutcome(
                mode="abuse_counter_kick",
                tier=strike,
                literal_hook="tier3_curse_peak",
                scheduled_effectors=[
                    ScheduledEffectorAction("lamp_cold_out", "room_3d", 0, "bulb_click_low", "台灯骤灭"),
                    ScheduledEffectorAction("input_ghost_echo", "browser_ui", 0, "yq_hiss", "输入框被锁死并自行浮现诅咒"),
                ],
                lines=[],
                embodied=EmbodiedIntent(eye_state="anomaly", react="none", face="neutral_focus", face_weight=0.85, uncanny="stare", desync_pause_ms=1200),
                ghost_input_hint="我要杀了你 你今晚跑不掉的",
            )

        # Tier 4+: Stream kick + un-sent-off Ju-On departure curse tag (`kick-lore.md`)
        for reg in ("夜航", "芝士焗饭", "小满", "27"):
            blackboard.inferred.trust[reg] = 10  # All regulars drop to '躲着'
        return AntiDeconstructOutcome(
            mode="abuse_counter_kick",
            tier=strike,
            literal_hook="tier4_kick_departure_curse",
            lines=[CharacterLine(speaker="寞寞", text="那你走吧", channel="public")],
            embodied=EmbodiedIntent(eye_state="anomaly", react="none", face="neutral_focus", uncanny="stare"),
            kick_player=True,
            departure_curse_tag="被移出过",
        )

    def handle_meme_deconstruction(
        self,
        player_text: str,
        blackboard: Blackboard,
        plan: OmenPlan,
    ) -> AntiDeconstructOutcome:
        """Turns player meme/copypasta deconstruction into subtle room omens, parroting, or psychological pierce."""
        self._meme_count += 1
        horror_unlocked = blackboard.objective.opening_horror_unlocked

        # Before 180s + rooster opening gate: keep surface completely normal, at most quiet pencil note or light brushoff
        if not horror_unlocked:
            return AntiDeconstructOutcome(
                mode="hollow_parrot",
                literal_hook="pre_gate_subtle_note",
                scheduled_effectors=[
                    ScheduledEffectorAction("pencil_inscribe", "momo_body", 2, "pencil_glide", "她没接梗，只在草稿纸边角记了一笔"),
                ],
                lines=[],
                embodied=EmbodiedIntent(eye_state="daily", react="none", face="neutral_focus"),
            )

        # Second repeat of pure meme spamming triggers synchronized deadpan room parroting + instant rubber wipe
        if self._meme_count == 2 and plan.mode != "psychological_pierce" and len(player_text) <= 18:
            return AntiDeconstructOutcome(
                mode="hollow_parrot",
                literal_hook="second_meme_sync_parrot_and_erase",
                scheduled_effectors=[
                    ScheduledEffectorAction(
                        "chat_sync_parrot_retract",
                        "browser_ui",
                        1,
                        "eraser_wipe",
                        EFFECTOR_WHITELIST["chat_sync_parrot_retract"].description,
                    )
                ],
                lines=[],
                embodied=EmbodiedIntent(eye_state="gaze", react="none", face="neutral_focus", uncanny="pen_stop", desync_pause_ms=450),
            )

        scheduled: list[ScheduledEffectorAction] = []
        for eid in plan.effectors:
            spec = EFFECTOR_WHITELIST[eid]
            # Cooldown guard: avoid firing identical room prop on consecutive turns
            last_t = self._last_effector_turn.get(eid, -99)
            if blackboard.turn_id - last_t < 2 and eid != "pencil_inscribe":
                continue
            self._last_effector_turn[eid] = blackboard.turn_id
            scheduled.append(
                ScheduledEffectorAction(
                    effector_id=spec.effector_id,
                    layer=spec.layer,
                    delay_sec=plan.delay_sec if plan.mode == "literal_omen" else 1,
                    sound_id=spec.sound_id,
                    description=spec.description,
                )
            )

        eye = "gaze" if plan.mode in ("psychological_pierce", "literal_omen") else "daily"
        return AntiDeconstructOutcome(
            mode=plan.mode,
            literal_hook=plan.literal_hook,
            scheduled_effectors=scheduled,
            embodied=EmbodiedIntent(
                eye_state=eye,
                react="tilt" if plan.mode == "psychological_pierce" else "none",
                face="soft_smile" if plan.mode == "psychological_pierce" else "neutral_focus",
                face_weight=0.35,
                uncanny="pen_stop",
                desync_pause_ms=450,
            ),
            ghost_input_hint=plan.ghost_input_hint.replace("，", " ").replace("。", "").strip()[:18],
        )
