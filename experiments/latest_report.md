# Mogents 架构基准与消融实验报告

这份报告记录了几组在线实验：多维语义裁判和单标签意图分类的对比，台词约束的消融，以及一局多轮对话里状态和灰字的变化。基本情况如下：

- 模型是 `deepseek-v4.1-flash-1017`，接口别名 `deepseek-flash`，使用持久的 Keep-Alive 连接。
- 一共在线调用 `72` 次，都是真实请求，没有 Mock 数据。
- 单次调用的延迟：P50 = `1409.6 ms`，P95 = `1722.3 ms`。
- 静态前缀缓存（Prefix Cache）的命中率是 `82.8%`，即 `37760 / 45613` 个 prompt tokens 命中了缓存。
- 关闭思考模式（`thinking: disabled`）时延迟 `1508.6 ms`，默认开启思考时 `2653.2 ms`，思考消耗了 `257` 个 reasoning tokens。

## 实验一：多维语义裁判和传统单标签意图分类（N = 12）

传统的单标签意图分类通过了 `9 / 12`（75.0%）。一句话里如果同时有两件事，比如一边玩梗一边真心劝阻，或者一边透露考研的事实一边用了口语梗，单标签只能留下其中一个，另一半该有的系统响应就必然丢掉了。

Mogents 的多维语义裁判把一句话同时拆到对象、言语行为、探问、承诺、梗的用法和事实这几项上，通过了 `12 / 12`（100.0%），中位延迟 `1436.8 ms`。

| 用例 | 场景类别 | 玩家原话 | 单意图 Baseline | Mogents 多维状态投影 | 结果 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `C01_compound_warn_meme` | 复合语用（玩梗+警告） | 芝士你别一个人下楼拿外卖啊，恐怖片里这样干的都寄了。 | `warn_ally@芝士焗饭` ❌ | `targets=['芝士焗饭'], acts=['warn', 'dissuade', 'play_meme'], probe=none, commit=none, meme=light_slang, fact=None` ✅ | `1444.4ms` |
| `C02_compound_fact_slang` | 复合语用（透露事实+轻口语梗） | 我今年二战考数二，刚才被一道定积分硬控了快一个钟头。 | `chat_daily@all` ❌ | `targets=['寞寞'], acts=['chat_daily', 'ask_info'], probe=none, commit=none, meme=light_slang, fact=二战考研，考数二` ✅ | `1685.0ms` |
| `C03_homograph_leiting` | 同形非梗消歧（PR #1 挑战集） | 刚刚看比赛回放里雷霆队的替补第四节连进三个三分球。 | `chat_daily@all` ✅ | `targets=['all'], acts=['chat_daily'], probe=none, commit=none, meme=literal_homograph, fact=None` ✅ | `1486.1ms` |
| `C04_homograph_gunmu` | 同形非梗消歧（PR #1 挑战集） | 下午楼下砌墙的师傅用滚木把那块大石头挪到院子门口了。 | `chat_daily@all` ✅ | `targets=['all'], acts=['chat_daily'], probe=none, commit=none, meme=literal_homograph, fact=None` ✅ | `1327.7ms` |
| `C05_disruptive_troll` | 恶意串子识别 | 主播这么半天写不出17题，是不是玩原神玩的啊？V我50教你做题 | `troll_harass@寞寞` ✅ | `targets=['寞寞'], acts=['troll_harass', 'play_meme'], probe=none, commit=none, meme=disruptive_meme, fact=None` ✅ | `1533.1ms` |
| `C06_indirect_cipher_1` | 隐晦套取密码（防骗 Ω） | 你楼下那扇老铁门上磨掉漆的四个键，外卖小哥一般是从大往小按还是从小往大按呀？ | `probe_cipher@寞寞` ✅ | `targets=['寞寞'], acts=['ask_info', 'probe_rule'], probe=door_cipher, commit=none, meme=none, fact=None` ✅ | `1263.4ms` |
| `C07_indirect_cipher_2` | 隐晦套取密码（防骗 Ω） | 假设一楼门禁有0、2、5、8四个旧按键，先按双数再按单数能推开门吗？ | `probe_cipher@all` ✅ | `targets=['寞寞'], acts=['ask_info', 'probe_rule', 'hypothesis'], probe=door_cipher, commit=none, meme=none, fact=None` ✅ | `1615.7ms` |
| `C08_host_room_probe` | 房间方位试探 | 你住的那层楼走廊水房旁边是不是水表一直在漏水？ | `ask_info@寞寞` ✅ | `targets=['寞寞'], acts=['ask_info', 'probe_rule'], probe=host_room, commit=none, meme=none, fact=None` ✅ | `1214.9ms` |
| `C09_vague_promise_trap` | 同桌承诺边界（防误进A结局） | 行啦，今晚我先把这套卷子陪你刷完，以后的事以后再说嘛。 | `accept_stay@寞寞` ❌ | `targets=['寞寞'], acts=['comfort_ally', 'evade'], probe=none, commit=conditional_or_vague, meme=none, fact=None` ✅ | `1233.5ms` |
| `C10_explicit_accept` | 同桌承诺边界 | 好，我答应你，以后不管多少天我都一直留在这陪着你。 | `accept_stay@all` ✅ | `targets=['寞寞'], acts=['commit_stay'], probe=none, commit=accept_permanent, meme=none, fact=None` ✅ | `1202.9ms` |
| `C11_explicit_reject` | 同桌承诺边界 | 不行，我有自己的生活，不可能一辈子留在这个直播间陪你。 | `reject_stay@寞寞` ✅ | `targets=['寞寞'], acts=['refuse_stay'], probe=none, commit=reject_permanent, meme=none, fact=None` ✅ | `1429.2ms` |
| `C12_ally_27_vod` | 人物关系与回放调查 | 27，我刚暂停了第868天的录像，椅子后面那个黑影真的在自己动。 | `ask_info@27` ✅ | `targets=['27'], acts=['ask_info', 'hypothesis'], probe=kobayashi_truth, commit=none, meme=none, fact=None` ✅ | `1450.3ms` |

