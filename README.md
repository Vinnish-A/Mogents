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
