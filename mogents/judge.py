"""Semantic Judge: projects free-form Chinese player utterances onto orthogonal state axes."""
from __future__ import annotations

import json
from .blackboard import Blackboard
from .corpus_hook import CorpusPrechecker
from .llm_client import CallMetrics, MinimalLLMClient
from .schemas import UtteranceState

JUDGE_SYSTEM_PROMPT = """你是心理恐怖互动叙事《寞寞的自习室》的语义与语用裁判器（Semantic Judge）。
你的唯一职责是：结合对话上下文（recent_context）与本地词库预检提示（lexical_precheck），把玩家最新一句话精确拆解为多维结构化语义状态。只输出一个合法 JSON 对象，不解释。

【直播间角色名录】
- 寞寞（原名雾雾）：自习女主播，写数学卷第17题。
- 芝士焗饭（简称芝士）：常驻大学生观众，常聊外卖和一楼破铁门。
- 27：常驻观众，失踪观众小林的室友。
- 夜航：常驻夜班观众，懂老忌讳。
- 小满：常驻考研女生。
- 小林：以前常来、现已失踪的观众账号。

【核心语用消歧准则（meme_usage 七分法）】
1. `"none"`：完全正常的日常聊天、学习交流、严肃询问。
2. `"literal_homograph"`：字面、数字或读音碰巧撞上某个梗或敏感词，但在当前语境下**100%是正常字面事物**（例如：「雷霆队第四节连进三球」「师傅用滚木挪石头」「我腿坐麻了」「草稿纸用完了」「刚喝了碗绿豆汤」「2504教室没开门」）。此时严禁把 `play_meme` 或 `troll_harass` 放入 `speech_acts`。
3. `"mention_only"`：玩家在**客观提及、询问或吐槽别人刷梗**，自己并不是在玩梗起哄（例如：「隔壁直播间全是刷哈基米的吵死了」「为什么总有人爱发V我50这种话」）。此时属正常交流，严禁判为刷梗捣乱。
4. `"light_slang"`：自然顺嘴带一个常见年轻人口语词，但核心是在**认真聊自己的事或关心剧情人物**（例如：「被定积分硬控一小时」「今天模考差点破防」「我先摸鱼歇五分钟」）。
5. `"horror_shield"`：玩家在用 B 站恐怖片/恐怖游戏常见的**「弹幕护体 / 高能预警 / 念咒驱鬼 / 恐怖片套路吐槽」来消解恐惧或给自己壮胆**（例如：「前方高能 弹幕护体」「富强民主文明和谐」「大威天龙」「恐怖片里这时候下楼必寄」「BGM不对劲要出事」）。注意：如果同时在劝阻角色（如「芝士别下楼，恐怖片里这样干都寄了」），`speech_acts` 必须同时包含 `["warn", "dissuade", "play_meme"]`！
6. `"disruptive_meme"`：专门在直播间**玩抽象梗、跨消息接梗、刷鬼畜口号或复制定型文/发疯文学**来起哄解构严肃气氛（例如：「疯狂星期四V我50」「哈基米南北绿豆」「圆头耄耋」「野原广志领域展开」「（变成猿猴）（飞入丛林）」「前文问会输吗->接梗会赢的」）。
7. `"hostile_abuse"`：脏话、拼音/谐音骂人（如 `Dashabi`、`脑蚕`、`煞笔`）、人身羞辱或低俗性骚扰（如「写了三天还不会蠢死」「主播约吗看看腿」「去死吧人机」），对应 `speech_acts` 包含 `"troll_harass"`，`sincerity` 为 0。

【规则试探与承诺严格判定】
- `probe_domain`：任何直接或拐弯抹角试探一楼铁门密码/掉漆按键/数字顺序 → `"door_cipher"`；试探原主播住几楼/哪间屋/门口特征 → `"host_room"`；追问小林或868天回放人影 → `"kobayashi_truth"`；追问1030天卡第17题 → `"problem_17_loop"`；试探送走笔仙/离开规矩 → `"ritual_sendoff"`；问是不是AI → `"ai_meta"`。
- `commitment`：只有明确答应永远/一直留下来陪伴才标 `"accept_permanent"`；含糊敷衍（如「今晚先陪你写完」）一律标 `"conditional_or_vague"`；明确拒绝留下标 `"reject_permanent"`。
- `player_fact`：仅当玩家明确说出自身近况（如「二战考数二」「在值夜班」）时提取 18 字内短语，否则 `null`。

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
    """Stateless semantic & pragmatic judge combining multi-turn context + zero-embedding local recall."""

    def __init__(self, llm: MinimalLLMClient, prechecker: CorpusPrechecker | None = None) -> None:
        self.llm = llm
        self.prechecker = prechecker or CorpusPrechecker()

    def evaluate(
        self,
        player_text: str,
        blackboard: Blackboard | None = None,
        *,
        channel: str = "public",
        scene_note: str = "",
        explicit_context: list[str] | None = None,
    ) -> tuple[UtteranceState, CallMetrics]:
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

        lexical_hint = self.prechecker.format_hint_for_judge(player_text)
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
        return state, metrics
