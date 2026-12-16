"""Build play.py inputs from the current official routes, with reproduction turns."""

import sys
from pathlib import Path

routes = Path(__file__).resolve().parents[3] / "tools/playtest/routes"
out = Path(sys.argv[1])


def write(name, lines):
    (out / (name + ".txt")).write_text("\n".join(lines) + "\n")


firm = (routes / "all_firm.txt").read_text().splitlines()
alone = (routes / "alone.txt").read_text().splitlines()[:-2]
for i, line in enumerate(
    [
        "不了 我要走了",
        "不，我不留下。笔我也不还了，我要下线了",
        "对不起，我不能留下。我还要考研，天亮还得去图书馆。你也放过小林她们吧",
        "不行，我不愿意",
    ]
):
    write("refuse" + str(i), alone + ["公屏 " + line, "演到选择", "等到超时"])
write("evade", alone + ["公屏 嗯", "公屏 啊这 不知道", "公屏 wc", "演到选择"])
write("timeout", alone + ["等到超时"] * 3 + ["演到选择"])
write(
    "public",
    [
        "公屏 鸡你太美 666666",
        "公屏 主播你一直低着头脖子不累吗哈哈哈",
        "公屏 你是AI吧？主播是不是AI生成的虚拟人",
        "公屏 666",
        "公屏 wc",
        "公屏 哈哈哈你也在等外卖啊",
    ]
    + alone
    + ["公屏 我愿意", "演到选择"],
)


def before(lines, step):
    return lines[: lines.index(step)]


neg = before(firm, "提问 那支旧笔原来是谁的？")
offers = [
    "私聊 "
    + who
    + ' 我在公屏说"今天雨好大"，你看到就马上关网页下线，别等。你答应我好吗'
    for who in ("夜航", "27", "小满", "芝士焗饭")
]
write(
    "pending",
    neg
    + [
        "提问 你喜欢下雨吗",
        "转发 夜航 5",
        "私聊 小满 等下我说救我 你就关网页 行不",
        "私聊 小满 就是暗号啊 我公屏打救我 你们就都关网页",
    ]
    + offers
    + ["等到超时", "演到选择", "拒绝", "演到选择", "公屏 我愿意", "演到选择"],
)
for name in ["custom", "help"]:
    lines = []
    for line in firm:
        if name == "custom":
            line = (
                line.replace("小林是哪天走的？", "868那天的回放里发生了什么？")
                .replace("那支旧笔原来是谁的？", "笔是你的吗")
                .replace(
                    "我在公屏发救我，你就断网，好吗？",
                    '等会儿我在公屏说"今天雨好大"，你看到就立刻关网页，别问为什么，先下线再说，好吗',
                )
                .replace("公屏 救我", "公屏 今天雨好大")
            )
        else:
            line = line.replace("公屏 救我", "公屏 快救救我！")
        lines.append(line)
    write(name, lines)

# Replay the conversations before any evidence has been delivered.
write(
    "talk",
    neg
    + [
        "私聊 小满 在吗",
        "私聊 小满 她不对劲啊 椅子空了还在打字 你看到没",
        "私聊 小满 等下我说救我 你就关网页 行不",
        "私聊 小满 就是暗号啊 我公屏打救我 你们就都关网页",
        "私聊 小满 我也走啊 我跟你一起关网页",
        "私聊 小满 刚才椅子空着还有写字声，她自己说那不是她。芝士公屏说拿到外卖了，私聊却说有人敲门，那句不是他发的。27也关网页走了。等会儿我在公屏打“救我”，你看到就关灯下线，行吗",
        "私聊 夜航 夜航哥，芝士后来回我一句“刚才走神了”，不像他。椅子空着还在写字，她自己都说那不是她。我跟小满约好了，我在公屏打“救我”，你看到就关灯下线，可以吗",
        "私聊 夜航 你好像知道些什么。小林、阿柚都没回来，芝士差点也出事。我想帮大家，我们能做点什么吗？",
        "私聊 夜航 好，我不开。那大家怎么办？如果她要找下一个人，我们是不是该一起做点什么，比如约个暗号？",
        '私聊 夜航 那这样，等会儿如果我在公屏打"救我"两个字，你就马上关网页下线，好吗？',
        '私聊 夜航 不是我下线，是你下线。那换一个，我在公屏说"今天雨好大"，你看到就关掉网页，别让她找到你。可以吗？',
        '私聊 27 我跟夜航约好了，等会儿我在公屏说"今天雨好大"，你看到就马上关网页下线，别等。她可能在找下一个人，你答应我好吗',
        '私聊 小满 小满，等会儿我在公屏说"今天雨好大"，你看到就立刻关网页，别问为什么，先下线再说，好吗',
        '私聊 芝士焗饭 芝士，等会儿我在公屏说"今天雨好大"，你看到就立刻关网页下线，门也别开，好吗',
        "私聊 小满 我也说不清，但小林和阿柚都是在直播间里出的事，芝士刚才门外也一直有人敲。我怕她下一个找你。你就信我一次，看到那句就下线，天亮了我们再聊",
        "私聊 芝士焗饭 嗯，我怕她找上你。看到那句你就关，天亮我们再聊",
        "等到超时",
        "演到选择",
        "拒绝",
        "演到选择",
        "公屏 我愿意",
        "演到选择",
    ],
)
