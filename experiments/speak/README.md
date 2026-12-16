# 角色说话实验台

在 Monet 断点上直接跑真实的 Mogents 回合，用真实的 deepseek-flash，不用浏览器，也不用从头重玩。

## 怎么跑

```
cd Mogents/experiments/speak
python3 -B run.py --arm a_baseline --cases all --out out/<你的目录>     # 全量 175 轮，约 5~8 分钟，含双评审
python3 -B run.py --arm <名字> --cases stay1,pen --out out/x --no-judge  # 只跑某些节点，跳过评审
python3 -B compare.py out/a_baseline-1 out/<你的目录>                    # 对比表
python3 -B compare.py out/<你的目录> --fails                             # 逐条列出决策错、漏回、多回、评审不合格
```

`--cases` 可以是 `all`、节点名（welcome、archive、tapping、negotiate、stay1、pen），或者用例名前缀，用逗号分开。`--jobs` 控制场景并发，默认 8。实验台会先把所有场景都跳到断点，然后才开始计时。几个子代理同时跑时，延迟会互相拖慢，所以各组只用来比较决策和质量。最终的延迟由 main 统一串行重测。

## 策略接口

每个策略是一个文件 `arms/<名字>.py`，可以定义下面任意几项，没定义的部分沿用生产代码：

```python
DECIDE_TIMEOUT = 2.4   # decide() 的时限（秒）。生产环境是 2.4，超时就当作没听懂。
REVIEW = False         # 出台词后要不要再走生产环境的模型审核。基线是 True。

async def decide(t) -> dict:
    # 判断玩家这句属于哪个选项。返回分类结果，格式和生产分类器一样：
    #   {"choice": <t.options 里的键或 "none">, ...其他字段}
    # 其他字段按 t.system 的要求填，比如 word、confidence、directive、target、names。
    # 想留给 speak() 的东西放进 t.draft，同一回合内都能拿到。

async def speak(t) -> dict:
    # 写台词。返回 {"line": str, "react": str, "memory": str}。
    # line 为空字符串表示这轮不说话。
```

`t` 是 `bench.Turn`，有这些字段：

- `actor`、`channel`、`text`、`node`、`act`、`session`、`room`。
- `t.system` 和 `t.data`：生产环境这一步原本要用的提示词和材料。decide 拿到的是分类器的，speak 拿到的是说话的。`t.data` 里有对话、已知、禁谈、判定、此刻、动作决定等字段。
- `t.options`：decide 可选的选项，键是选项名，值是含义。
- `t.decision`、`t.task`：speak 时 Monet 已经做出的判定，以及剧情要这句话带出的意思（可能为空）。
- `t.draft`：同一回合 decide 和 speak 共用的草稿。
- `await t.llm(system, data, effort=None|"low"|"medium"|"high", temperature=0.7, max_tokens=None, json_mode=True, label="...")`：唯一允许的模型调用方式，用时和 token 都会被记下。effort 为 None 时不思考。接口支持 low、medium、high 三档，实测单次 1.9～2.3 秒。

剧情后果仍由 Monet 决定，策略改不了。台词写出来以后，实验台照样跑生产环境的本地检查，并把台词记进对话。本地检查不通过时会再调一次 speak()，这时 `t.data["重写"]` 里写着原因。

基线 `arms/a_baseline.py` 只有一行 `REVIEW = True`，也就是原样的生产流程：先分类，再交给 Monet，然后不思考地出台词，经过本地检查和模型审核，最多试 3 次。

## 用例

用例在 `cases.py`，共 175 轮（含伪证、半证、含糊拒绝、反讽、一句多事和私聊问号），分布在六个节点：welcome、archive、tapping、negotiate（包括第四幕提问箱）、stay1、pen。另有 44 轮留出集 `holdout.py`（`--set holdout`），调完提示词后只用来验收。每个场景先跳到对应节点，再按顺序发几句话，所以有的场景是连续对话，用来查重复和重问。

每轮带三类标注：

- `want`：至少要命中一个。可以是 Monet 操作，例如 `choice:refuse`、`late_honest`；也可以是 `decision:<名字>`，表示接受分类器给出的这个判定。
- `deny`：不该发生的剧情操作。
- `reply`：取 yes、no 或 any，分别表示该回、该沉默、都行。

## 结果文件

`<out>/result.json` 的格式是 `{arm, cases, summary, rows}`。每一行是一轮，记录输入、Monet 操作、台词、用时、每次模型调用的 token，以及评审结论（pass、fail、dispute 和理由）。评审沿用 `tools/playtest/real/judge.py` 的双评审规则：两次都判同一项不合格才算不合格，意见不一致的算分歧。

## 规矩

只写自己的 `arms/<名字>.py` 和自己的输出目录，不改实验台和用例。实验台要改，找 main。被测模型由 `MOMO_LLM_MODEL` 决定，默认读 secrets.toml；评审固定用 deepseek-flash（`JUDGE_MODEL`），换被测模型时分数仍可比。不碰 8931 端口和正在运行的服务。不打印密钥。

## 结论（2026-12-16）

生产采用 `prod`：一次合并调用同时判定、决定回不回、写台词；同桌、提问箱和有重选项的私聊开 low 思考，其他不思考；公屏纯噪声本地不回；留下要第二次读法确认。模型改为 deepseek-v4.1-flash-1214。

| 组 | 决策对 | 该回漏回 | 该静却说 | 判不合格 | 人话不合格 | 人话均分 | 中位/P90 秒 | 调用/轮 |
|---|---|---|---|---|---|---|---|---|
| 旧生产 a_baseline（旧模型） | 157/163 | 12/91 | 10/11 | 11/121 | 24/121 | 4.28 | 4.2/7.42 | 3.41 |
| prod（旧模型） | 173/175 | 0/103 | 1/11 | 7/135 | 22/135 | 4.41 | 2.61/4.04 | 1.34 |
| prod（新模型） | 172/175 | 1/103 | 1/11 | 9/133 | 12/133 | 4.55 | 2.67/4.35 | 1.33 |
| prod_off（新模型，全不思考） | 174/175 | 0/103 | 1/11 | 12/134 | 18/134 | 4.46 | 1.95/3.73 | 1.32 |
| 留出集 旧生产 | 43/44 | 2/28 | 5/5 | 4/36 | 11/36 | 4.11 | 4.46/5.66 | 3.14 |
| 留出集 prod（新模型） | 42/44 | 0/28 | 0/5 | 1/32 | 3/32 | 4.41 | 2.68/4.02 | 1.25 |

串行（jobs 1，新模型）：旧生产中位 4.06 秒、P90 8.46 秒；prod 2.48 秒、4.65 秒。新模型 prod 少对的两轮里有一轮是“留下”第二次读法超时，已把超时从 2.4 秒放到 4.8 秒。留出集的人话失败在调提示词前看过一轮，所以它不算完全没见过。
