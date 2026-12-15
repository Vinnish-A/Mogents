> 本文为历史排查记录。提问箱、角色台词、玩梗和点播以当前 Monet 合约及主仓分幕剧情为准。

# 非代码叙事运行底座（Mogents）实验结论与四仓改动回退排查记录

记录时间：2026-12-14

这份文档把两件事落盘记死，作为下一步修代码前的基准：
2. 对照 `origin/main` 逐行翻完 `Momo`、`Mogents`、`Monet`、`Motions` 四个仓库全部 diff 后，揪出来的 **13 处“原本设计是对的，但被上一轮 V6 改动改坏、绕开或削弱”的地方**。

---

## 一、已验证通过的机制与架构定案

### 2. 第 0 天与说服四位常驻观众的真实条件
- **第 0 天回放不是常驻信你的条件**：第 0 天是玩家自己拖笔进走廊的入口和看总时长 `0F:RR` 记真门房号的地方。玩家没解锁第 0 天时，27 等人不会喂饭提醒，得玩家自己去提问箱问怎么进到她那边，拿到 `第零天` / `旧圆珠笔` 线索。
- **常驻真正认的凭据**：是让他们相信“旧圆珠笔/送走她的路子真的存在，而且连提问箱里的她自己都认了”。玩家可以通过两条自然操作把凭据甩给常驻：
  1. 直接把提问箱历史记录卡转发进私聊；
  2. 在私聊里口头告诉对方“你自己去翻提问箱最后那几条”。
- **多路个人软肋 + 后台浮动证据分**：每个人除了看提问箱实锤，还吃各自的切入点（27 吃画面不同步与 868 小林愧疚；小满吃 412/655 死者循环或共情劝离；芝士吃第三幕救命之恩或 40 秒假拿外卖把柄；夜航吃提问箱铁证或公屏点名施压）。后台按证据表算浮动分数：分数决定私聊要劝几句才松口，也决定第五幕重连喊 `救我` 时他是立刻断网（`SOLID`）还是临阵缩手（`SHAKY`）。

### 3. `Monet` 与 `Mogents` 的分工（提问箱与输入框灰字同样领阶段角色卡）
- **`Mogents` 是非代码叙事运行底座（Non-Coding Narrative Harness）**：
  - 经 38 次线上对比实验验证，采用 **`Arch_D`（前端被动传感器直传 + 按需前置查证挂载 + 单跳生成 + Python 确定性结算，平均耗时 `1291ms`，显著优于 2.8 秒的模型自发两跳工具调用 `Arch_B/C` 和会未卜先知泄密的 `Arch_A`）**：
    1. **直播间 → 文本感知器**：接收前端 `collectProprioceptiveFrame()` 的 23 项实时传感器（当前播到哪段动作、可可凉没凉、删掉没发的草稿、切后台次数、是否刚采纳灰字等），由 `ProprioceptiveLedger` 维护五层记忆（熟能生巧免重学、动作代词回指、读档既视感）。
    3. **阶段人格合成与文本校验**：拼装角色底卡与当幕卡片，单跳生成自然中文口语，再过 `VoiceLinter`（拦截空格代逗号伪口语、高压下芝士漏 `w`、句末句号、超字数、禁词）。
    4. **文本 → 直播间效应器与状态结算**：Python 代码根据本轮已核实的证据分确定性更新 `pact_locked` / `SOLID` / `SHAKY`（绝不靠模型自己吐布尔值），并把动作指令、眼神、灯光/音效效应器发回前端舞台。

---

## 二、全面排查：原本想法是好的、但被上一轮改动改坏的 13 处问题

以下全部基于四仓 `git diff origin/main` 逐文件核对：

