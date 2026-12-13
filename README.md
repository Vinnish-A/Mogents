# Mogents

**《寞寞（Momo）》解耦代理节点动作执行器（Agent Node Action Executor）、实时热梗/拼音雷达与中文口语表面清洗内核**。

在与上游权威编排注册中心 **[Monet](https://github.com/Vinnish-A/Monet)** 解耦后，`Mogents` 剥离了重叠的剧情状态树与双份人物设定维护，专注于**执行代理节点的具体动作**：
- **[Monet](https://github.com/Vinnish-A/Monet)** 负责全部表现原语注册、人物底卡与口癖契约（`VoiceLinterSpec`）、秘密倾向与受限真值载荷（`TruthPayloadSpec`）、五幕 40 个复合超节点 × 126 条玩家输入和弦状态机及 Ω 四硬锁审计；
- **`Mogents`** 接收 `Monet` 编译导出的 `monet.agent_protocol.v1` 动作包（`mogents/data/monet_agent_bundle.json` 或实时 `AgentNodeExecutionPlan`），高效完成以下三类代理节点动作，并与具身引擎 **[Motions](https://github.com/Vinnish-A/Motions)** 及主仓 **[Momo](https://github.com/Vinnish-A/Momo)** 对接。

## 解耦后的三大代理节点执行职责

1. **节点受限意图归类执行（`MonetAgentExecutor.classify_choice` / `POST /api/mogents/classify-choice`）**：
   - 接收 `Monet` 当前超节点的受限候选分支列表（`candidates`），结合零 Embedding 五通道本地词库/401 音节拉丁拼音流预检（`CorpusPrechecker`）与 B 站/百度实时下拉联想热搜探针（`LiveMemeSuggestProbe`），将自由文本精确归入**一个已注册的 `choice_id`**，绝不在运行期自造未注册分支。
2. **受契约约束的角色话语实现（`MonetAgentExecutor.execute_actor_speech`）**：
   - 直接读取 `Monet` 下发的 `ActorSpeechAction`（角色动机、私有盲区、倾向姿态、`TruthPayloadSpec` 与 `VoiceLinterSpec`）并行调用大模型生成自然短句。
   - 经零延迟 `ChineseSurfaceLinter.clean_with_voice_contract` 执行去逗号/句号、告别禁忌词替换、严肃态去 `w`、27 公屏 1.4 秒自动抹除及四位密码/出戏词防泄漏拦截。
3. **具身动作与反解构执行计划编译（`MonetAgentExecutor.execute_node_plan` / `POST /api/mogents/execute-node`）**：
   - 将 `Monet` 的 `EmbodiedActionSpec`（143 项动作码 + 15 项鬼脸 + 同帧音效 + 18 项房间/UI 异象）与玩家动态点播的 108 项动作 / 5 通道并行小模型动作拆解（`SmallModelMotionDecomposer`）统一编译为 `Motions` v2 `motions_v2_plan` 与 `Momo` 双协议载荷。
   - 同时保留起名流血真眼审查（`NicknameGatekeeper`）与反解构「一语成谶」导演（`AntiDeconstructDirector`）供宿主按需调用。

## 目录结构

```text
mogents/
├── monet_contract.py          # 零防御性编程 Fail-Fast 加载 Monet 编译的 monet_agent_bundle.json
├── agent_executor.py          # 核心解耦代理节点动作执行器 MonetAgentExecutor (classify_choice / execute_node_plan)
├── personas.py                # 直接由 Monet 角色契约驱动的「说人话」Prompt 组装器（零本地重复人设）
├── linter.py                  # 由 Monet VoiceLinterSpec 驱动的确定性中文口语表面清洗器
├── corpus_hook.py             # 零 Embedding 五通道本地预检（2,508 词条 + 拼音流 DP + 谐音骨架 + 94 定型文 + 护体弹幕）
├── live_meme_probe.py         # B 站 + 百度实时下拉联想热梗与名人网红探针
├── nickname.py                # 统一玩家起名审查与三级流血真眼递进系统
├── bridge.py                  # 会话池、零原文隐私审计与 Momo v5 / Motions v2 / Monet 三方协议桥
├── server.py                  # FastAPI APIRouter (/classify-choice, /execute-node 及兼容会话端点)
├── data/monet_agent_bundle.json # 来自 Vinnish-A/Monet 的权威编译契约包
└── systems/                   # 5 通道小模型动作拆解、108 动作匹配、反解构一语成谶与提问箱表面实现器
```

## 快速测试与服务启动

```bash
pip install -e ".[dev]"
pytest -v
uvicorn mogents.server:create_app --factory --host 127.0.0.1 --port 8975
```