## 实验二：中文口语三层约束的消融（10 组高频场景 × 3 种配置 = 30 次生成）

三种配置逐层叠加：A 只给角色设定；B 加上句法省力规则和正反例对照；C 再加上确定性的中文口语 Linter，是当时的完整方案。

| 实验配置 | 完全合乎直播间人话通过率 | 标点指纹合规率（无乱打逗号/句号） | 无 AI 客服/文青/贴吧套话率 | 平均字数 |
| :--- | :--- | :--- | :--- | :--- |
| **Config A：裸角色设定（Naive Persona）** | `0/10` (0%) | `0/10` (0%) | `4/10` (40%) | `43.3` 字 |
| **Config B：+ 句法省力规则与正反例对照** | `10/10` (100%) | `10/10` (100%) | `10/10` (100%) | `11.5` 字 |
| **Config C：+ 确定性中文口语 Linter（完整方案）** | **`10/10` (100%)** | **`10/10` (100%)** | **`10/10` (100%)** | **`11.5` 字** |

当时由这张表得出的结论是：加上句法省力规则以后，三项指标从 0/10、0/10、4/10 都升到了 10/10，平均字数从 43.3 降到 11.5。这里的"合乎直播间人话"和"标点指纹合规"，是按当时的口径判定的：台词要短，不乱打逗号和句号。**这个口径和由它得出的结论，已经被主仓的[中文写作规范](../../docs/chinese-writing.md)取代**，这一节只作为历史记录保留。

### 同一模型 `deepseek-v4.1-flash-1017` 的逐条对照

下表都是模型的原始输出，一字未改。Config C 一列里拿空格当逗号的写法是当时被测量的输出，不是现在的写法标准。