### 1. 第三幕“敲桌子 = 门外敲铁门”救芝士谜题被改成了手把手点按钮的网游引导，还砍掉了公屏点动作救人
- **位置**：`Momo/site/js/director.js:1901-1942, 3670-3678`
- **原本的好设计**：芝士私聊只说现象（“走廊尽头有人在敲铁门 声音跟直播间里一模一样?” → “就在门外 敲得好急 我要不要开门看一眼?”），27 在公屏闪发一条 2.2 秒被删的提醒（“别回私信 在公屏让她换个动作”）。玩家得自己反应过来“她左手敲桌声就是芝士门外的砸门声”，随后无论在公屏发任何占住她手的话/动作/搞笑表情包，还是花积分兑喝水/伸懒腰，都能在 0.12 秒内打断敲桌救下他。
- **被怎么改坏的**：删掉了公屏动作与表情包打断判定，强行锁死只能花积分买喝水/伸懒腰；为了逼玩家点积分，竟然让快吓疯的芝士在私聊里直接指挥玩家点 UI（`“门外敲的跟她敲桌一个拍子 你快点右上角兑喝口热可可占住她的手”`），还让右上角按钮闪金框、让 27 私聊喂饭（`“光在公屏喊她没用 用积分或礼物让她端杯子停手”`）。谜题直接被剧透光，角色也完全出戏。

### 2. 公屏主对话直接绕开了 `Mogents` 原本写好的 60Hz 本体感知、五层记忆、抢键系统和群像陪聊
- **位置**：`Momo/site/js/chat.js:655-707`、`Momo/site/js/api.js:803-825`、`Mogents/mogents/v6_stage_engine.py`
- **原本的好设计**：`chat.js` 走 `/api/turn` 带出常驻与路人自然接嘴（`viewers`）、梗追踪和肢体反应，同时并行跑 `WW.mogents.turn` 上传 `collectProprioceptiveFrame()` 的 23 项实时传感器；`Mogents` 的 `ProprioceptiveLedger`（858 行）处理第二次点同一支舞跳过看副屏（“刚不才给你比过一遍吗”）、代词指代（“把刚才那个再来一遍”）、二次喝凉可可记仇、读档既视感、同形词防误伤（`雷霆队`/`滚木`）和输入框抢键 `GhostPenEngine`。
- **被怎么改坏的**：`chat.js` 改成一旦有 `v6Step` 就彻底跳过 `/api/turn` 和 `WW.mogents.turn`，还硬塞 `viewers: []`，导致玩家每发弹幕再也没有任何观众顺嘴接话；`v6Step` 漏传了 `collectProprioceptiveFrame()`，后端 `V6SessionEngine` 也完全没接 `MogentsHarness` 和 `ProprioceptiveLedger`，整套感知与记忆系统直接悬空成了死代码。

### 3. 积分兑换第 3 幕“回头看一眼”原本“她说『不要』+ 平台退回积分”的破规设计被删了
- **位置**：`Momo/site/js/perks.js:225-275`
- **原本的好设计**：第 1–2 幕兑“回头看一眼”，她转头看墙耸肩说“没人呀”；第 3 幕兑，她停顿后只打两个字 **`不要`**，系统灰字弹出 **`寞寞 拒绝了这次兑换 积分已退回`**（第一次打破“主播必须执行积分兑换”的平台规矩）；第 4 幕再兑，她极慢地斜着越过镜头往**你身后**看 7 秒，一言不发。第 3 幕兑“看镜头 3 秒”原本也是 3 秒到了不移开眼、一句话不说死盯满 8 秒。
- **被怎么改坏的**：把第 3 幕拒绝兑换并退积分的分支整个删掉了，第 2–4 幕混在一起调 `fetchV6PerkLine` 补一句大白话（`“你身后回头看了吗”` / `“你以为我在看哪”`），把原本靠沉默和打破平台规则做出来的寒意全毁了。

### 6. 第一幕硬插 18 秒 `eggWindowBeat` 起哄窗口，台词穿帮且卡住原本顺滑的“一点动作就撞倒笔筒”节奏
- **位置**：`Momo/site/js/director.js:973, 1021-1046, 3711`
- **原本的好设计**：开场 `摸头 → 问学什么 → 掉笔` 节奏紧凑；掉笔前玩家只要主动在公屏点任何手部动作或发表情包，就顺势在做完动作回座时撞倒笔筒掉笔（`penDropBeat(act1Clip)`）。
- **被怎么改坏的**：中间硬塞了 18 秒 `eggWindowBeat`，开播才二十来秒芝士就说 `“写一晚上了 新来的在公屏点个舞或者动作让她活动下筋骨呗w”`（时间穿帮），还加了 `!D.eggWindow?.active` 拦住 `penDropBeat(act1Clip)`，导致玩家点日常动作不再顺势掉笔，非得干等窗口结束再摔一次笔筒。

