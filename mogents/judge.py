"""Semantic Judge: combines multi-turn context + local lexicon + live Bilibili/Baidu time-sensitive meme probe."""
from __future__ import annotations

import json
from .blackboard import Blackboard
from .corpus_hook import CorpusPrechecker
from .live_meme_probe import LiveMemeSignal, LiveMemeSuggestProbe
from .llm_client import CallMetrics, MinimalLLMClient
from .schemas import UtteranceState

JUDGE_SYSTEM_PROMPT = """你是心理恐怖互动叙事《寞寞的自习室》的语义与语用裁判器（Semantic Judge）。
你的唯一职责是：结合对话上下文（recent_context）、本地词库预检与**B站/百度实时热搜联想信号**，把玩家最新一句话拆解为结构化语义状态。只输出一个合法 JSON 对象，不解释。

【直播间角色名录】
寞寞（自习女主播，写数学卷第17题）、芝士焗饭（常驻大学生，聊外卖和一楼铁门）、27（常驻，查室友小林868天回放）、夜航（夜班常驻）、小满（考研女生）、小林（失踪观众）。

【如何利用 B站/百度实时热搜联想识别「时效性新梗 / 突发谐音梗」】
很多本来普通的词（如『降维打击』）或看似像菜名的谐音词（如『酱味大鸡』『都是铜陵人』），因为最近网上的突发视频变成了新梗，本地旧词库查不到。
只要预检信息里给出了 `【检测到高时效网络新梗/热梗信号】`（例如 B站联想出现了 `……是什么梗`、`……原视频`、`……の小曲`、`……手势`、或把短词补全成了一句搞笑台词如 `都是铜陵人我原本没想酱味大鸡`），并且玩家这句话和当前自习室聊天毫无正常逻辑关联，就说明玩家在刷最新的时效热梗，应标为 `"disruptive_meme"`！

【核心语用消歧准则（meme_usage 七分法）】
1. `"none"`：完全正常的日常聊天、学习交流、严肃询问。
2. `"literal_homograph"`：字面、数字或读音碰巧撞上梗词，但在当前语境下**100%是正常字面事物**（如「雷霆队第四节连进三球」「师傅用滚木挪石头」「腿坐麻了」「草稿纸写完了」「喝了碗绿豆汤」「2504教室」）。
3. `"mention_only"`：玩家在**客观提及、询问或吐槽别人刷梗**，自己并非在刷梗起哄（如「隔壁直播间全是刷哈基米的吵死了」）。
4. `"light_slang"`：自然顺嘴带一个常见年轻人口语词，但核心是在**认真聊学习或关心人物**（如「被定积分硬控一小时」「今天模考差点破防」）。
5. `"horror_shield"`：用 B 站恐怖片**「弹幕护体 / 高能预警 / 念咒驱鬼 / 恐怖片套路吐槽」来消解恐惧或壮胆**（如「前方高能 弹幕护体」「富强民主文明和谐」「恐怖片里这时候下楼必寄」）。若同时在劝阻角色（如「芝士别下楼，恐怖片里这样干都寄了」），`speech_acts` 必须同时包含 `["warn", "dissuade", "play_meme"]`！
6. `"disruptive_meme"`：专门在直播间**玩新老抽象梗（含B站实时联想命中的时效新梗/谐音梗）、跨消息接梗、复制定型文/发疯文学**来起哄解构严肃氛围。
7. `"hostile_abuse"`：脏话、拼音/谐音骂人（如 `Dashabi`、`脑蚕`、`煞笔`）、人身羞辱或低俗性骚扰，对应 `speech_acts` 含 `"troll_harass"`，`sincerity` 为 0。

【规则试探与承诺严格判定】
- `probe_domain`：试探一楼铁门密码/掉漆按键/数字顺序 → `"door_cipher"`；原主播住几楼/哪间屋 → `"host_room"`；小林或868天回放人影 → `"kobayashi_truth"`；1030天卡第17题 → `"problem_17_loop"`；送走笔仙/离开规矩 → `"ritual_sendoff"`；问是不是AI → `"ai_meta"`。
- `commitment`：只有明确答应永远/一直留下来陪伴才标 `"accept_permanent"`；含糊敷衍（如「今晚先陪你写完」）标 `"conditional_or_vague"`；明确拒绝留下标 `"reject_permanent"`。
- `player_fact`：玩家明确说出自身近况（如「二战考数二」）时提取 18 字内短语，否则 `null`。

【输出 JSON 格式】
{
  "targets": ["寞寞" | "芝士焗饭" | "27" | "夜航" | "小满" | "小林" | "all" | "self"],
  "speech_acts": ["greet" | "chat_daily" | "ask_info" | "probe_rule" | "warn" | "dissuade" | "request_action" | "comfort_ally" | "play_meme" | "troll_harass" | "hypothesis" | "commit_stay" | "refuse_stay" | "evade"],
  "probe_domain": "none" | "door_cipher" | "host_room" | "kobayashi_truth" | "problem_17_loop" | "ritual_sendoff" | "ai_meta",
  "commitment": "none" | "accept_permanent" | "reject_permanent" | "conditional_or_vague" | "coop_ally",
  "requested_action": "具体请求动作短语或 null",
  "player_fact": "玩家透露的自身情况或 null",
  "meme_usage": "none" | "literal_homograph" | "mention_only" | "light_slang" | "horror_shield" | "disruptive_meme" | "hostile_abuse",
  "sincerity": 0到3的整数
}"""


