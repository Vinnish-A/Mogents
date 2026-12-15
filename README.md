# Mogents

`Mogents` 是《寞寞（Momo）》的多角色对话生成、状态记忆与动作衔接引擎，直接读取 `Monet` 下发的各幕角色卡与动作依从度配置，并与前端直播间及 `Motions` 3D 动作运行时对接。

## 核心模块

- 普通公屏由 `router.py` 汇集本地预检、已学梗、搜索建议和实时雷达证据，`judge.py` 单独判断用法与言语行为。角色按阶段卡回应。会话里的 `AntiDeconstructDirector` 统一累计骚扰与辱骂，另行处理三种梗反应。逐题数据和复现方法见[评估报告](experiments/corpus_and_omen_report.md)。

- **`v6_stage_engine.py`** 依据 Monet 当前幕的人物卡处理公屏、私聊、提问箱和点播。提问箱从第二幕起使用短文字回答。门禁密码和真门牌不会通过对话告知，逐位追问到第二位时关闭提问箱，完成暗室小游戏后由 `POST /api/mogents/qbox/reopen` 恢复。询问真门牌谜底影响 Ω，问门禁密码、日期、排行不影响。私聊转发只认可服务端本局真实记录。
- **`questions.py`** 识别门禁和真门牌探问，门禁与门牌的生成和验证由 Monet 与服务端掌握。
- **`systems/action_requests.py`（155 项点播与剧情动作匹配及口语台词表）**：涵盖 `M01`–`M109` 直播点播动作、`A01`–`A08` 笔筒交互、`B01`–`B12` 自习日常小动作、`C01`–`C14` 恐怖异变、`D01`–`D10`（含 `D09b`）分支破框动作及 `W01` 走廊追逐女鬼步态；第一、二幕用自然口语接话，第三幕起自动切入冷脸异变态。
- **`linter.py`** 统一中文标点、长度及角色的打字习惯。告别语境由 Monet 人物卡处理，清洗器保留原句的词义。
- **`llm_client.py`**：基于 `LifoQueue` 连接复用的长连接池客户端（支持裸 IP SNI），提高上游前缀缓存命中率。

## 本地测试与运行

```bash
python3 -m pip install -e ../Monet -e ".[dev]"
pytest -v
cd ../server
MOMO_STATE=$(mktemp -d) MOMO_PORT=8975 ./run.sh
```


## 服务集成

Momo 在同一进程内挂载 `mogents.router.create_router(record=..., memes=..., on_name=...)`。公屏通过 `POST /api/mogents/turn` 接入，昵称通过 `POST /api/name` 接入，阶段与剧情接口位于 `/api/mogents/`。

启动时从安装的 Monet 包直接生成并缓存人物、场景、秘密、动作和状态合约。修改 Monet 后重启服务即可。Mogents 只在 `mogents/data` 中保存工具提示词和公共词表。配置默认从主仓的 `config/secrets.toml` 读取，可以通过 `MOMO_SECRETS_PATH` 指定其他配置文件。


公屏输入统一走 `stage_routes.execute_step` 和 `V6SessionEngine.step`。普通回复、@ 常驻、审核信号与定型梗演出计划共用一次结构化输出。确定性的禁忌和沉默分支可以不调用模型。动作目录预览使用 `plan_action`，不会另外生成聊天回复。`dialogue.py` 保留场景上下文、台词后处理和赠礼、常驻弹幕、回调等专用任务。

昵称表单和榜单共用 `stage_routes.review_nickname`。离线测试需要安装本项目的 Monet 包和 Mogents 的开发依赖，无需 Momo 前端目录。词表随包发布。没有模型配置时，仅跳过需要真实服务的用例。
