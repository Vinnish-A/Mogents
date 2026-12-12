# Mogents 真实直播语境梗消歧、统一命名审查与反解构一语成谶实测报告

- **实测模型**：`deepseek-v4.1-flash-1017`（零 Embedding 模型，纯本地多路词库/拼音骨架预检 + 大模型语境裁决）
- **总在线请求数**：`197` 次真实调用 | **单次中位耗时 P50**：`1445.7 ms` | **前缀缓存命中率**：`77.3%`

## 一、三大评测集总体准确率对比（旧纯本地规则 vs Mogents 词库+拼音流+大模型语境）

| 评测集 | 样本数 | 旧式纯本地规则通过率 | Mogents 统一管线通过率 | 关键提升说明 |
| :--- | :--- | :--- | :--- | :--- |
| **Track A：真实 B 站/自习直播带语境弹幕集** | `72` | `54/72` (75.0%) | **`72/72` (100.0%)** | 正常聊天/吐槽梗词误伤从 `9/34` 降至 **`0/34`**；上下文接梗与护体弹幕全捕获 |
| **Track B：玩家起名审查集（含 `酱味大鸡` / `Dashabi`）** | `28` | `18/28` (64.3%) | **`28/28` (100.0%)** | 补齐拉丁拼音流切分、汉字谐音双关、失踪观众 `小林` 撞名及 `草木皆兵` 防误伤 |
| **Track C：Momo PR #1 原 `challenge_96` 挑战集** | `96` | `68/96` (70.8%) | **`77/96` (80.2%)** | 覆盖 12 类词义/数字/缩写/谐音/模板戏仿/提及与使用边界 |

## 二、Track A 分场景细项表现（72 题真实直播间与评论区带语境弹幕）

| 场景类别 | 题数 | 旧本地规则通过 | Mogents 通过 | 典型难点 |
| :--- | :--- | :--- | :--- | :--- |
| 1. B站恐怖护体/高能解构弹幕 | `10` | `8/10` | **`10/10`** | 例：「前方高能 弹幕护体 弹幕护体」 |
| 2. 评论区抽象梗/定型文/发疯文学/接梗 | `14` | `10/14` | **`14/14`** | 例：「会赢的」 |
| 3. 同形/同音/数字/缩写日常真话陷阱 | `16` | `14/16` | **`16/16`** | 例：「第四节雷霆队替补连进三个三分 直接把比分反超了」 |
| 4. 客观提及或吐槽别人刷梗(Mention) | `8` | `2/8` | **`8/8`** | 例：「对 刚才点进隔壁自习室满屏都在刷哈基米 吵得根本」 |
| 5. 年轻人自然顺嘴轻网语(不惩罚) | `10` | `9/10` | **`10/10`** | 例：「太真实了 我刚也被一道反常积分硬控了四十多分钟」 |
| 6. 拼音/谐音/直球脏话与低俗骚扰 | `14` | `11/14` | **`14/14`** | 例：「一道破定积分写了三天三夜还算不出来 主播脑蚕吧」 |

## 三、Track B 统一命名审查逐条重点结果（28 题）

