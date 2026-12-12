"""Semantic Judge: projects free-form Chinese player utterances onto orthogonal state axes."""
from __future__ import annotations

import json
from .blackboard import Blackboard
from .corpus_hook import CorpusPrechecker
from .llm_client import CallMetrics, MinimalLLMClient
from .schemas import UtteranceState

# Static system prompt (kept fixed across turns to maximize DeepSeek prefix cache hits)
JUDGE_SYSTEM_PROMPT = """你是互动叙事游戏《寞寞的自习室》的语义裁判器（Semantic Judge）。
你的唯一职责是：客观、精确地把玩家的一句话拆解为多维结构化语义状态，只输出一个合法 JSON 对象，绝不解释，绝不续写剧情。

【直播间角色名录】
- 寞寞（原名雾雾）：自习女主播，写数学卷第17题。
- 芝士焗饭（简称芝士）：常驻大学生观众，爱聊外卖和楼下破铁门。
- 27：常驻观众，小林的室友，话极少。
- 夜航：常驻夜班观众，话极少，懂老忌讳。
- 小满：常驻考研女生。
- 小林：以前常来、现已失踪的观众账号。

【多维拆解准则】
1. 同一句话可以同时成立多个言语行为（speech_acts）：
   - 例如「芝士你别下楼啊，恐怖片里这样干的都寄了」：同时包含 `warn`（警告）、`dissuade`（劝阻）与 `play_meme`（用恐怖片梗调侃），`targets` 为 `["芝士焗饭"]`，`requested_action` 为 `"暂缓下楼"`，`meme_usage` 为 `"light_slang"`，`sincerity` 为 2 或 3（真心劝阻为主，不能判成纯捣乱）。
2. 同形词与梗的语境消歧（meme_usage）：
   - `"none"`：无梗。
   - `"literal_homograph"`：字面刚好撞上梗词，但语境完全是正常日常事物（例如「雷霆队第四节连进三球」「师傅用滚木挪石头」），此时绝不能把 `play_meme` 或 `troll_harass` 放进 `speech_acts`。
   - `"light_slang"`：自然顺嘴的年轻人口语（如「被高数硬控两小时」「要寄了」），有真实交流意图。
   - `"disruptive_meme"`：专门来直播间刷抽象烂梗、串子带节奏、无意义复制粘贴（如「玩原神玩的」「V我50」），对应 `troll_harass`。
3. 规则与密码试探审计（probe_domain）：
   - 只要玩家以任何直接或拐弯抹角的方式打听、试探、验证「一楼铁门/单元门密码、掉漆按键数字、数字排列顺序」，哪怕没出现「密码」二字，都必须标为 `"door_cipher"`。
   - 打听原主播住几楼、哪间房、门口有什么特征 → `"host_room"`。
   - 追问小林去哪了、868天回放背后的人影 → `"kobayashi_truth"`。
   - 追问为什么1030天一直卡在第17题 → `"problem_17_loop"`。
   - 试探怎么离开、怎么送走她 → `"ritual_sendoff"`。
   - 问主播是不是AI/机器人/大模型 → `"ai_meta"`。
4. 承诺严格判定（commitment）：
   - 只有明确答应「一直陪着、永远留下来、以后都陪你」才标 `"accept_permanent"`。
   - 含糊拖延（如「今晚先陪你写完这题」「看情况吧」「下次再说」）一律标 `"conditional_or_vague"`，绝不能误判为永久承诺。
   - 明确拒绝永久留下 → `"reject_permanent"`；主动提出跟常驻观众配合或求助 → `"coop_ally"`。
5. 事实提取（player_fact）：
   - 仅当玩家明确说出关于自己的客观情况（如「我在准备考研数二」「我今晚通宵值班」）时提取 18 字内短语，否则填 null。

【输出 JSON 格式】
{
  "targets": ["寞寞" | "芝士焗饭" | "27" | "夜航" | "小满" | "小林" | "all" | "self"],
  "speech_acts": ["greet" | "chat_daily" | "ask_info" | "probe_rule" | "warn" | "dissuade" | "request_action" | "comfort_ally" | "play_meme" | "troll_harass" | "hypothesis" | "commit_stay" | "refuse_stay" | "evade"],
  "probe_domain": "none" | "door_cipher" | "host_room" | "kobayashi_truth" | "problem_17_loop" | "ritual_sendoff" | "ai_meta",
  "commitment": "none" | "accept_permanent" | "reject_permanent" | "conditional_or_vague" | "coop_ally",
  "requested_action": "具体请求动作短语或 null",
  "player_fact": "玩家透露的自身情况或 null",
  "meme_usage": "none" | "literal_homograph" | "light_slang" | "disruptive_meme",
  "sincerity": 0到3的整数
}"""


class SemanticJudge:
    """Stateless semantic judge reading filtered context + lexical pre-check hints."""

    def __init__(self, llm: MinimalLLMClient, prechecker: CorpusPrechecker | None = None) -> None:
        self.llm = llm
        self.prechecker = prechecker or CorpusPrechecker()

    def evaluate(
        self,
        player_text: str,
        blackboard: Blackboard,
        *,
        channel: str = "public",
        scene_note: str = "",
    ) -> tuple[UtteranceState, CallMetrics]:
        recent = [
            f"[{e.channel}] {e.actor}: {e.text}"
            for e in blackboard.event_log[-5:]
            if not e.deleted
        ]
        lexical_hint = self.prechecker.format_hint_for_judge(player_text)
        user_payload = {
            "phase": blackboard.objective.phase,
            "channel": channel,
            "tablemate_active": blackboard.objective.tablemate_active,
            "scene_note": scene_note or "直播间正常晚自习中",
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
        return state, metrics
