# Mogents

Mogents 是《寞寞（Momo）》的对话引擎。它让多个角色在直播间里说话，记住这一局里发生过的事，并把角色的话和动作接起来。它直接读取 Monet 下发的各幕人物卡和动作依从度配置；生成的结果交给前端直播间，动作交给 Motions 的 3D 运行时去做。

## 主要模块

- **普通公屏。** `router.py` 先汇集几类证据：本地预检、已经学会的梗、搜索建议和实时雷达。然后由 `judge.py` 单独判断这句话怎么用、在做什么，角色再按当前阶段的人物卡回应。骚扰和辱骂由会话里的 `AntiDeconstructDirector` 统一累计；三种梗反应另外处理。逐题数据和复现方法见[评估报告](experiments/corpus_and_omen_report.md)。
- `v6_stage_engine.py` 按 Monet 当前这一幕的人物卡，处理公屏、私聊、提问箱和点播。提问箱从第二幕起用简短的文字回答。门禁密码和真门牌不会在对话里告诉玩家：玩家逐位追问密码，问到第二位时提问箱就关闭，要等玩家完成暗室小游戏，再由 `POST /api/mogents/qbox/reopen` 恢复。追问真门牌的谜底会影响 Ω，问门禁密码、日期和排行不影响。私聊里转发的内容，只认服务端记下的本局真实记录。
- `questions.py` 识别玩家是不是在探问门禁或真门牌。门禁和门牌怎么生成、怎么验证，由 Monet 和服务端掌握。
- `systems/action_requests.py` 负责匹配点播和剧情动作，并配有每个动作的口语台词表，一共 155 项：直播点播动作 `M01`–`M109`，笔筒交互 `A01`–`A08`，自习时的日常小动作 `B01`–`B12`，恐怖异变 `C01`–`C14`，分支里打破画框的动作 `D01`–`D10` 加上 `D09b`，以及走廊追逐时女鬼的步态 `W01`。第一、二幕里，角色用自然的口语接话；从第三幕起，自动换成冷着脸的异变状态。
- `linter.py` 统一处理中文标点、长度和各个角色的打字习惯。告别的场合怎么说，由 Monet 的人物卡决定，清洗时保留原句的意思。
- `llm_client.py` 是一个长连接池客户端，用 `LifoQueue` 复用连接，支持直接用 IP 地址连接时的 SNI。复用连接是为了提高上游前缀缓存的命中率。

## 本地测试与运行

```bash
python3 -m pip install -e ../Monet -e ".[dev]"
pytest -v
cd ../server
MOMO_STATE=$(mktemp -d) MOMO_PORT=8975 ./run.sh
```

## 接入服务

Momo 在同一个进程里挂载 `mogents.router.create_router(record=..., memes=..., on_name=...)`。公屏通过 `POST /api/mogents/turn` 接入，昵称通过 `POST /api/name` 接入，阶段和剧情相关的接口都在 `/api/mogents/` 下面。

服务启动时，直接从已安装的 Monet 包生成人物、场景、秘密、动作和状态合约，并缓存起来，所以改了 Monet 之后重启服务就能生效。Mogents 自己只在 `mogents/data` 里存放工具提示词和公共词表。配置默认从主仓的 `config/secrets.toml` 读取，也可以用 `MOMO_SECRETS_PATH` 指定别的配置文件。

公屏输入统一经过 `stage_routes.execute_step` 和 `V6SessionEngine.step`。普通回复、@ 常驻、审核信号和定型梗的演出计划，都在同一次结构化输出里生成。结果已经确定的禁忌分支和沉默分支，可以不调用模型。预览动作目录时用的是 `plan_action`，它不会另外生成聊天回复。`dialogue.py` 保留场景上下文、台词后处理，以及赠礼、常驻弹幕、回调这些专门的任务。

昵称表单和榜单共用 `stage_routes.review_nickname` 做审核。离线测试只需要装好本项目的 Monet 包和 Mogents 的开发依赖，不需要 Momo 的前端目录。词表随包一起发布。没有配置模型时，只跳过那些需要真实服务的用例。
