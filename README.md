# Mogents

Mogents 读取同级 Monet 的剧本，解释玩家在公屏、私聊和提问箱里的输入，并生成角色回应。剧情状态、台词示例、证据核对、记分和结局由 Monet 决定。

## 开发

在 Momo 工作树中执行 `python3 -m pytest -q`。独立启动需要配置 `MOMO_STATE`，用 `MOMO_SCRIPT` 可以指定另一个剧本目录。默认读取同级 `Monet/scripts/momo`。模型配置由 `config.py` 从主仓读取。

## 会话和生成

- 每个 sid 只有一个 Monet Session。同一会话串行处理消息、演出回执和读档。
- `monet_contract.py` 读取剧本。角色只能查看公屏和自己有权限的对话。闲聊记忆每个角色、频道最多五条。已核实的证据从当前分支的事件读取，立约以 Monet 的名单为准。
- `critical.py` 和 `recognition.py` 识别意图、回放位置与原件。常驻说话前将意图判定和台词生成分开，判定选项和剧情行为表不传给常驻。角色可以按亲历提出顾虑，不知道下一步怎么走。提问箱先读本局能问的场次和最近的匿名问答。追问列表缺了哪一场、要看正式开播前的试播，两种问法都能认。Monet 决定这一幕能否开放。私聊引用箱里的话，也只核对对方能看见的原文。主播普通闲聊可以在分类时起草回复。
- `grounding.py` 请求 Monet 的本轮依据。回放有明确时间和可唯一识别的本人原话时，直接按剧本引用。其他涉及事实的回复先检查冲突，再单独请求模型复核，审核失败的候选不写入对话和记忆。分类失败不计分。已由剧情确认的事件不因措辞生成失败而撤销。
- `dialogue.py` 只把通过检查的回复交给前端。普通沉默和处理失败由 `failure` 区分。错误不会生成替代台词。
- `stage_routes.py` 提供剧情查询、选择、计时、回执和存档接口。演出完成以后提交当前 ticket 和 name，同名旧回执会被拒绝。六槽存档使用 Monet Store，另存与槽对应的角色记忆。

## HTTP 接入

先向 `/api/session` 发 POST 请求，保存返回的 sid。下表里的相对地址都以 `/api/mogents/` 开头。普通消息只提交一次。客户端重试时沿用原来的 message_id。

| 请求 | 用途 |
|---|---|
| POST turn | 公屏、@、礼物、背景弹幕、回调和候选梗核对。公屏显示 beat.reply，stage_outcome 用于演出 |
| POST v6-step | 私聊、提问箱、同桌和已扣分的点播。返回 reply、decision 和 stage。failure 标明未能生成或通过校验的原因 |
| POST qbox/reopen | 收到暗室完成回执后恢复当前会话的提问箱 |
| POST ghost-pen | 第二至四幕按 channel 和 recent 取灰字。只传当前窗口已经发出的最近六句，不传草稿。换窗不沿用候选，私聊原样收下并发送时传 ghost_adopted |
| GET session-state 或 ledger | 查询当前剧情与结算信息 |
| POST session-state | 同步开局种子和实际退网的角色。不会采用浏览器传入的密码和房号 |
| POST verify-door | 核对 code 或 entered_room，在门禁和楼梯节点按本局真值提交结果 |
| GET story/{sid} | 查当前节点、选择、待演出的台词、active 和 ticket |
| POST story/{sid}/choose/{choice} | 提交当前拍的明确选择。扣分和验门走专用接口 |
| POST story/{sid}/settle | 整段演完后把本次 ticket 和 active 的第二项 name 传回，过期回执返回 409 |
| POST story/{sid}/leave、return 或 timeout | 离场、回来和超时，经过的秒数由服务端计算 |
| POST story/{sid}/save/{slot} 或 restore/{slot} | 保存与恢复，slot 取 1 至 6 |
| POST forget | 清除 sid 对应的内存会话及私有存档 |

### 能猫换房

剧情视图的 `room.joined` 表示这一局已经发过「在吗」，`room.can_leave` 表示此时能主动切出寞寞房间。旁观和催促阶段可以自由进出。入局后返回首页、换台或在其他房间关掉最后一个寞寞小窗，提交 `POST story/{sid}/leave`，正文为 `{"reason":"switch","ticket":"当前票据"}`。小窗还在、只换机位或切到后台时无需离场。真正关窗的离场回执仍然用空正文。

普通离场时 `away` 为真，`room.remaining` 给出宽限剩余秒数。切到第三间房、再次关窗和重启都不会重置这段时间。回寞寞房时用离场后的票据提交 `POST story/{sid}/return`，再取现场。时间到后请求剧情即按 Monet 结果结算，客户端无需传入秒数。被踢单独使用 `kick.cause` 和 `kick.remaining`。模拟断网由演出自行恢复。

主仓的 `tools/test/monet_mainline_test.py` 会启动临时 HTTP 服务，使用真实模型。它模拟渲染完成回执，第一幕等进房满三分钟才回传鸡叫演出完成。测试与浏览器导演的演出验收相互独立。
