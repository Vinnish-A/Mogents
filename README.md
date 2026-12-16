# Mogents

Mogents 读取同级 Monet 的剧本，解释玩家在公屏、私聊和提问箱里的输入，并生成角色回应。剧情状态、台词示例、证据核对、记分和结局由 Monet 决定。

## 开发

在 Momo 工作树中执行 `python3 -m pytest -q`。独立启动需要配置 `MOMO_STATE`，用 `MOMO_SCRIPT` 可以指定另一个剧本目录。默认读取同级 `Monet/scripts/momo`。模型配置由 `config.py` 从主仓读取。

## 会话和生成

- 每个 sid 只有一个 Monet Session。同一会话串行处理消息、演出回执和读档。
- `monet_contract.py` 读取剧本和人物上下文。每轮使用当前角色能看到的最近两轮对话、这次的新消息和该角色最近五条非空记忆。
- `dialogue.py` 按 P0 一次生成 line、react、action、memory。原样显示合格台词。格式或内容不合格时重写一次，调用失败时标记 fallback。必须照念、核对原话和需要在本局转发的回答使用剧本记录。
- `recognition.py` 匹配当前允许的事件和证据。提问箱转发必须能在本局历史中找到对应问答，回放文字按 Monet 的记录核对。模型不接收可执行命令。
- `stage_routes.py` 提供剧情查询、选择、计时、回执和存档接口。演出完成以后提交当前 ticket 和 name，同名旧回执会被拒绝。六槽存档使用 Monet Store，另存与槽对应的角色记忆。

## HTTP 接入

先向 `/api/session` 发 POST 请求，保存返回的 sid。下表里的相对地址都以 `/api/mogents/` 开头。普通消息只提交一次。客户端重试时沿用原来的 message_id。

| 请求 | 用途 |
|---|---|
| POST turn | 公屏、@、礼物、背景弹幕、回调和候选梗核对。公屏显示 beat.reply，stage_outcome 用于演出 |
| POST v6-step | 私聊、提问箱、同桌和已扣分的点播。返回 reply、decision 和 stage。fallback 表示使用了兜底台词 |
| POST qbox/reopen | 收到暗室完成回执后恢复当前会话的提问箱 |
| POST ghost-pen | 取当前场面的灰字候选，同一场面重复请求复用结果 |
| GET session-state 或 ledger | 查询当前剧情与结算信息 |
| POST session-state | 同步开局种子和实际退网的角色。不会采用浏览器传入的密码和房号 |
| POST verify-door | 核对 code 或 entered_room，在门禁和楼梯节点按本局真值提交结果 |
| GET story/{sid} | 查当前节点、选择、待演出的台词、active 和 ticket |
| POST story/{sid}/choose/{choice} | 提交当前拍的明确选择。扣分和验门走专用接口 |
| POST story/{sid}/settle | 整段演完后把本次 ticket 和 active 的第二项 name 传回，过期回执返回 409 |
| POST story/{sid}/leave、return 或 timeout | 离场、回来和超时，经过的秒数由服务端计算 |
| POST story/{sid}/save/{slot} 或 restore/{slot} | 保存与恢复，slot 取 1 至 6 |
| GET story/{sid}/ring | 获取 Monet 星环图、本局路径和已解锁的断点 |
| POST story/{sid}/rewind | 只在 Ω 明亮的房间里可用，按 `{"at": 断点}` 回到本局走过的断点；进房计时不回拨 |
| POST forget | 清除 sid 对应的内存会话及私有存档 |

主仓的 `tools/test/monet_mainline_test.py` 会启动临时 HTTP 服务，使用真实模型。它模拟渲染完成回执，第一幕等进房满三分钟才回传鸡叫演出完成。测试与浏览器导演的演出验收相互独立。
