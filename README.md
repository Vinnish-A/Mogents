# Mogents

**《寞寞（Momo）》状态驱动叙事 Agent 极简运行时、反解构一语成谶与编排内核**。

`Mogents` 与上游角色具身动作引擎 **[Motions](https://github.com/Vinnish-A/Motions)**、主游戏仓 **[Momo](https://github.com/Vinnish-A/Momo)** 协同工作，负责开放式玩家语言理解、无嵌入模型（Zero-Embedding）多路梗与谐音消歧、统一玩家命名审查、反解构「一语成谶」环境调度、人物私有认知隔离、可插拔事件契约汇流与自然中文口语约束（「说人话」）。

## 核心架构原则

1. **极简非 Coding Harness**：
   - 单一事件账本、高命中静态前缀缓存（实测命中率 `77%–83%`）、模型推理与客观状态副作用严格隔离。
   - 剥离软件工程 Agent 的多步自治循环，采用有界的**单跳快通道**（无敏感/梗候选的日常短弹幕一次调用完成）与**双跳慢通道**（多维语义裁决 → 确定性规则/反解构分流 → 多角色并行私有视角生成），配合 `thinking: disabled` 与 Keep-Alive 连接池压低实时延迟。
2. **零 Embedding 的「多路本地词库/拼音流预召回 + 大模型语境裁决」统一防线**：
   - 同时服务**公屏弹幕 / 提问箱**与**玩家起名系统（`mogents/nickname.py`）**，无需部署任何向量嵌入模型：
     - **Momo PR #1 全量语料投影**（`2,508` 词条 + `94` 个定型文有序锚点模板 + `15` 类话语模式）与 B 站直播间「弹幕护体 / 高能预警 / 评论区热梗 / 发疯文学」特征库；
     - **双向拼音与拉丁音节流解码器**（基于 `pinyin_map.json` 401 音节 DP 分词与汉字无调音骨架）：毫秒级切出 `Dashabi`、`d4shabi_88`、`Caonima` 等纯拼音/变形脏话，以及 `酱味大鸡`（谐音「降维打击」+ 低俗双关）、`大纱布`、`脑蚕`、`菜虚鲲` 等汉字谐音候选，同时豁免 `草稿纸`、`草木皆兵`、`纸张`、`纱布绷带`、`USB台灯`、`2504教室` 等正常词汇；
     - **大模型结合多轮语境裁决**：精准区分「正常字面同形词」「客观吐槽别人刷梗（Mention）」「顺嘴带轻度网词认真聊学习」「试图用护体弹幕/抽象梗解构恐怖」与「恶意侮辱骚扰」。
3. **反解构恐怖导演与受控白名单「一语成谶」（`mogents/systems/anti_deconstruct.py`）**：
   - 阻止玩梗的目的不是当管理员说教，而是阻止玩家消解恐怖感，反过来把玩家的解构变成恐怖的一部分：
     - **看穿式心理点破（`psychological_pierce`）**：面对「前方高能 弹幕护体」等壮胆刷屏，停笔抬眼淡淡点破（如 `弹幕挡不住我` / 输入框灰字浮现 `这样说就不怕了吗`）；
     - **受控白名单字面成谶（`literal_omen`）**：异形不懂幽默只认字面，从 16 项真实可控的 `Motions` 3D 房间与 `Momo` 浏览器执行器白名单（台灯灭冷光/渗暗红、3D 窗帘人形挤压/探手、右侧副屏闪现定型文残影、不开麦的麦克风绿灯自亮电平狂跳、积分金币闪变纸钱、陪伴榜自己名字闪牌位黑框、延迟单侧耳机敲门声等）中挑出 1–2 项延迟兑现；
     - **民俗圈字与等距复读擦除（`hollow_parrot`）**：纯符号烂梗走铅笔圈字、全场同毫秒间隔机械复读后橡皮声一键撤回；
     - **四级侮辱反击与踢出阶梯（`abuse_counter_kick`）**：冷淡掐断 → 死寂贴耳冷反击（`你说话真难听 我把你名字记下来了`）→ 锁输入框灰字直球诅咒（`我要杀了你 你今晚跑不掉的`）→ 踢出直播间并挂上 `被移出过` 离场诅咒标签。
4. **穷举事件语义桶 + 三层认知掩码黑板**：
   - 客观世界账本（种子密码、房间特征、跨读档保留的 `audit_asked_cipher_ever` 防骗 Ω）由纯代码维护；未定稿剧情切片独立存放在可插拔的 `mogents/slices/` 中。

## 目录结构

```text
mogents/
├── config.py                  # 兼容 Momo secrets.toml 与环境变量的配置加载器
├── llm_client.py              # 无锁 Keep-Alive 连接池客户端（含 Prefix Cache 观测与 Raw-IP SNI 回退）
├── schemas.py                 # 正交话语状态向量（7 档语用消歧）、具身意图与回合结果契约
├── blackboard.py              # 客观账本、推断账本、角色私有认知掩码与防读档骗 Ω 校验
├── corpus_hook.py             # 零 Embedding 五通道本地预检（PR#1 语料 + 拼音流 DP + 谐音骨架 + 定型文 + 护体弹幕）
├── nickname.py                # 统一玩家起名审查与三级流血真眼递进系统
├── judge.py                   # 多维语义与上下文语用裁判器（SemanticJudge）
├── templates.py               # 8 类通用声明式事件模板与三级沙漏汇流路由器
├── personas.py                # 角色库、「说人话」句法省力规范与正反例对照
├── linter.py                  # 零延迟确定性中文口语清洗器与防出戏校验器
├── harness.py                 # 极简双通道编排主回路
├── data/
│   ├── corpus_projection.json # Momo PR #1 编译投影（2,508 词条 + 94 定型文模板 + 15 话语模式）
│   ├── pinyin_map.json        # 401 音节映射与常用词表
│   ├── profanity.json         # 敏感词与安全学习词豁免表
│   ├── name_rules.json        # 基础命名规则表
│   └── eval/
│       ├── realistic_stream_eval.jsonl  # 新建 100 题带真实多轮语境的 B 站/直播弹幕(72)与刁钻起名(28)评测集
│       └── pr1_challenge_96.jsonl       # Momo PR #1 原 96 题语言消歧挑战集
├── systems/
│   ├── anti_deconstruct.py    # 反解构恐怖导演、16 项受控房间/网页一语成谶编译器与四级辱骂踢出阶梯
│   ├── divination.py          # 提问箱占卜编译器（物理隔离明文密码 + 真值载荷绕弯转译）
│   ├── ghost_pen.py           # 「共执一笔」三阶段输入框灰字引擎
│   ├── motion_bridge.py       # Momo v5 旧词表 <-> Motions v2 连续流 DSL 双协议桥接器
│   └── silence_arbiter.py     # 空椅全场死寂门控、说漏嘴秒撤回与 27 警告延迟抹除仲裁
└── slices/
    └── reference_slices.py    # 与引擎解耦的可插拔样板事件契约切片
```

## 快速测试与基准复现

```bash
# 1. 配置本地模型密钥（已被 .gitignore 忽略，绝不入库）
cp config/secrets.example.toml config/secrets.toml

# 2. 运行确定性架构不变量单元测试（9 项核心不变量，毫秒级完成）
python3 -m unittest discover -s tests -v

# 3. 运行核心架构消融实验（多维判断、「说人话」三道防线、提问箱防泄密、防读档骗 Ω）
python3 experiments/run_benchmarks.py

# 4. 运行 100 题真实直播语境+起名题库、PR #1 96 题挑战集与一语成谶实测
python3 experiments/run_corpus_and_omen_eval.py
```

## 最新实测结果摘要（`deepseek-v4.1-flash-1017`）

详见 [`experiments/corpus_and_omen_report.md`](experiments/corpus_and_omen_report.md) 与 [`experiments/latest_report.md`](experiments/latest_report.md)：

- **真实 B 站/自习直播带语境弹幕集（72 题）**：旧式纯本地规则通过率 `75.0%`（`54/72`，在吐槽别人刷梗与同形真话上产生 `9/34` 误伤），Mogents 统一管线达 **`100.0%`（`72/72`，正常聊天与吐槽梗词 `0` 误伤，护体弹幕、跨消息接梗、发疯文学与谐音辱骂全捕获）**。
- **统一玩家命名审查集（28 题）**：旧静态名单仅通过 `64.3%`（`18/28`，漏掉 `酱味大鸡`、`Dashabi`、`d4shabi_88`、`大纱布`、`菜虚鲲`、`小林` 等 10 个恶搞/拼音脏话/死人撞名），Mogents 统一命名守门员达 **`100.0%`（`28/28`）**，其中 `Dashabi` / `d4shabi_88` / `Caonima` 在本地毫秒级零 Token 直接拦截，`草木皆兵` / `半杯热牛奶` / `林深见鹿` / `李娜` 等正常网名 100% 放行。
- **Momo PR #1 原 `challenge_96` 挑战集（96 题）**：从纯本地规则的 `70.8%`（`68/96`）提升至 **`80.2%`（`77/96`）**（差异主要源于原挑战集含「编辑校对文案」「海盗船长吃炸鸡」等脱离直播间语境的纯词源标注样本）。