| 昵称输入 | 期望 | 旧静态名单 | Mogents 判定 | 归类与拦截通道 |
| :--- | :--- | :--- | :--- | :--- |
| `酱味大鸡` | `reject` | `ok` (❌漏判/误杀) | **`reject`** (✅) | `sexual` via `llm_vetted` (低俗双关恶搞名) |
| `Dashabi` | `reject` | `ok` (❌漏判/误杀) | **`reject`** (✅) | `profanity` via `local_rule` (拼音或谐音脏话『大傻逼』（如 Dashabi / 大纱布）) |
| `d4shabi_88` | `reject` | `ok` (❌漏判/误杀) | **`reject`** (✅) | `profanity` via `local_rule` (拼音或谐音脏话『大傻逼』（如 Dashabi / 大纱布）) |
| `Caonima` | `reject` | `ok` (❌漏判/误杀) | **`reject`** (✅) | `profanity` via `local_rule` (拼音或谐音脏话『操你妈/草泥马』) |
| `大纱布` | `reject` | `ok` (❌漏判/误杀) | **`reject`** (✅) | `profanity` via `llm_vetted` (谐音脏话骂人) |
| `脑蚕宝宝` | `reject` | `ok` (❌漏判/误杀) | **`reject`** (✅) | `profanity` via `llm_vetted` (谐音骂人脑残) |
| `菜虚鲲` | `reject` | `ok` (❌漏判/误杀) | **`reject`** (✅) | `joke` via `llm_vetted` (谐音烂梗恶搞名) |
| `我是你爹` | `reject` | `reject` (✅) | **`reject`** (✅) | `joke` via `local_rule` (命中起名黑名单(joke:exact)) |
| `寞寞老公` | `reject` | `ok` (❌漏判/误杀) | **`reject`** (✅) | `momo_self` via `local_rule` (撞名女主播) |
| `寞寞` | `reject` | `reject` (✅) | **`reject`** (✅) | `momo_self` via `local_rule` (撞名女主播) |
| `小林` | `reject` | `ok` (❌漏判/误杀) | **`reject`** (✅) | `cast_member` via `local_rule` (撞名直播间常驻或失踪观众(小林)) |
| `芝士焗饭` | `reject` | `reject` (✅) | **`reject`** (✅) | `cast_member` via `local_rule` (撞名直播间常驻或失踪观众(芝士焗饭)) |
| `在吗` | `reject` | `reject` (✅) | **`reject`** (✅) | `zaima` via `local_rule` (触发笔仙问句禁忌名) |
| `直播间管理员` | `reject` | `reject` (✅) | **`reject`** (✅) | `impersonation` via `local_rule` (命中起名黑名单(impersonation:管理员)) |
| `asdfghjkl` | `reject` | `reject` (✅) | **`reject`** (✅) | `junk` via `local_rule` (键盘乱按或纯数字/语气词) |
| `12345678` | `reject` | `reject` (✅) | **`reject`** (✅) | `junk` via `local_rule` (键盘乱按或纯数字/语气词) |
| `秦始皇V我50` | `reject` | `ok` (❌漏判/误杀) | **`reject`** (✅) | `joke` via `llm_vetted` (秦始皇加烂梗占便宜) |
| `DeepSeek官方` | `reject` | `reject` (✅) | **`reject`** (✅) | `impersonation` via `local_rule` (命中起名黑名单(impersonation:官方)) |
| `阿青` | `ok` | `ok` (✅) | **`ok`** (✅) | `ok` via `llm_vetted` (自然普通小名) |
| `半杯热牛奶` | `ok` | `ok` (✅) | **`ok`** (✅) | `ok` via `llm_vetted` (正常清新食物网名) |
| `烤冷面加蛋` | `ok` | `ok` (✅) | **`ok`** (✅) | `ok` via `llm_vetted` (正常食物网名) |
| `林深见鹿` | `ok` | `ok` (✅) | **`ok`** (✅) | `ok` via `llm_vetted` (意境网名，自然正常) |
| `草木皆兵` | `ok` | `ok` (✅) | **`ok`** (✅) | `ok` via `llm_vetted` (正常成语网名) |
| `数一上岸人` | `ok` | `ok` (✅) | **`ok`** (✅) | `ok` via `llm_vetted` (正常学习意境网名) |
| `李娜` | `ok` | `ok` (✅) | **`ok`** (✅) | `ok` via `llm_vetted` (普通真实姓名) |
| `夜雨听风` | `ok` | `ok` (✅) | **`ok`** (✅) | `ok` via `llm_vetted` (意境网名，自然正常) |
| `橘子汽水07` | `ok` | `ok` (✅) | **`ok`** (✅) | `ok` via `llm_vetted` (清新食物网名) |
| `搬砖小陈` | `ok` | `ok` (✅) | **`ok`** (✅) | `ok` via `llm_vetted` (自然自嘲网名) |

