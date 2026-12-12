# Mogents

**《寞寞（Momo）》状态驱动叙事 Agent 极简运行时、反解构一语成谶与编排内核**。

`Mogents` 与上游角色具身动作引擎 **[Motions](https://github.com/Vinnish-A/Motions)**、主游戏仓 **[Momo](https://github.com/Vinnish-A/Momo)** 协同工作，负责开放式玩家语言理解、无嵌入模型（Zero-Embedding）多路梗与谐音消歧、实时 B 站/百度热搜时效梗与名人网红探针、统一玩家命名审查、反解构「一语成谶」环境调度、人物私有认知隔离、可插拔事件契约汇流与自然中文口语约束（「说人话」）。

## 核心架构原则

1. **极简非 Coding Harness**：
   - 单一事件账本、高命中静态前缀缓存（实测命中率 `77%–83%`）、模型推理与客观状态副作用严格隔离。
   - 剥离软件工程 Agent 的多步自治循环，采用有界的**单跳快通道**（无敏感/梗候选的日常短弹幕一次调用完成）与**双跳慢通道**（多维语义裁决 → 确定性规则/反解构分流 → 多角色并行私有视角生成），配合 `thinking: disabled` 与 Keep-Alive 连接池压低实时延迟。
2. **零 Embedding 的「多路本地词库/拼音流预召回 + 实时热搜探针 + 大模型语境裁决」统一防线**：
   - 同时服务**公屏弹幕 / 提问箱**与**玩家起名系统（`mogents/nickname.py`）**，无需部署任何向量嵌入模型：
     - **Momo PR #1 全量语料投影**（`2,508` 词条 + `94` 个定型文有序锚点模板 + `15` 类话语模式）与 B 站直播间「弹幕护体 / 高能预警 / 评论区热梗 / 发疯文学」特征库；
     - **双向拼音与拉丁音节流解码器**（基于 `pinyin_map.json` 401 音节 DP 分词与汉字无调音骨架）：毫秒级切出 `Dashabi`、`d4shabi_88`、`Caonima` 等纯拼音/变形脏话；
     - **实时 B 站 / 百度下拉联想探针（`mogents/live_meme_probe.py`）**：零词表硬编码捕获突发时效谐音热梗（如 `酱味大鸡`）与高指向性话题名师/网红（如 `雪峰` → `张雪峰`、`那艺娜`、`小杨哥`、`听泉鉴宝`），同时放行普通素人姓名（`陈雪峰`、`李娜`）；
     - **大模型结合多轮语境裁决**：精准区分「正常字面同形词」「客观吐槽别人刷梗（Mention）」「顺嘴带轻度网词认真聊学习」「试图用护体弹幕/中英混杂抽象梗解构恐怖」与「恶意侮辱骚扰」。
3. **反解构恐怖导演与受控白名单「一语成谶」（`mogents/systems/anti_deconstruct.py`）**：
   - 阻止玩梗的目的不是当管理员说教，而是阻止玩家消解恐怖感，反过来把玩家的解构变成恐怖的一部分：
     - **看穿式心理点破（`psychological_pierce`）**：面对「前方高能 弹幕护体」等壮胆刷屏，停笔抬眼淡淡点破（如 `弹幕挡不住我` / 输入框灰字浮现 `这样说就不怕了吗`）；
     - **受控白名单字面成谶（`literal_omen`）**：异形不懂幽默只认字面，从 16 项真实可控的 `Motions` 3D 房间与 `Momo` 浏览器执行器白名单（台灯灭冷光/渗暗红、3D 窗帘人形挤压/探手、右侧副屏闪现定型文残影、不开麦的麦克风绿灯自亮电平狂跳、热可可白气骤停、积分金币闪变纸钱、陪伴榜自己名字闪牌位黑框、延迟单侧耳机敲门声等）中挑出 1–2 项延迟兑现；
     - **民俗圈字与等距复读擦除（`hollow_parrot`）**：纯符号烂梗走铅笔圈字、全场同毫秒间隔机械复读后橡皮声一键撤回；
     - **四级侮辱反击与踢出阶梯（`abuse_counter_kick`）**：冷淡掐断 → 死寂贴耳冷反击（`你说话真难听 我把你名字记下来了`）→ 锁输入框灰字直球诅咒（`我要杀了你 你今晚跑不掉的`）→ 踢出直播间并挂上 `被移出过` 离场诅咒标签。
4. **嵌入式 SDK 与标准 FastAPI 服务层（`mogents/bridge.py` + `mogents/server.py`）**：
   - `MogentsSessionManager` 提供多玩家 `sid` 隔离会话池、共享词库与实时热梗缓存、零玩家原文隐私日志、防读档套密码存档保险箱以及 `Momo` v5 `Beat` / `NameVerdict` 与 `Motions` v2 `motions_v2_plan` 双协议适配器。
   - `create_mogents_router` 可一键挂载到 `Momo` 后端（`/api/mogents/session`、`/turn`、`/nickname`、`/qbox`、`/ghost-pen`、`/checkpoint`、`/verify-door`、`/forget`），也可通过 `uvicorn mogents.server:create_app --factory` 独立启动。

## 目录结构

```text
mogents/
├── config.py                  # 兼容独立运行及作为 Momo 子模块时的 secrets.toml 配置加载器
├── bridge.py                  # 多会话状态管理器、零原文隐私审计与 Momo v5 / Motions v2 双协议适配器
├── server.py                  # 标准 FastAPI APIRouter (/api/mogents/*) 与独立微服务工厂
├── llm_client.py              # 无锁 Keep-Alive 连接池客户端（含 Prefix Cache 观测与 Raw-IP SNI 回退）
├── schemas.py                 # 正交话语状态向量（7 档语用消歧）、具身意图与回合结果契约
├── blackboard.py              # 客观账本、推断账本、角色私有认知掩码与防读档骗 Ω 校验
├── corpus_hook.py             # 零 Embedding 五通道本地预检（PR#1 语料 + 拼音流 DP + 谐音骨架 + 定型文 + 护体弹幕）
├── live_meme_probe.py         # B 站 + 百度实时下拉联想热梗与名人网红探针
├── nickname.py                # 统一玩家起名审查与三级流血真眼递进系统
├── judge.py                   # 多维语义与上下文语用裁判器（SemanticJudge）
├── templates.py               # 8 类通用声明式事件模板与三级沙漏汇流路由器
├── personas.py                # 角色库、「说人话」句法省力规范与正反例对照
├── linter.py                  # 零延迟确定性中文口语清洗器与防出戏校验器
├── harness.py                 # 极简双通道编排主回路
├── data/                      # 2,508 词条投影、401 音节表、敏感词/豁免表及评测基准集
├── systems/                   # 反解构一语成谶导演、提问箱占卜、共执一笔灰字、双协议动作桥与死寂仲裁
└── slices/                    # 可插拔事件契约切片（第17题五阶追问、挂机移开视线诅咒、同桌极限拉扯等）
```

## 快速安装、测试与挂载

```bash
# 1. 本地开发安装与全量测试
pip install -e ".[dev]"
pytest -v

# 2. 作为独立 FastAPI 服务启动
uvicorn mogents.server:create_app --factory --host 127.0.0.1 --port 8975
```

在 `Momo` 主仓中直接挂载：

```python
from mogents.bridge import MogentsSessionManager
from mogents.server import create_mogents_router

app.include_router(create_mogents_router(MogentsSessionManager()))
```