### 7. 第四幕私聊说服常驻写死成单线关键词正则，错把“看过第 0 天”当成夜航信你的前提
- **位置**：`Mogents/mogents/v6_stage_engine.py:486-548`
- **原本的好设计**：`Monet` 里设计了多条劝说与施压分支，以及 `SOLID` / `SHAKY` 两档牢固度。
- **被怎么改坏的**：`v6_stage_engine.py` 写成了死板单线 `if not st.day0_seen: reply = "没实锤少扯"`、`"40秒" in clean_text`、`"868" in clean_text`，既错绑了第 0 天，又没接提问箱记录转发与后台证据表计分。

### 8. 纯粹通关（光荣的进化）的三处防作弊门槛被暗中放宽了
- **位置**：`Momo/server/mogents_router.py:587`、`Momo/site/dev/tongzilou.html:3495, 4803`
- **被怎么改坏的**：
  1. `mogents_router.py:587` 删掉了 `"host_room_sensory_cues"`，导致向提问箱套问主播房间门口特征不再标记 `qbox_solution_not_asked = False`。
  2. `tongzilou.html:4803` 把 `markNonTrueRoomTaint` 挪进了 `if (r.isTrapRoom)` 内部，导致在走廊里乱推普通非陷阱假门不再计入 `non_true_rooms_entered` 污点。
  3. `tongzilou.html:3495` 清空了 `onPickupBrassKey` 的污染标记，去撬信报箱摸出备用铜钥匙不再取消“一楼门禁零碰信报箱一次盲开”，与结算核验文案自相矛盾。

### 9. `Monet` 纯白视角右侧抽屉被删掉了完整的 7 轨详情面板
- **位置**：`Monet/site/app.js:850-857`
- **原本的好设计**：`renderOmega()` 点开任意节点和分支时，调用 `buildChordInspectorHTML(sn, ch)` 完整展示玩家输入、寞寞反应、常驻反应、状态变更、五层归因和派发给 `Mogents` 的动作详情。
- **被怎么改坏的**：换成了只有 4 行字（节点标题 + 一句 `sample_line`）的缩水框，导致纯白复盘视图点开节点后看不到任何常驻反应与因果链细节。

### 10. 批量字符串替换在 `Monet` 与 `Mogents` 里造出了多处叠词病句和残缺标点
- **位置**：`Monet/monet/catalog/momo/cast.py:248,252,257`、`acts_0_to_2.py:1107,1497`、`acts_3_to_5.py:477,1695,1781`、`Mogents/mogents/systems/action_requests.py:766-793`
- **具体坏点**：
  - `"暗渠"` 机械替换成 `"回放私聊"`，造出 `历史回放私聊回放私聊`、`回放私聊回放私聊消息`、`4秒小林私聊回放私聊`、`抢回放死人回放私聊`；
  - 删章节号留下半截斜杠 `/#3 开启小窗分屏...`；
  - `action_requests.py` 动作分解造出 `不眨眼直视镜头不眨眼`、`单手指向镜头镜头`、`右手右手向上直指`、`双臂宽幅双臂大幅水平横扫`。

### 11. 为迁就死板单测，用脚本一刀切删掉了 `Monet` 目录里上百条括号内的设计规则备注
- **位置**：`Monet/monet/catalog/momo/{acts_0_to_2.py, acts_3_to_5.py, granular_choices.py}`、`Monet/site/generated/monet_bundle.js`
- **被怎么改坏的**：为了过“标签里不准带括号”的测试，把原本写在节点标签与台词契约括号里的具体机制（例如“同局再说第 2 次直接破纸弹手移出”“半分钟后撑不住偷偷匿名投问：小林走之前还生我气吗”“第五幕筒子楼公告栏动态刷出芝士寻人启事”）全删掉了，导出包 `monet_bundle.js` 从 445KB 缩水到 324KB 且压成了单行。应当区分“给玩家看的台词”和“给开发者看的设计工作台备注”，把真正有信息量的机制说明恢复回来，并恢复多行可读导出。

