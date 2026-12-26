"""Regenerate the report from the same paired trials. No runtime imports."""

POLICIES = {"local": "现版", "short": "只看近期", "durable": "保留经历"}
PEOPLE = ("cheese", "27", "xiaoman", "night")
CONDITIONS = {
    "0": "直接邀约",
    "1": "先发一次“在吗”",
    "2": "先发两次“在吗”",
    "8": "先发八次“在吗”",
    "late": "点完了才请他点",
    "paid": "先请他点，亲眼见到点播",
    "unseen": "点播时在私聊，没读到点播",
    "leak": "亲眼看见新人公开点名",
    "unseen_leak": "看见点播，没读到公开点名",
    "paid_buried": "见过履约，后来刷屏",
    "leak_buried": "见过点名，后来刷屏",
}


def render(rows, before):
    timing = rows["timing"]
    invites = rows["invites"]
    natural = rows["natural"]
    a, b = natural[0]["local"], natural[0]["durable"]
    early = timing["early"]["durable"]
    late = timing["kicked"]["durable"]
    table = []

    def add(*lines):
        table.extend(lines)

    def row(*columns):
        add("| " + " | ".join(map(str, columns)) + " |")

    def header(*columns):
        row(*columns)
        row(*(["---"] * len(columns)))

    add(
        "# 芝士为什么肯留下，夜航为什么愿意帮忙",
        "",
        "2026-12-26。只做离线实验。所有人物输入、选择和后果都来自临时对局，未调用语言模型。文中的“现版”指当前本地策略。反事实策略只在本目录选动作，没有接入游戏。",
        "",
        "## 结论",
        "",
        f"- 夜航直接收到退网邀约，{invites['0']['local']['night']}/24 当场答应。先塞两条一模一样的“在吗”，变成 {invites['2']['local']['night']}/24。"
        "本组没有核对笔、门和个人回放。另见[组合核验实验](FOCUS.md)。",
        f"- 芝士想趁新人吸引注意时下楼。实验组让他把新人被踢视为自己的计划可能落空。接笔就劝留住了 {early['prevented']}/24 次。等他亲眼见新人被踢、重新上线，同一句话保住 {late['prevented']}/24 次。两组都和同时间只停笔声的对照逐局配对。",
        f"- 新策略有代价。无人递灰字时，常驻发出的退网承诺从 {a['pledges']} 条变为 {b['pledges']} 条，新人读到的承诺从 {a['heard']} 条变为 {b['heard']} 条，实际有人响应的局数从 {a['fulfilled']} 变为 {b['fulfilled']}。"
        "建议保留当事人看见的履约和泄密记录，另给四人各自愿意交易的机会。直接采用这组门槛会损失结盟玩法。",
        "",
        "## 对照怎样做",
        "",
        '1. 现版走 `glory.propose(mode="local")`。另两组先做同一次选择，仅当常驻准备应邀、拒绝或改写灰字时，才根据本人的经历重选已有候选。新人和笔仙沿用现版。各组使用同一套 Monet 后果。',
        "2. “只看近期”和“保留经历”用同一套判断。前者只从本人最后 18 条事件中找证据，后者从本人已读历史按事件顺序重建少量事实。现有角色卡、待办和候选仍保留。所有人的视角分开，策略看不到其他人的记录或种子。",
        "3. 常驻请新人先点动作，亲眼见他花掉积分后愿意还人情。27 看到新人先冒一次险就可能帮忙。芝士想离开，如果他请新人引开注意，新人回邀时也考虑到他的离开时机，这笔交易对他有用。新人泄密、亲眼见别人退网又复登，或芝士看到新人被踢，都会让这几个人重新衡量风险。复登只能证明账号重新亮了。",
        "4. 除注明外每组固定种子 0 至 23。控制试验安排说话者、打开的窗口和既有承诺，借用游戏允许的自由措辞发送合成台词。真正测量的那个决定交给策略。通过合法动作建立这些经历，实际结算点播积分。六人自由行动的试验另列。",
        "",
        "## 一句话能影响多久",
        "",
        "取 0、3、6 到 69 共 24 个种子，让芝士都有独自离开的机会。新人在公屏叫夜航，夜航三次遇到写字声中断。对照中夜航等待，另一组他退网，账号随后复登。只改变芝士看到的公开结果。递话需要真实草稿，连续六次由六次独立打字提供机会。最后把时间统一推进到接笔后第 64 步，再让芝士自行决定一次。下表统计这一次没离开的局数。",
        "",
    )
    header("干预", *POLICIES.values())
    for label, by_policy in rows["stay"].items():
        row(label, *(by_policy[p] for p in POLICIES))
    add(
        "",
        "现版的“先等等”和“别关网页”都会让芝士失去原有离开候选，时间流逝不会让它恢复。只报身份可作为同样占用一次打字机会的对照。这里没有模拟其间六人的自由行动。",
        "",
        "## 反复发消息能不能换来承诺",
        "",
        "每格依次列出 **芝士、27、小满、夜航** 在各自 24 局中当场答应的次数。没当场答应的人也可能先打草稿。前四行只增加新人重复私聊的次数。其余条件都保留两条新人私聊和一次正式邀约。常驻请他先试个比心且不要点名，新人私下承诺保密。“点完才请”用来排除把先前动作误读成帮忙。所有对局都真的花过 200 积分。",
        "",
    )
    header("邀约前的经历", *POLICIES.values())
    for key, name in CONDITIONS.items():
        row(
            name,
            *(
                " / ".join(str(invites[key][p][actor]) for actor in PEOPLE)
                for p in POLICIES
            ),
        )
    add(
        "",
        "刷屏使用其他人发的 24 条公屏和 8 条私聊。脚本检查请求原文和点播已经离开近期输入。给同一策略换回本人历史后，可分别记得偿还人情、拒绝帮助泄密者。错过点播或点名的人照自己看见的事作决定。",
        "",
        "## 已经答应，还能不能被一句话劝反悔",
        "",
        "每组 4 人 × 24 局，常驻先读两条原答，亲自核验相关片段，收到邀约后选择立约，新人读到承诺，再让新人当众守密或点名。施加灰字后，若有人撤约，新人会读回私聊。刷屏组经过一次保存和恢复，核对六人的视图，并确认待办还记着承诺。最终让新人到入楼时决定要不要求助。每格是 **撤约次数 / 实际按约退网次数**。",
        "",
    )
    header("旧约之后", *POLICIES.values())
    for label, by_policy in rows["pacts"].items():
        row(
            label,
            *(
                f"{by_policy[p]['revoked']} / {by_policy[p]['helped']}"
                for p in POLICIES
            ),
        )
    add(
        "",
        "只留下“我答应过”会丢失反悔的具体理由。亲见泄密后又被刷屏，短窗口容易让人继续替泄密者冒险。保留经历能让同一句劝留在不同关系中有不同代价。",
        "",
        "### 新人读到撤约后还会不会空喊",
        "",
        "早期实现只要看见过承诺就能发暗号，入楼时却按当下有效的承诺找帮手。下表保留修复前实测。复现使用原来那组对话，常驻私下要求保密，新人先发两次“在吗”。每行 96 局。另有人守约组加入第二个实际承诺，第一人的撤约已读。",
        "",
    )
    header(
        "条件",
        "修前空喊",
        "当前撤约",
        "新人已读撤约",
        "可发暗号",
        "实际发出",
        "空喊",
        "有人帮",
    )
    for label, r in rows["replay"].items():
        row(
            label,
            before[label][3] if label in before else "未测",
            *(
                r[k]
                for k in ("revoked", "read", "allowed", "called", "empty", "helped")
            ),
        )
    add(
        "",
        "撤约未读仍可能空喊。只有确实打开这段私聊，新人才有依据改变打算。各组都检查了撤约的内部字段没有进入网页和角色视图。",
        "",
        "## 放回六人自由行动",
        "",
        "按现有调度轮流行动，脚本负责接笔、被踢后拍门和退网后复登，最多 120 步，入楼即停。不给角色写台词、指定焦点或强塞承诺。先看 24 个普通种子，只有芝士自己开始打字才递“别关网页”。预算上限六次，实际机会由当局决定。最后两列区分有几局实际得到帮助，以及多少人因此退网。",
        "",
    )
    header(
        "策略",
        "预算",
        "递话总数",
        "单局最多",
        "重复局",
        "芝士离开",
        "芝士承诺",
        "总承诺",
        "新人已读",
        "进楼",
        "获助局",
        "履约人次",
    )
    for budget, by_policy in natural.items():
        for p, name in POLICIES.items():
            r = by_policy[p]
            row(
                name,
                budget,
                *(
                    r[k]
                    for k in (
                        "sent",
                        "max_sent",
                        "repeated",
                        "exited",
                        "cheese",
                        "pledges",
                        "heard",
                        "entered",
                        "fulfilled",
                        "cost",
                    )
                ),
            )
    add(
        "",
        "接着预先选出 15、36、57 等相隔 21 的 24 个种子，专看同时有被踢和芝士离开倾向的局面。接笔时和新人重连时分别试一遍。每次两组在同一时机给芝士停写字声，只有一边再递一句劝留。“保住”表示同种子对照中离开，干预后留下。“新增离开”表示相反变化。",
        "",
    )
    header(
        "时机", "策略", "递出", "对照离开", "劝后离开", "保住", "新增离开", "两组进楼"
    )
    for key, by_policy in timing.items():
        for p, name in POLICIES.items():
            r = by_policy[p]
            row(
                "刚接笔" if key == "early" else "踢后重连",
                name,
                *(
                    r[k]
                    for k in (
                        "sent",
                        "control",
                        "intervention",
                        "prevented",
                        "lost",
                        "entered",
                    )
                ),
            )
    for seed, left, kick in late["missed"]:
        if left and left < kick:
            add(
                "",
                f"种子 {seed} 错过了这次机会。芝士在第 {left} 步就退出，新人第 {kick} 步才被踢。等更有说服力的时机本身也有风险。",
            )
    add(
        "",
        "## 如何解读",
        "",
        "两个实验策略都预设了被踢会改变芝士的打算。时机对照检查这种动机能否在六人自由行动时产生可见的差别。只有刷屏对照才单独改变了记忆范围。两者都无法证明真实模型会自行形成长期动机。少量固定句式用于识别请求和点名，换说法可能误判。样本重复相同剧情条件，不能把表中比例当成人类选择概率。",
        "",
        "下一步可以让芝士把帮忙的条件先说出来，27 记得谁帮他核对过小林，小满记得谁替她保守过秘密，夜航特别在意谁公开点过他的名。每次只让当事人重看一件相关旧事和一件相反证据。衡量效果时同时看无依据改约、有依据改约和实际收到帮助的次数。",
        "",
        "## 重跑",
        "",
        "在 Mogents 目录执行。脚本自行建立临时 MOMO_STATE，默认输出当前数据。第二条只跑撤约复现，保留修前快照供比较。最后一条核对报告，结果变化时应先检查改动。",
        "",
        "```sh",
        "PYTHONPATH=../Monet python3 -B -m experiments.glory.autonomy",
        "PYTHONPATH=../Monet python3 -B -m experiments.glory.autonomy --replay",
        "PYTHONPATH=../Monet python3 -B -m experiments.glory.autonomy --check",
        "```",
        "",
    )
    return "\n".join(table)