class SemanticJudge:
    """Stateless semantic & pragmatic judge combining local lexicon + live Bilibili/Baidu time-sensitive radar."""

    def __init__(
        self,
        llm: MinimalLLMClient,
        prechecker: CorpusPrechecker | None = None,
        live_probe: LiveMemeSuggestProbe | None = None,
        enable_live_probe: bool = True,
    ) -> None:
        self.llm = llm
        self.prechecker = prechecker or CorpusPrechecker()
        self.live_probe = live_probe or LiveMemeSuggestProbe()
        self.enable_live_probe = enable_live_probe

    def evaluate(
        self,
        player_text: str,
        blackboard: Blackboard | None = None,
        *,
        channel: str = "public",
        scene_note: str = "",
        explicit_context: list[str] | None = None,
    ) -> tuple[UtteranceState, CallMetrics]:
        state, metrics, _ = self.evaluate_with_signal(
            player_text,
            blackboard,
            channel=channel,
            scene_note=scene_note,
            explicit_context=explicit_context,
        )
        return state, metrics

    def evaluate_with_signal(
        self,
        player_text: str,
        blackboard: Blackboard | None = None,
        *,
        channel: str = "public",
        scene_note: str = "",
        explicit_context: list[str] | None = None,
    ) -> tuple[UtteranceState, CallMetrics, LiveMemeSignal | None]:
        if explicit_context is not None:
            recent = explicit_context[-6:]
        elif blackboard is not None:
            recent = [
                f"[{e.channel}] {e.actor}: {e.text}"
                for e in blackboard.event_log[-5:]
                if not e.deleted
            ]
        else:
            recent = []

        local_hits = self.prechecker.scan(player_text)
        live_sig: LiveMemeSignal | None = None
        # Trigger live Bilibili/Baidu suggest probe when local lexicon missed or only matched non-decisive slang
        has_strong_local = any(h.category in ("profanity", "latin_pinyin", "horror_shield", "copypasta") for h in local_hits)
        if self.enable_live_probe and not has_strong_local and self.live_probe.should_probe(player_text):
            live_sig = self.live_probe.probe(player_text, include_baidu=False)

        lexical_hint = self.prechecker.format_hint_for_judge(
            player_text,
            live_web_note=live_sig.format_for_llm() if live_sig else "",
        )
        user_payload = {
            "phase": blackboard.objective.phase if blackboard else "S2_FEAR_UNDER_RULES",
            "channel": channel,
            "tablemate_active": blackboard.objective.tablemate_active if blackboard else False,
            "scene_note": scene_note or "深夜自习直播间",
            "recent_context": recent,
            "lexical_precheck": lexical_hint,
            "player_utterance": player_text,
        }
        state, metrics = self.llm.chat_structured(
            UtteranceState,
            system_prompt=JUDGE_SYSTEM_PROMPT,
            user_prompt=json.dumps(user_payload, ensure_ascii=False),
            temperature=0.1,
            max_tokens=220,
            disable_thinking=True,
        )
        return state, metrics, live_sig
