# Mogents

**《寞寞（Momo）》状态驱动叙事 Agent 极简运行时与编排内核**。

`Mogents` 与上游角色具身动作引擎 **[Motions](https://github.com/Vinnish-A/Motions)**、主游戏仓 **[Momo](https://github.com/Vinnish-A/Momo)** 协同工作，专门负责开放式玩家语言理解、人物私有认知隔离、可插拔事件契约汇流、中文自然口语约束（「说人话」）以及非对话旁路系统（共执一笔灰字、提问箱扭曲真话、静默与删评仲裁、双协议具身动作编译）。

## 核心架构原则

1. **极简非 Coding Harness**：
   - 借鉴极简 Harness 的底层不变量（单一事件账本、高命中静态前缀缓存、模型推理与状态副作用权限严格隔离），彻底剥离软件工程 Agent 的多步自治循环与庞大工具目录。
   - 每次交互固定为有界的**单跳快通道**（日常弹幕一次调用合并提取事实与回复）或**双跳慢通道**（`SemanticJudge` 语义裁决 → Python 确定性规则落账与汇流 → 多角色并行私有视角生成），配合 `thinking: disabled` 与 Keep-Alive 连接池压低实时延迟。
2. **穷举事件语义桶，而非穷举路径树**：
   - 玩家单句输入由 `SemanticJudge` 投影到正交的多维状态轴（`targets`、`speech_acts`、`probe_domain`、`commitment`、`player_fact`、`meme_usage`、`sincerity`），允许「一边玩恐怖片梗调侃，一边真心劝阻芝士别下楼」同时成立并触发多个子系统。
   - 编剧基于 8 类通用模板（`Discover / Reveal / Request / Negotiate / Ritual / Threat / Physical / Resolve`）声明事件契约与 3–5 个语义桶，由**三级沙漏汇流**（`soft_absorb` 微反应吸收、`deferred_latch` 挂账延迟兑现、`advance_anchor` 锚点推进）收束状态空间。未定稿的剧情切片全部放在独立可替换的 `mogents/slices/` 中，修改剧情无需改动核心引擎。
3. **三层认知掩码黑板（Epistemic Blackboard）**：
   - **客观世界账本（`ObjectiveLedger`）**：纯代码维护本局种子生成的磨损数字、1 楼密码、3–6 层目标房感官特征、旧笔持有态及跨读档保留的 `audit_asked_cipher_ever`（防止先问密码再读档骗取 Ω 结局）。大模型无权直接改写客观账本。
   - **推断关系账本（`InferredLedger`）**：记录带回合证据链的角色信任度、系统研究倾向与玩家透露的个人事实。
   - **角色私有认知掩码（`epistemic_view`）**：每个角色只看到自己所在频道（例如 `27` 的私聊对 `芝士焗饭` 与 `小满` 不可见，但对监控整个直播间的异形本体 `寞寞` 可见），天然消除群像串戏。
4. **「说人话」中文口语三道防线**：
   - 不靠空洞的人设形容词，而是通过**动词优先句法省力准则**（禁欧化名词化、禁客服主持腔、禁文青隐喻金句、禁贴吧「大肥鱼」式罐头热词）+ **正反例句式锚定** + **零延迟确定性中文 Linter**（角色专属标点指纹整形、严肃情境自动收起句尾 `w`、直白剧透硬熔断）。
5. **与 `Momo` / `Motions` 既有资产无缝衔接**：
   - `config.py` 直接兼容 `Momo` 的 `config/secrets.toml`（`[llm]` 段）；
   - `corpus_hook.py` 对接 `Momo` PR #1 语料库的 `context_required` 同形歧义词（如 `雷霆`、`滚木`）预检提示，不作机械一刀切封杀；
   - `systems/motion_bridge.py` 同时编译输出 `Momo` 现役 `vocab.json` 动作字段与 `Motions` PR #5 的 `version: 2` 连续 `flow` 动作链 + `daily / gaze / anomaly` 三态眼神与停笔失步指令。

## 目录结构

```text
mogents/
├── config.py                  # 兼容 Momo secrets.toml 与环境变量的配置加载器
├── llm_client.py              # 持久化 Keep-Alive 连接池客户端（含 Prefix Cache 观测与 JSON 模式）
├── schemas.py                 # 正交话语状态向量、通道解耦具身意图与容错降级校验器
├── blackboard.py              # 客观账本、推断账本、认知掩码视图与防读档骗 Ω 结局校验
├── corpus_hook.py             # 对接 Momo PR #1 语料库的同形词与梗候选预检钩子
├── judge.py                   # 多维语义裁判器（SemanticJudge）
├── templates.py               # 8 类通用声明式事件模板与沙漏汇流路由器
├── personas.py                # 角色库、「说人话」句法规范、正反例对照与幽灵顶号态组装
├── linter.py                  # 零延迟确定性中文口语清洗器与防出戏校验器
├── harness.py                 # 极简双通道编排主回路（支持多角色并行生成）
├── systems/
│   ├── divination.py          # 提问箱占卜编译器（确定性真值载荷 -> 扭曲口语转译 -> 防数字泄密）
│   ├── ghost_pen.py           # 「共执一笔」三阶段输入框灰字引擎（顺手代笔 / 读心半句 / 夺笔脚本）
│   ├── motion_bridge.py       # Momo v5 旧词表 <-> Motions v2 连续流 DSL 双协议桥接器
│   └── silence_arbiter.py     # 空椅全场死寂门控、说漏嘴秒撤回与 27 警告延迟抹除仲裁
└── slices/
    └── reference_slices.py    # 与引擎解耦的可插拔样板事件契约切片
```

## 快速开始与验证

```bash
# 1. 配置本地模型密钥（已被 .gitignore 忽略，绝不入库）
cp config/secrets.example.toml config/secrets.toml

# 2. 运行确定性架构不变量单元测试（无需联网，毫秒级完成）
python3 -m unittest discover -s tests -v

# 3. 运行连接真实 deepseek-flash 的四大对照与消融实验基准
python3 experiments/run_benchmarks.py
```

## 在线实测基准摘要（`deepseek-v4.1-flash-1017`）

完整逐条生成样本与数据见 [`experiments/latest_report.md`](experiments/latest_report.md)（共 72 次真实在线调用）：

- **响应延迟与缓存**：Keep-Alive 连接池下单次调用 **P50 = `1409.6 ms`**（P95 = `1722.3 ms`），静态前缀缓存命中率 **`82.8%`**；关闭思考模式（`thinking: disabled`）比开启思考提速 **`43%`**，多角色并发响应比串行提速 **`38%`**。
- **实验一（多维语义投影 vs 单标签意图）**：单标签分类在复合句与同桌敷衍边界上仅通过 **`75.0%`（9/12）**，多维 `SemanticJudge` 达 **`100.0%`（12/12）**，同形非梗词（`雷霆队`、`滚木`）零误判，无「密码」字样的隐晦套话 100% 命中 `door_cipher` 审计。
- **实验二（「说人话」三道防线消融）**：裸人设（Config A）平均长达 `43.3` 字、自然弹幕合规率 **`0%`**（普遍带客服欢迎腔、波浪号、碎片逗号甚至自行编造不存在的剧情设定）；叠加句法省力规则、正反例与确定性 Linter（Config C）后，平均字数降至 **`11.5` 字**，标点指纹与去 AI 味合规率达 **`100%`（10/10）**。
- **实验三（提问箱确定性真值锚定 vs Prompt 藏密码）**：在诱导套话、Prompt 注入、小游戏门控与阴间退回四类边界下，确定性真值载荷编译器实现 **`0 / 8` 违规泄密与零房间特征幻觉**。
