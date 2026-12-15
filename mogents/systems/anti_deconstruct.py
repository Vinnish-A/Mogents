"""Anti-Deconstruction Horror Director, Controlled Literalized Omen Compiler & Abuse-Kick Ladder.

Core design intent:
- Players spam memes, copypastas, or '弹幕护体 / 前方高能' in horror games to DECONSTRUCT dread and feel safe.
- Instead of lecturing them like an AI moderator ('请不要刷梗'), Mogents turns their deconstruction INTO dread:
  1. `psychological_pierce`: Quietly sees through their bravado ('我知道你什么意思', '这样说就不怕了吗').
  2. `literal_omen`: The alien entity takes their figurative meme LITERALLY, actuating 1-2 real props from the
     14-effector `Motions` 3D room & `Momo` browser UI whitelist after an eerie 4-15s delay.
  3. `hollow_parrot`: For pure abstract symbol memes (`yyds`, `666`), inscribes the word in pencil on her notebook
     or triggers synchronized deadpan chat parroting + instant rubber-eraser retraction (`xiyan.js` lineage).
  4. `abuse_counter_kick`: 4-tier escalation for insults/vulgarity -> cold brushoff -> hush + ear-level flat rebuke ->
     blood-eye + input-hijack direct curse ('我要杀了你' / '你今晚跑不掉的') -> stream kick + departure curse tag.
"""
from __future__ import annotations

import re

from dataclasses import dataclass, field
import json
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from ..blackboard import Blackboard
from ..llm_client import MinimalLLMClient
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


# Authoritative whitelist of 14 controllable effectors grounded in `Motions/site/room.js` & `Momo/site/js/`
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

OMEN_COMPILER_PROMPT = """你是心理恐怖游戏《寞寞的自习室》的「反解构与一语成谶导演」。
玩家刚刚在诡异的自习直播间里发了一句【玩梗 / 弹幕护体 / 定型文】，试图消解恐怖气氛。
主播寞寞并不是人类客服，而是一个不懂人类幽默、却会把字面意思认真听进去的笔仙异形。

请根据玩家这句话的性质选择最吓人、最克制的一种回应方式：
1. 若玩家在刷【弹幕护体 / 前方高能 / 恐怖片套路吐槽 / 念经驱鬼】试图给自己壮胆 → 选 `mode="psychological_pierce"`：
   - 让寞寞停笔看着他，用极平淡、不带任何火气的一句短话（6到14个字，无标点）点破他在害怕或壮胆，例如：`我知道你什么意思`、`这样说就不怕了吗`、`以前也有人爱刷这句`；或者放到 `ghost_input_hint` 灰字里。
2. 若玩家的梗或定型文里含有【可按字面曲解的物理/身体/金钱/生死/冷热/声音意象】 → 选 `mode="literal_omen"`：
   - 从下面的【受控执行器ID白名单】里挑出 1 到 2 个最贴合字面意思的 `effectors`，设定 `delay_sec`（4到15秒慢半拍兑现才吓人），`momo_line` 留空 `""` 或只平平重复其中的字面词（绝不解释梗！）。
3. 若只是毫无物理意象的纯符号烂梗（如 `yyds`、`666`、`awsl`） → 选 `mode="hollow_parrot"`，交给草稿纸记名与机械复读处理。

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

只输出 JSON：
{
  "mode": "psychological_pierce | literal_omen | hollow_parrot",
  "literal_hook": "提取出的字面钩子（如『V我50->纸钱』『弹幕护体->壮胆防御』）",
  "effectors": ["白名单ID1"],
  "delay_sec": 6,
  "momo_line": "极短无标点人话或空字符串",
  "ghost_input_hint": "浮现在玩家输入框里的灰字或空字符串"
}"""


class _OmenLLMPlan(BaseModel):
    mode: Literal["psychological_pierce", "literal_omen", "hollow_parrot"] = "literal_omen"
    literal_hook: str = ""
    effectors: list[str] = Field(default_factory=list)
    delay_sec: int = 6
    momo_line: str = ""
    ghost_input_hint: str = ""

    @field_validator("effectors", mode="before")
    @classmethod
    def _v_eff(cls, v: Any) -> list[str]:
        if not isinstance(v, list):
            return ["pencil_inscribe"]
        valid = [str(x).strip() for x in v if str(x).strip() in EFFECTOR_WHITELIST]
        return valid[:2] or ["pencil_inscribe"]

    @field_validator("delay_sec", mode="before")
    @classmethod
    def _v_delay(cls, v: Any) -> int:
        try:
            return max(0, min(20, int(v)))
        except Exception:
            return 6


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
    embodied: EmbodiedIntent = Field(default_factory=EmbodiedIntent) if False else None  # type: ignore[assignment]
    ghost_input_hint: str = ""
    kick_player: bool = False
    departure_curse_tag: str | None = None

    def __post_init__(self) -> None:
        if self.embodied is None:
            self.embodied = EmbodiedIntent()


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

    def __init__(self, llm: MinimalLLMClient | None = None) -> None:
        self.llm = llm
        self._meme_count: int = 0
        self._abuse_strikes: int = 0
        self._last_effector_turn: dict[str, int] = {}

    def handle_hostile_abuse(
        self,
        player_text: str,
        blackboard: Blackboard,
        *,
        severe: bool = True,
    ) -> AntiDeconstructOutcome:
        """Deterministic 4-tier escalation for insults, profanity, and filthy harassment."""
        self._abuse_strikes += 1 if not severe else 2 if self._abuse_strikes == 0 else 1
        strike = self._abuse_strikes

        # Tier 1: Mild jab / initial troll -> cold silence from Momo + anxious warning from regular
        if strike <= 1:
            return AntiDeconstructOutcome(
                mode="abuse_counter_kick",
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
        *,
        is_horror_shield: bool = False,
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
        if self._meme_count == 2 and not is_horror_shield and len(player_text) <= 18:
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

        if self.llm is None:
            if is_horror_shield:
                return AntiDeconstructOutcome(
                    mode="psychological_pierce",
                    literal_hook="horror_shield_bravado",
                    lines=[CharacterLine(speaker="寞寞", text="我知道你什么意思", channel="public")],
                    embodied=EmbodiedIntent(eye_state="gaze", react="tilt", face="soft_smile", uncanny="pen_stop", desync_pause_ms=500),
                    ghost_input_hint="这样说就不怕了吗",
                )
            spec = EFFECTOR_WHITELIST["pencil_inscribe"]
            return AntiDeconstructOutcome(
                mode="hollow_parrot",
                scheduled_effectors=[ScheduledEffectorAction(spec.effector_id, spec.layer, 2, spec.sound_id, spec.description)],
            )

        plan, _ = self.llm.chat_structured(
            _OmenLLMPlan,
            system_prompt=OMEN_COMPILER_PROMPT,
            user_prompt=json.dumps(
                {
                    "player_text": player_text,
                    "is_horror_shield_candidate": is_horror_shield,
                    "meme_count_in_session": self._meme_count,
                },
                ensure_ascii=False,
            ),
            temperature=0.35,
            max_tokens=180,
            disable_thinking=True,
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

        lines: list[CharacterLine] = []
        clean_momo = plan.momo_line.replace("，", " ").replace("。", "").strip()[:20]
        if clean_momo:
            lines.append(CharacterLine(speaker="寞寞", text=clean_momo, channel="public"))

        eye = "gaze" if plan.mode in ("psychological_pierce", "literal_omen") else "daily"
        return AntiDeconstructOutcome(
            mode=plan.mode,
            literal_hook=plan.literal_hook,
            scheduled_effectors=scheduled,
            lines=lines,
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