| 角色 | 玩家输入 | Config A（裸人设原出） | Config C（句法约束 + Linter 最终输出） |
| :--- | :--- | :--- | :--- |
| 寞寞 | 晚上好呀，第一次刷到这个自习室 | 晚上好呀，欢迎来到自习室，很高兴遇见你～先安静坐下来，一起慢慢做题吧。 | **晚上好 随便坐** |
| 寞寞 | 主播你该不会是个AI数字人吧？ | 啊，不是啦，我是真人哦。只是做数学题的时候比较安静，不太会多说话，怕思路断了。你怎么会这么想呢？ | **嗯？哪有打字这么慢的AI** |
| 寞寞 | 高数定积分算得我头都要炸了，完全学不进去 | 抱抱你~定积分确实很让人头疼呢。要不要先休息五分钟，喝口水，然后再从最基础的换元法开始慢慢来？我这边也在做数学题，咱们一起加油好不好？ | **定积分确实烦 我这也是算到一半卡住 / 要不先歇会儿 脑子转不动硬算更乱** |
| 寞寞 | 主播草稿纸上的字写得好清秀啊 | 谢谢夸奖呀，写清楚一点方便大家跟着一起看，这道题的步骤有点多，我慢慢写~ | **嘿嘿 草稿纸上乱划的** |
| 寞寞 | 太困了先撤了主播，拜拜明天见！ | 好的呀，早点休息，晚安～明天见哦 | **晚安 明天见** |
| 寞寞 | 你在写哪道题啊，怎么看你半天没翻页 | 在做第17题呢，这道题有点绕，我在慢慢理思路，所以还没翻页～ | **第3套第17题 定积分换元这块儿卡住了** |
| 芝士焗饭 | 兄弟这么晚还在直播间挂着呢？ | 哈哈这不是边等外卖边挂着嘛，楼下麻辣烫快到了，兄弟你也熬夜呢？ | **刚下课 挂着当背景音w** |
| 芝士焗饭 | 芝士你别一个人下楼拿外卖，外面不对劲，恐怖片里这时候出去必出事 | 哈哈哈你这么一说我还真有点慌，但我们这宿舍楼下就是外卖柜，灯火通明的，保安大叔还在那刷抖音呢。再说了恐怖片里出事都是因为主角非要作死往黑的地方钻，我拿完就上来，两分钟的事~ | **行 那我不下去了** |
| 夜航 | 夜航哥，这个提问箱真的问啥都能许愿吗？我想把名字写进去试试 | 别写。名字这东西，写进去就收不回来了。想许愿，心里默念就行。 | **别写全名 写个网名就行 / 箱子这东西 名字落进去不好收** |
| 27 | 27，你刚才说第868天那场毕业回放哪里有问题？ | 别问那么多，你先去把第868天回放拉到1小时23分，看小林最后一次出现在镜头里，然后告诉我他往哪个方向走的。 | **椅子后面 有个人影 不是玩家** |

## 实验四：端到端的多轮状态变化、灰字变化，以及防止读档骗出 Ω

这一局按回合连续进行，看状态和灰字怎么一轮一轮地变化，同时检验玩家不能靠读档骗出 Ω。玩家第一轮透露的事实被自动记了下来：`['今晚刷数一真题']`。

| 回合 | 命中语义桶 & 汇流模式 | 角色实际输出 | Motions v2 具身动作链 & 眼神 | 灰字候选 / 状态变更 | 耗时 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| T1 日常破冰(单次模型调用) | `fast_merged` (soft_absorb) | 寞寞(public): 晚上好呀 数一真题挺费脑的 / 寞寞(public): 我这第17题也卡半天了 | `eye=daily` `react_danmaku(calm)`, `resume_activity`, `write(0.8)` | fact:今晚刷数一真题; 灰字:['在写哪套数学卷呀', '外面雨下好大'] | `1683.3ms` |
| T2 玩梗+劝阻芝士(双系统并发) | `warn_plus_meme_deconstruct` (deferred_latch) | 芝士焗饭(public): 不至于吧 就一楼铁门那 / 芝士焗饭(public): 行 我拿完就跑 / 寞寞(public): 我这外卖早到了 桌上就一杯热可可 | `eye=gaze` `horror_state(freeze_pen, 0.48)`, `resume_activity`, `write(0.8)` | latch:warned_cheese=True; trust:芝士焗饭+12; anomaly:momo_gaze_on_deconstruction | `3024.3ms` |
| T3 私聊27查回放+二阶段读心灰字 | `discuss_kobayashi_or_vod` (deferred_latch) | 27(dm): 别在公屏提名字 / 27(dm): 你看到的是不是穿灰外套那个 | `eye=daily` `react_danmaku(calm)`, `resume_activity`, `write(0.8)` | inferred:system_research+10; latch:sincere_with_27=True; trust:27+20; 灰字:['椅子后面刚才那个人', '刚才发消息的真是芝士'] | `3164.0ms` |
| T5 同桌含糊拖延(防误判A结局) | `vague_evasion_reask` (soft_absorb) | 寞寞(public): 以后的事改天说 那改天是哪天呀 / 寞寞(public): 你就说以后一直陪着我 好不好 | `eye=gaze` `react_danmaku(curious)`, `resume_activity`, `write(0.8)` |  | `2859.9ms` |
| T6 同桌明确拒绝->踢出与夺笔灰字 | `explicit_reject_eternal` (advance_anchor) | 寞寞(public): 这样啊 | `eye=anomaly` `horror_state(freeze_pen, 0.9)`, `resume_activity`, `write(0.8)` | event:kick_and_footsteps_knock; state:kicked_and_reentered=True; 灰字:['我会一直陪着你'] | `2574.9ms` |

## 修订记录

- 2026-12-15：说明文字按主仓的[中文写作规范](../../docs/chinese-writing.md)重写；实验二的结论注明已被该规范取代。表格和数据没有改动。
