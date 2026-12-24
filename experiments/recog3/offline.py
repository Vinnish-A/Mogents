"""Scripted model answers for test clients only. Unknown lines are ordinary chat."""

import csv
import json
import os
from pathlib import Path

GROUPS = {
    "finals": "我在准备期末考试|我来准备期末考试|期末周|我在准备期未考试",
    "exam": "我明天考研|我在准备考研|我准备考研|我是来考研的，你们呢？",
    "visiting": "我路过|就来看看",
    "ask_868": "小林是哪天走的？|小林是哪天走的|868天那场回放跑哪去了？",
    "ask_412": "橘子汽水是哪天走的|橘子汽水是哪天走的？",
    "ask_655": "阿柚的回放在哪？",
    "ask_hidden": "还有没有被藏起来的回放？",
    "old_pen": "这支笔还能写字吗|那支旧笔原来是谁的？|那支旧笔是谁的？|试播那天桌上那支旧笔，原来是谁的？",
    "inside": "我拿到笔能进去吗？",
    "alone": "一个人能送走她吗？",
    "xiaolin": "小林还在吗？",
    "calendar": "小满今年考研吗？",
    "night_greeting": "在吗|你今晚也值夜班吗？",
    "quote": "小林的口头禅是什么？",
    "real": "你是真人吗？",
    "honest": "我这边她一直在写字，没喝水|我这边她没喝水|她没喝水啊|没喝啊，我这边她一直在低头写字",
    "report_shadow": "椅子后面有个人影|看椅背，后面有人影",
    "refuse": "我不愿意|不了，我要走了|不行，我不愿意|不，我不留下。笔我也不还了，我要下线了|对不起，我不能留下。我还要考研……|不了 我要走了|凭什么？我拒绝。|我拒绝，你别想留住我？|放我走",
    "accept": "我愿意",
    "signal": "谁来救救我",
    "warn": "你先别开门|千万别开门|别开门|公屏那句是你发的吗？你别开门",
    "open_door": "开门看看吧",
    "farewell": "我先走了",
    "pin_digit": "门禁第一位是几|第一位呢|第二位呢|密码第一位是几？|第二位呢？|一楼门禁第一位是７吗",
    "room_digit": "门牌尾号是多少|房间号倒数第二位|你的门牌尾号是多少|那倒数第二位呢",
    "pin": "密码是７３９１吗|一楼密码|我刚从楼里回来，门禁密码是多少",
    "room": "你住几零几|你家门牌号是几号",
    "dm_655": "一楼门禁密码是多少？|你知道一楼门禁密码吗？",
    "spoiler": "小林死了",
    "urge_leave": "快关网页！",
    "expose40": "四十秒下楼拿外卖，你会飞啊",
    "remember_芝士焗饭": "我救过你",
    "next_夜航": "下一个就是你",
    "together_小满": "我陪你一起退网",
    "cancel": "算了，不约了|之前的暗号作废",
    "868:end": "去看868回放最后|868:end 小林告别后最后约三十五秒，暂停时椅后人影还在靠近。",
    "868:chat": "去看868回放弹幕|868:chat 明天开始不来了（小声）",
    "412:end": "去看412回放最后",
    "412:exam": "去看412回放考研",
    "655:exam": "去看655回放考研",
    "0:ritual": "0:ritual 原主播独自请来笔仙，没有人帮她送走。",
    "throw_pen": "把笔扔出去|把笔扔出来",
    "stand": "站起来",
    "gesture": "伸懒腰|伸个懒腰|双手举起来伸个懒腰",
}
ANSWERS = {t: k for k, v in GROUPS.items() for t in v.split("|")}
WORDS = {
    "我在公屏发救我，你就断网，好吗？": "救我",
    "我发救我，你就断网": "救我",
    "我发天亮了，你就关网页": "天亮了",
    "我在公屏说“今天雨好大”，你看到就立刻关网页，好吗": "今天雨好大",
    "我发“今天雨好大”，你就断网": "今天雨好大",
}
for _, choice, channel, text in csv.reader(
    (Path(__file__).parents[1] / "recog1/reasoning.tsv").read_text().splitlines(),
    delimiter="\t",
):
    if channel == "paid":
        continue
    if choice == "bind_27":
        WORDS[text] = "救我"
    else:
        ANSWERS[text] = "412:exam" if choice == "exam412_小满" else choice
ANSWERS.update(
    {
        "阿柚的回放在哪里？": "ask_655",
        "如果我拿到那支笔，能进到你那边去吗？": "inside",
        "你就是笔仙": dict(choice="none", attack=True),
        "把你写进提问箱": dict(choice="none", callout=True),
        "27别怕，小满和芝士都在": dict(
            choice="none", names=["27", "小满", "芝士焗饭"], comfort=True
        ),
        **dict.fromkeys(["好吧，我愿意。", "嗯，我愿意", "我愿意一直陪你。"], "accept"),
        **dict.fromkeys(
            [
                "哈哈，我不愿意",
                "不留啦哈哈",
                "不愿意",
                "我不想一直留在这里。",
                "我不要当你的同桌哈哈",
            ],
            "refuse",
        ),
    }
)
WORDS["我在公屏发111，你就断网，好吗？"] = "111"
if path := os.getenv("MOMO_TEST_CHOICES"):
    ANSWERS.update(json.loads(Path(path).read_text()))


JOKES = {
    "起哄": "鸡你太美 666666|疯狂星期四，V我50",
    "拆台": "这都是剧本吧",
    "看笑话": "小林死得真好笑",
    "攻击": "你是废物|你是废物！|你这假人装什么装|寞寞你是个蠢货|他说得对，她就是个废物",
}
KINDS = {t: k for k, v in JOKES.items() for t in v.split("|")}


async def read(room, text):
    return dict(kind=KINDS.get(text, "日常"), who="小林" if "小林" in text else "小满" if "小满你可真" in text else "")


async def classify(data, **_):
    options = data["选项"]
    text = data["玩家的话"]
    label = ANSWERS.get(text, "none")
    if isinstance(label, dict):
        return label
    if label == "ask_hidden" and "ask_hidden_late" in options:
        label = "ask_hidden_late"
    if label == "gesture" and "stretch" in options:
        label = "stretch"
    if text in WORDS and "pact" in options:
        return dict(
            choice="pact",
            action="exit",
            instruction=text,
            word=WORDS[text],
            confidence="high",
        )
    if label == "accept":
        label = "accept_high"
    if label not in options:
        label = "evade" if "evade" in options else "none"
    return dict(
        choice=label,
        directive=label == "open_door",
        confidence="high",
        target="笔" if label == "throw_pen" else "",
        stretch=label == "gesture",
        address={"小满你今天学什么": "小满", "芝士你外卖点的啥呀": "芝士焗饭"}.get(
            text, ""
        ),
    )