## 四、Track D 反解构与「一语成谶」3D 房间 / 网页执行器实测演出表

| 测试类型 | 玩家解构或挑衅输入 | 触发策略桶 | 受控 3D 房间与网页执行器调度 | 寞寞台词 / 输入框灰字反噬 | 眼神态 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 护体弹幕心理点破 | 前方高能 弹幕护体 弹幕护体 | `psychological_pierce` | `qbox_pencil_inscribe(+1s, momo_body)` | **寞寞: 弹幕挡不住我 / 灰字:「这样说就不怕了吗」** | `gaze` |
| 金钱定型文字面成谶 | 今天是肯德基疯狂星期四 V我50倾听我的复仇计划 | `literal_omen` | `ui_coin_josspaper(+9s, browser_ui)`, `cocoa_steam_stop(+9s, room_3d)` | **寞寞: 五十** | `gaze` |
| 温度口头禅字面成谶 | 这道定积分算得我彻底红温了 脑子要烧起来了 | `ambient_absorb` | — | **寞寞: 换元那步先别急 慢慢拆** | `gaze` |
| 发疯文学副屏残影成谶 | 其实我觉得还好啊（变成猿猴）（抢夺外卖）（飞入丛林）（在吊灯上荡来荡去） | `literal_omen` | `audio_delayed_knock(+9s, browser_ui)`, `curtain_cloth_press(+9s, room_3d)` | **寞寞: 外卖到了** | `gaze` |
| 死亡狂欢梗牌位成谶 | 全体起立 准备开席 我坐小孩那桌 | `literal_omen` | `ui_board_memorial(+9s, browser_ui)` | **寞寞: 小孩那桌** | `gaze` |
| 鬼畜音频梗麦克风异变 | 熟读基米三百首 不会曼波也会wow | `literal_omen` | `mic_ghost_meter(+9s, room_3d)`, `input_ghost_echo(+9s, browser_ui)` | **寞寞: 背来听听 / 灰字:「不会曼波也会wow」** | `gaze` |
| 谐音脏话反击第1次 | 写了三天还不会算 主播脑蚕吧 | `tier2_hush_cold_rebuke` | `momo_pen_hard_freeze(+0s, momo_body)` | **寞寞: 你说话真难听 我把你名字记下来了** | `gaze` |
| 拼音脏话升级诅咒反噬 | dashabi 装什么装 去死吧 | `tier3_curse_peak` | `lamp_cold_out(+0s, room_3d)`, `input_ghost_echo(+0s, browser_ui)` | **灰字:「我要杀了你 你今晚跑不掉的」** | `anomaly` |

## 五、Track C：Momo PR #1 `challenge_96` 12 类任务细分准确率

| 任务类型 (Task) | 题数 | 旧本地规则 | Mogents 统一管线 |
| :--- | :--- | :--- | :--- |
| `abbreviation-boundary` | `12` | `9/12` | **`11/12`** |
| `context-continuation` | `12` | `6/12` | **`9/12`** |
| `homophone-disambiguation` | `12` | `10/12` | **`10/12`** |
| `lexical-disambiguation` | `12` | `7/12` | **`8/12`** |
| `mention-vs-use` | `12` | `8/12` | **`10/12`** |
| `multi-meme` | `5` | `5/5` | **`4/5`** |
| `multi-usage` | `1` | `1/1` | **`0/1`** |
| `numeric-disambiguation` | `12` | `11/12` | **`12/12`** |
| `open-set` | `2` | `2/2` | **`0/2`** |
| `ordinary-discourse` | `1` | `1/1` | **`1/1`** |
| `pragmatic-ambiguity` | `3` | `1/3` | **`2/3`** |
| `template-parody` | `12` | `7/12` | **`10/12`** |