### 12. 前端 `chatty()` 无差别把汉字间空格全改成逗号 + `her.md` 示例前后打架
- **位置**：`Momo/site/js/chat.js:62-74`、`Momo/site/js/perks.js:37`、`Momo/server/prompts/her.md:19,27`
- **被怎么改坏的**：模型输出用 `VoiceLinter` 纠偏“整句拿空格代逗号”是对的，但前端 `chatty()` 对所有现成剧本短句和路人弹幕无差别执行汉字间空格转逗号，会把正常的语气停顿（如 `卧槽 真假`、`一 二 三`）硬塞进逗号；同时 `her.md` 第 27 行要求正常打逗号，第 19 行却还留着 `「刚那题我算了三遍 三遍答案都不一样」` 的空格断句旧示例，提示词内部打架。

### 13. `Momo` 仓库根目录下三个 git submodule 目录被换成了软链接，导致 `git status` 报错
- **位置**：`Momo/{Mogents, Monet, Motions}`
- **被怎么改坏的**：`Momo/.gitmodules` 注册了 `Mogents`、`Monet`、`Motions` 三个子模块目录，之前改成了指向 `../Mogents` 等的符号链接，导致在 `Momo` 仓库执行 `git status` 直接报 `error: expected submodule path 'Mogents' not to be a symbolic link`。必须恢复为正常的子模块目录结构。

---

## 三、下一步修复顺序（先不动手改业务代码，确认后按序执行）

1. **先修地基与回退误伤**：恢复 `Momo` 正常子模块目录；恢复第三幕公屏+积分双路救芝士原版悬疑台词；恢复 `perks.js` 第 3 幕拒绝回头退积分与沉默凝视；恢复 `director.js` 开场紧凑掉笔链；恢复 `tongzilou.html` 与 `mogents_router.py` 纯粹通关四道严密门控；恢复 `Monet` 纯白视角 7 轨详情抽屉、被误删的括号内有效机制备注与无叠词文本；统一 `her.md` 示例并收敛前端空格转逗号范围。
3. **跑全套单测与线上 `deepseek-flash` 端到端回归验证**。


---

## 四、逐项修复验收与实玩新抓出的 5 个深层隐患记录

