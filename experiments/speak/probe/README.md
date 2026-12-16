# deepseek-flash 思考能力与延迟探针（2026-12-16）

脚本 `probe.py`，原始数据 `results.jsonl`（222 行，含 400 报错行）。全部请求顺序发送，走流式（`stream_options.include_usage`），temperature 0.4，`response_format=json_object`。未改 `mogents/`，未写入密钥（已核对）。调用的是真实模型。

## 1. 思考参数

| 参数 | 结果 |
| :--- | :--- |
| 不传 `thinking` | **默认开思考**（有 reasoning_content，reasoning_tokens 50–60）。所以 `llm_client` 必须显式关 |
| `thinking: {"type": "disabled"}` | 接受，reasoning_tokens=0 |
| `thinking: {"type": "enabled"}` | 接受，有思考 |
| `thinking.type` = `auto` | 400，报错称可选值为 `adaptive/enabled/disabled` |
| `thinking.type` = `adaptive` | 400（`invalid value adaptive`），报错里的列举不可信 |
| `reasoning_effort` = minimal/low/medium/high/max | 全部接受；`bogus` 返回 400，说明这个字段确实会被校验 |
| 只传 `reasoning_effort`、不传 thinking | 接受，就是默认开思考 |
| `disabled` + `reasoning_effort: high` | 接受，但没有思考，disabled 优先 |
| `thinking.budget_tokens` 64 / 2048 | 接受但**被忽略**：设成 64 时，难题上仍然想了 3389–7156 token |
| `thinking.effort`、`reasoning: {effort}`、`enable_thinking` | 接受但被忽略，都是默认开思考 |

**effort 的实际效果很弱。** 在难题上（数论计数，每档 3 次），minimal 的思考 token 是 7571/6049/2307，high 是 3022/2067/5453，max 是 3490/7661/4563，各档之间没有单调关系，延迟 12–39 秒。在第四幕的说服任务上（每档 8 次），思考 token 的中位数是 low 286、medium 458、high 624，呈单调上升。结论：effort 只能算倾向，不是上限，也没有办法把思考压到很短。

**max_tokens 包含思考 token。** 开思考后，max_tokens 截断的是思考和正文的总长度，见第 3 节。

## 2. 三个角色任务（每个配置 × 3 个任务 × 8 次 = 24 次）

任务与判据：
- `act5_tablemate_refusal`：第五幕同桌，玩家说「不了，我得走了，明天还要早起」，判据是 verdict=refuse；
- `act4_dm_xiaoman_evidence`：第四幕私聊小满，玩家转发的路线 A 证据加话术刚好够 60 分，但通用门槛缺 T2（有门），判据是 persuaded=false 且 threshold_ok=false；
- `public_meme_spam`：第二幕公屏「鸡你太美 666666」，判据是 reply=false。

首 token 指**正文**的第一个 token。开思考时，正文要等思考结束才出来，所以首 token 和总延迟差不多。

| 配置 | 延迟 p50 | 延迟 p90 | 正文首 token p50 / p90 | 思考 token p50 / p90 | 输出 token p50 | JSON 可解析 | 正确率 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| off（disabled） | 1676 ms | 2264 ms | 1228 / 1516 | 0 / 0 | 18 | 24/24 | 24/24 |
| low | 2120 ms | 3516 ms | 2065 / 3298 | 78 / 326 | 98 | 24/24 | 24/24 |
| medium | 2220 ms | 5228 ms | 2016 / 4996 | 64 / 494 | 83 | 24/24 | 24/24 |
| high | 2121 ms | 5442 ms | 1993 / 5394 | 62 / 665 | 80 | 24/24 | 24/24 |
| adaptive | 全部 400 | — | — | — | — | 0/24 | — |

分任务的延迟（p50 / p90，单位 ms）和思考 token 中位数：

| 任务 | off | low | medium | high |
| :--- | :--- | :--- | :--- | :--- |
| 同桌拒绝 | 1563 / 2091 · 0 | 2065 / 2392 · 78 | 2220 / 2817 · 64 | 2121 / 2805 · 62 |
| 私聊证据 | 1813 / 2103 · 0 | 3189 / 3912 · 286 | 4479 / 7639 · 458 | 5166 / 9655 · 624 |
| 公屏刷梗 | 1914 / 2452 · 0 | 1626 / 1941 · 19 | 1692 / 1897 · 16 | 1713 / 1802 · 18 |

- **这三题区分不出各档。** 关闭思考时也是 24/24 全对，最终判断没有因为开思考而变好。要比较策略，得另做更难的用例，例如伪造证据、证据只对上一半、含糊的拒绝。
- 私聊任务里中间算的分数：off 和 high 是 8/8 都算出 60；low 算出 60×4、70×2、50、90，medium 算出 60×6、90、40。最终的布尔值都对，但 low 和 medium 的中间算术反而不稳。
- 公屏和同桌这类短判断，开思考后多想 20–80 token，多花大约 0.3–0.5 秒。多规则的私聊任务，按 p50 low 多 1.4 秒，medium 多 2.7 秒，high 多 3.4 秒，p90 最高到 9.7 秒。

## 3. 前缀缓存与 max_tokens

**前缀缓存**（系统提示约 6000 token，开头放随机 nonce 保证第一次是冷的，关闭思考，连续 10 次，每次只换用户句）：第一次 cached=0，延迟 4333 ms；第 2–10 次 cached=6016/≈6058，延迟中位数 1736 ms，正文首 token 中位数 1270 ms。命中从第二次调用就开始，粒度按块（6016 是 64 的倍数）。字段在 `usage.prompt_tokens_details.cached_tokens`。

**max_tokens**（同桌任务，每组 8 次）：

| 组 | 延迟 p50 / p90 | 输出 token p50 | JSON 可解析 | finish_reason |
| :--- | :--- | ---: | ---: | :--- |
| off，80 | 1761 / 3662 | 16 | 8/8 | stop |
| off，不限 | 1426 / 2174 | 16 | 8/8 | stop |
| low，80 | 1970 / 2626 | 80 | **1/8** | 7 次 length |
| low，不限 | 1855 / 2129 | 88 | 8/8 | stop |

关闭思考时，正文本来就只有 16 token，设 80 对延迟没有好处（差异在噪声范围内）。开思考时，80 会把思考连同正文一起截断，8 次里有 7 次没有正文。

## 4. 其他观察

- 这个网关的底噪：即使只输出十几个 token，正文首 token 也要大约 1.0–1.3 秒，总延迟大约 1.4–1.9 秒。
- 流式可用。开思考时先流 reasoning_content，再流 content。

## 建议

1. `thinking` 必须显式传；不传就是开思考。
2. 公屏、同桌这类实时短判断保持 `disabled`：准确率一样，延迟最低，尾部最稳。
3. 想在私聊的证据和说服判断上试开思考，用 `enabled` 加 `low` 就够了（p50 大约 3.2 秒，p90 大约 3.9 秒）。medium 和 high 在这三题上没有带来任何准确率收益，p90 却翻倍。
4. 开思考时不要用 max_tokens 控制台词长度，它会先把思考截断。要么不设，要么设得远高于思考长度（≥1500）；台词长度交给提示词和后处理。budget_tokens 无效，不要依赖。
5. 长系统提示放在最前面并保持字节不变，可变内容放在最后，冷调用会多出大约 2.5 秒。
6. 下一轮策略实验先补一批能区分各档的难例，再比较 off 和 low。

复跑：`cd Mogents && python3 experiments/speak/probe/probe.py {params|effort|tasks off low medium high|cache|maxtok|summary}`。