### （一）前文 13 处改坏点的逐条修复核验
1. **第三幕救芝士（`Momo/site/js/director.js`）**：已恢复原版悬疑私聊（芝士只说门外有人敲铁门跟直播间动静很像、问要不要开门看一眼，27 公屏闪发 2.2 秒被删提醒），删除右上角闪金框与教点按钮的喂饭台词；恢复公屏手部动作/搞笑表情包 + 积分喝水/伸懒腰双路打断救人。
2. **公屏主对话与 60Hz 本体感知闭环（`Momo/site/js/chat.js`、`mogents_client.js`、`Mogents/mogents/bridge.py`、`v6_stage_engine.py`）**：`chat.js` 恢复 `/api/turn` 与 `v6Step` 并行合并，保留观众陪聊 `viewers`、骂人/越界/玩梗阶梯；`v6Step` 全程上传 `collectProprioceptiveFrame()` 23 项传感器，`V6SessionEngine` 与 `MogentsHarness` 共享同一份 `ProprioceptiveLedger`（凉可可两步记忆、动作熟能生巧免重学、代词指代回指、跨读档既视感全部打通）。
3. **积分兑换第 3 幕破规拒单退积分（`Momo/site/js/perks.js`、`v6_stage_engine.py`）**：已恢复第 3 幕兑“回头看一眼”打 `不要` 并弹系统灰字退回积分、第 4 幕沉默越肩凝视 7 秒、第 3 幕起兑“看镜头 3 秒”一言不发死盯满 8 秒。
6. **第一幕开场掉笔链（`Momo/site/js/director.js`）**：已移除开场链里时间穿帮的 18 秒 `eggWindowBeat`，恢复问完 `在吗` 后玩家一点手部动作即顺势在回座时碰倒笔筒掉笔。
7. **第四幕多路说服四常驻与提问箱转发（`Momo/site/js/ui/chat.js`、`Monet/monet/stage_cards.py`、`v6_stage_engine.py`）**：彻底解除“必须先看第 0 天”限制；私聊头部新增 `转发提问箱记录` 按钮，支持卡片转发与口头叫对方去翻提问箱两条路径，经 `peek_qbox` 核对本局问答原文并按 `REGULAR_EVIDENCE_RULES` 结算 `UNCONVINCED / SHAKY / SOLID`。
8. **纯粹通关三道防作弊门控（`Momo/server/mogents_router.py`、`Momo/site/dev/tongzilou.html`）**：已恢复 `/qbox` 的 `host_room_sensory_cues` 污点、恢复 `tongzilou.html` 撬信报箱拿铜钥匙污点、恢复走廊敲任何非真门均记 `non_true_rooms_entered` 污点。
9. **`Monet` 纯白视角 7 轨抽屉（`Monet/site/app.js`）**：`renderOmega()` 已恢复 `${buildChordInspectorHTML(sn, ch)}` 完整 7 轨详情。
10. **机械替换叠词与残缺标点（`Monet`、`Mogents/mogents/systems/action_requests.py`、`Momo/docs/*`、`Motions/*`）**：已逐篇人工通读清零（包括 `历史回放私聊回放私聊`、`单手指向镜头镜头`、`不靠…关键在于…` 等全部重写为通顺日常中文，155 个动作报幕式假台词同步改为女大学生自然口语）。
11. **`Monet` 被误删的机制备注与可读导出（`Monet/monet/catalog/momo/*`、`exporters.py`）**：已逐条恢复括号内有实质机制意义的说明，`monet_bundle.js` 恢复 12,623 行多行缩进可读格式。
12. **前端 `chatty()` 短叹词误伤与提示词自相矛盾（`Momo/site/js/chat.js`、`Momo/server/prompts/{her,regs,npc,setting,examples}.md`）**：已删掉 `regs.md` 中“要停就空一格”的旧规并清零全部提示词里的空格代逗号示例；`chatty()` 与 `ChineseSurfaceLinter` 改为双字以上分句空格转逗号，保留 `一 二 三` 等单字短停顿。
13. **`Momo` 子模块目录报错（`Momo/{Mogents,Monet,Motions}`、`app.py`、`mogents_router.py`）**：已恢复标准子模块空目录并补充同级仓库加载回退，`git status` 零报错。

### （二）整局实玩与逐行核查中额外抓出并修好的 5 个深层 Bug
1. **私聊界面点击发送后常驻回复气泡被吞（`Momo/site/js/ui/chat.js:828`）**：原 `dmApi.send` 调完 `WW.mogents.sendDm` 后把 `handledByMogents` 设为 `true`，跳过了真正负责把 `res.reply` 渲染进 `#dm-feed` 的 `standaloneDmReply`，导致浏览器里手打发私聊看不到对方回话。已修复并经浏览器实测确认气泡正常上屏。
2. **第四幕公屏打“高数救我”或商量“待会我发救我”提前误灭常驻绿点（`Momo/site/js/ui/chat.js:1739`）**：原输入框发送处只要匹配 `/救我/` 就直接调 `extinguishActors`，绕开了导演层的第四幕防误触判断。已收紧为仅在 `WW.climax.running && WW.climax.phase === 'reconnect'` 重连逃生窗口触发。
3. **第五幕同桌对峙输入“不去，我要走了”被误判成答应留下进结局 A（`Momo/site/js/climax.js:248, 357`）**：原 `AGREE_RX` 写了 `((不会|不|别|绝不|怎会).{0,4}(离开|走|下线))` 且排在 `REFUSE_RX` 前面，把 `不` + `去，我要` + `走` 误匹配成了“不走”！已把 `REFUSE_RX` 提到最前并收紧 `AGREE_RX`，实测“不去，我要走了”准确触发拒留踢出。
4. **纯白终章《光荣的进化》投影接口因 `v6:` 诊断标签混入 `monet_trace` 抛 500 异常（`Momo/server/mogents_router.py:522, 737`）**：原 `/v6-step` 把 `v6:...` 塞进了 `rec["monet_trace"]`，导致通关后请求 `/api/mogents/bright-space` 报 `UnregisteredReferenceError`。已拆分为独立 `v6_trace` 并过滤合法 `choice_id`，实测纯白终章 34 节点投影与 491KB 视图正常返回。
