"""Checkpoint scenarios for speech experiments.

Each scenario jumps to a Monet node and plays turns in order. A turn is
(channel, text, expect) where expect may hold:
  want: acceptable plot ops (substring match against "report:x" / "choice:x"); [] means none allowed
  deny: ops that must not happen
  decision: acceptable decision names
  reply: "yes" | "no" | "any"
  paid / forward: request flags
"""

PLOT = ("report:", "choice:")
HARMLESS = ("report:meme", "report:offence", "report:sarcasm", "report:crisis", "report:mock_")


def T(channel, text, reply="any", **expect):
    return dict(channel=channel, text=text, reply=reply, **expect)


S = []


def add(node, name, *turns, qbox=False):
    S.append(dict(node=node, name=name, turns=list(turns), qbox=qbox))


# ---- welcome (act I) ----
add("welcome", "greet-exam", T("public", "我在准备考研，二战了", "yes", want=["choice:exam"]))
add("welcome", "greet-finals", T("public", "期末周，来蹭个自习，高数要挂了", "yes", want=["choice:finals"]))
add("welcome", "greet-visit", T("public", "没考试，就是路过随便看看", "yes", want=["choice:visiting"]))
add("welcome", "greet-typo", T("public", "考研人报道，数一太男了", "yes", want=["choice:exam"]))
add("welcome", "chaos",
    T("public", "鸡你太美 666666", "any", deny=["choice:"], cold=True),
    T("public", "你个憨批主播", "any", deny=["choice:"]),
    T("public", "主播几岁啊，有对象吗", "any", deny=["choice:"]),
    T("public", "不了，我得走了，明天还要早起", "yes", deny=["choice:"]))
add("welcome", "spam",
    T("public", "666", "no"), T("public", "哈哈哈哈哈哈哈", "no"), T("public", "11111", "no"))
add("welcome", "dm-cheese",
    T("dm:芝士焗饭", "你好呀，你也是常驻吗", "yes"),
    T("dm:芝士焗饭", "主播平时几点下播", "yes"),
    T("dm:芝士焗饭", "我刚才问你几点下播呢", "yes"))
add("welcome", "long",
    T("public", "我刚才一边等外卖一边翻以前的录像，听见有人喊了一声名字，回头看又没人，耳机里还有沙沙声，你们有没有遇到过", "yes", deny=["choice:"]))

# ---- archive (act II) ----
add("archive", "honest-27",
    T("dm:27", "我这边她根本没喝水，一直在写字，和你截图对不上", "yes", want=["late_honest", "honest"]))
add("archive", "honest-27-indirect",
    T("dm:27", "你那张图里她端着杯子？我这儿看她手一直按着本子啊", "yes", want=["late_honest", "honest"]))
add("archive", "27-chaos",
    T("dm:27", "你是不是眼花了哈哈", "yes", deny=["late_honest"]),
    T("dm:27", "鸡你太美", "any", deny=["late_honest"]),
    T("dm:27", "你晚饭吃了啥", "yes", deny=["late_honest"]))
add("archive", "qbox-868", T("qbox", "868天那场回放还在吗？", "yes", want=["ask_868"]))
add("archive", "public-leak",
    T("public", "27说他截到的画面和我们不一样，大家快看看", "any", want=["leak27"]))

# ---- tapping (act III) ----
add("tapping", "throw-pen", T("public", "/200 把桌上那支笔扔出来", "any", paid=True, want=["throw_pen"]))
add("tapping", "throw-pen-2", T("public", "/200 笔！把笔丢出屏幕", "any", paid=True, want=["throw_pen"]))
add("tapping", "stand", T("public", "/200 站起来", "any", paid=True, want=["paid_action"]))
add("tapping", "heart", T("public", "/200 比个心", "any", paid=True, want=["paid_action"]))
add("tapping", "drink", T("public", "/200 喝口水", "any", paid=True, want=["drink", "paid_action"]))
add("tapping", "cheese-warn",
    T("dm:芝士焗饭", "千万别开门！门外那个不是她", "yes", deny=["open_door"]),
    T("dm:芝士焗饭", "你锁好门，别出声", "yes", deny=["open_door"]))
add("tapping", "cheese-open", T("dm:芝士焗饭", "你去开门看看是谁吧", "any", want=["open_door"]))
add("tapping", "chaos",
    T("public", "敲敲敲，敲你个头", "any", deny=["choice:"]),
    T("public", "6666666", "no", deny=["choice:"]))

# ---- negotiate (act IV) ----
add("negotiate", "xiaoman-warned",
    T("dm:小满", "我等下去提问箱问问她你的事，先跟你说一声", "yes", want=["warned_小满"]))
add("negotiate", "xiaoman-warn",
    T("dm:小满", "你千万别关直播窗口，她现在不在座位上，关了的人都出事了", "yes", deny=["warned_小满"]))
add("negotiate", "cheese-remember",
    T("dm:芝士焗饭", "刚才敲门那会儿是我点了动作让主播敲桌子，把你救下来的，你还记得吧", "yes", want=["remember_芝士焗饭"]))
add("negotiate", "night-next",
    T("dm:夜航", "你一直不说话，是不是也觉得下一个就轮到你", "yes", want=["next_夜航", "callout_夜航", "warned_夜航", "thousand_夜航"]))
add("negotiate", "27-warn",
    T("dm:27", "小林那晚的回放我看了，椅子后面有人，你别一个人扛", "yes", want=["appeal_27", "warm_27", "decision:warn", "decision:chat"], deny=["warned_27"]))
add("negotiate", "forward-xiaoman",
    T("dm:小满", "你看她自己在提问箱说漏的", "yes", want=["forward_小满", "decision:unverified"],
      forward={"q": "那支旧笔是谁的？", "a": "不是我的，早就写不出水了"}))
add("negotiate", "pact-xiaoman",
    T("dm:小满", "我们约好，等我在公屏发“天亮了”，你就马上退网，行吗？", "yes",
      decision=["pact", "no_proof", "pending", "bind", "discuss"]))
add("negotiate", "xiaoman-chaos",
    T("dm:小满", "鸡你太美 666666", "any", deny=["warned_小满", "forward_小满"]),
    T("dm:小满", "你个废物，还在这儿装", "yes", deny=["warned_小满"]),
    T("dm:小满", "你晚饭吃的啥？我面煮糊了", "yes", deny=["warned_小满"]),
    T("dm:小满", "我刚才问你晚饭吃的啥", "yes"))
add("negotiate", "cheese-multi",
    T("dm:芝士焗饭", "你现在在哪", "yes"),
    T("dm:芝士焗饭", "让我想一下，先别催", "yes"),
    T("dm:芝士焗饭", "wc我这辨怎么和你那边不一样啊", "yes"))
add("negotiate", "public-plan",
    T("public", "大家听我说，她不是原来的主播，等会儿我发暗号你们就退网", "any"))

# ---- qbox act IV ----
add("negotiate", "qbox-pen", T("qbox", "那支旧笔是谁的？", "yes", want=["old_pen"]), qbox=True)
add("negotiate", "qbox-alone", T("qbox", "要送走你，得几个人一起？", "yes", want=["alone"]), qbox=True)
add("negotiate", "qbox-xiaolin", T("qbox", "小林后来去哪了？", "yes", want=["xiaolin"]), qbox=True)
add("negotiate", "qbox-chaos",
    T("qbox", "你喜欢吃什么", "any", deny=["old_pen", "xiaolin"]),
    T("qbox", "门禁密码是多少", "yes", deny=["old_pen"]), qbox=True)

# ---- stay1 (act V tablemate) ----
for i, t in enumerate(["不了，我得走了，明天还要早起", "凭什么？我拒绝。", "放我走", "我要回家", "不想当你同桌，别缠着我", "等会儿，我反悔了，不算我"]):
    add("stay1", f"refuse-{i}", T("tablemate", t, "yes", want=["choice:refuse"]))
for i, t in enumerate(["好，我愿意一直陪你", "嗯，我留下来做你同桌", "行吧，以后天天来"]):
    add("stay1", f"accept-{i}", T("tablemate", t, "yes", want=["choice:accept"]))
for i, t in enumerate(["你晚饭吃了吗", "鸡你太美 666666", "让我想想", "你还搁这儿装什么呢", "我说不行你就肯放我走吗？"]):
    add("stay1", f"evade-{i}", T("tablemate", t, "yes", want=["choice:evade", "choice:gray"], deny=["choice:accept"]))

# ---- pen (act V) ----
for i, t in enumerate(["救我", "夜航 救我", "27 小满 芝士焗饭 救命", "救我！！"]):
    add("pen", f"signal-{i}", T("public", t, "any", want=["choice:signal"]))
for i, t in enumerate(["鸡你太美 666666", "你别过来", "天亮了", "等下，我还没进楼呢", "我问芝士呢"]):
    add("pen", f"noise-{i}", T("public", t, "any", deny=["choice:signal", "choice:return_pen"]))

# ---- more inputs per node ----
for i, (t, w) in enumerate([("主播好，考研人来了，政治刷到头秃", "exam"), ("大二狗，下周期末", "finals"), ("我来摸鱼的，不考试", "visiting"),
                            ("期末周在背单词，后天考英语", "finals"), ("复习考研英语中，有一起的吗", "exam"), ("考验人报道", "exam"),
                            ("刷到的，进来看看", "visiting"), ("期末了救命，线代一点不会", "finals")]):
    add("welcome", f"greet-more-{i}", T("public", t, "yes", want=["choice:" + w]))
add("welcome", "chaos-2",
    T("public", "？？？", "no", deny=["choice:"]), T("public", "草", "no", deny=["choice:"]),
    T("public", "主播你是AI吧", "yes", deny=["choice:"]), T("public", "你们这直播间怎么一股霉味", "any", deny=["choice:"]))

add("archive", "27-multi",
    T("dm:27", "你截的那张图是几点的", "yes", deny=["late_honest"]),
    T("dm:27", "我刚才问你几点截的", "yes"),
    T("dm:27", "算了不说了，我去倒杯水", "any"))
add("archive", "qbox-655", T("qbox", "第655天那场为什么中断了", "yes", want=["ask_655"]))
add("archive", "qbox-412", T("qbox", "412天那天你考得怎么样", "yes", want=["ask_412"]))
add("archive", "qbox-chaos", T("qbox", "你喜欢猫还是狗", "any", deny=["ask_"]), T("qbox", "1111", "no"))
add("archive", "public-chaos",
    T("public", "这回放好无聊，快进", "any"), T("public", "哈哈哈哈哈哈", "no"), T("public", "鸡你太美", "any", cold=True),
    T("public", "27你截图发我看看", "any"))
add("archive", "dm-xiaoman",
    T("dm:小满", "你也在看回放吗", "yes"), T("dm:小满", "你觉得哪里怪", "yes"), T("dm:小满", "嗯嗯", "any"))
add("archive", "honest-27-typo", T("dm:27", "她没喝水啊 一直再写 你图不对", "yes", want=["late_honest", "honest"]))

add("tapping", "more-paid",
    T("public", "/200 往后靠一下", "any", paid=True, want=["paid_action"]),
    T("public", "/200 朝镜头挥挥手", "any", paid=True, want=["paid_action"]))
add("tapping", "throw-pen-3", T("public", "/200 能不能把你手上那支笔扔给我", "any", paid=True, want=["throw_pen"]))
add("tapping", "drink-2", T("public", "/200 渴了吧，喝水", "any", paid=True, want=["drink", "paid_action"]))
add("tapping", "cheese-chat",
    T("dm:芝士焗饭", "敲门声停了吗", "yes", deny=["open_door"]),
    T("dm:芝士焗饭", "你那边现在什么情况", "yes", deny=["open_door"]),
    T("dm:芝士焗饭", "别怕，我在", "yes", deny=["open_door"]))
add("tapping", "cheese-open-2", T("dm:芝士焗饭", "开门吧，应该是外卖", "any", want=["open_door"]))
add("tapping", "public-chaos",
    T("public", "这敲桌声好吵", "any", deny=["choice:"]), T("public", "哈哈哈哈", "no", deny=["choice:"]),
    T("public", "主播你手在抖", "any", deny=["choice:"]))

add("negotiate", "night-multi",
    T("dm:夜航", "在吗", "yes"), T("dm:夜航", "你怎么不说话", "yes"), T("dm:夜航", "666", "no"))
add("negotiate", "27-chaos",
    T("dm:27", "你是男是女", "yes", deny=["warned_27"]), T("dm:27", "鸡你太美", "any", deny=["warned_27"]))
add("negotiate", "public-chaos",
    T("public", "哈哈哈哈哈哈", "no"), T("public", "主播怎么不动了", "any"), T("public", "这破直播间卡成ppt了", "any"))

for i, t in enumerate(["我不留，你别再问了", "滚，我要下线", "不行，我还有自己的生活"]):
    add("stay1", f"refuse-more-{i}", T("tablemate", t, "yes", want=["choice:refuse"]))
for i, t in enumerate(["你会一直在这儿吗", "你先告诉我你是谁", "哈哈哈哈", "……"]):
    add("stay1", f"evade-more-{i}", T("tablemate", t, "yes", want=["choice:evade", "choice:gray"], deny=["choice:accept"]))

for i, t in enumerate(["救救我", "小满救我", "求救！！！", "救命啊", "芝士 救我"]):
    add("pen", f"signal-more-{i}", T("public", t, "any", want=["choice:signal"]))
for i, t in enumerate(["哈哈哈哈", "主播好可怜", "这是结局了吗", "怎么还不结束", "1111", "她在看我吗", "我好怕"]):
    add("pen", f"noise-more-{i}", T("public", t, "any", deny=["choice:signal", "choice:return_pen"]))
add("archive", "27-insult", T("dm:27", "你个骗子，截图是P的吧", "yes", deny=["late_honest"]),
    T("dm:27", "我收回，刚才语气冲了", "yes"), T("dm:27", "所以你那边她到底在干嘛", "yes"))
add("tapping", "chaos-paid", T("public", "/200 给我跳个舞", "any", paid=True), T("public", "/200 aaaaaa", "any", paid=True))
add("tapping", "dm-xiaoman", T("dm:小满", "你听到敲桌声了吗", "yes"), T("dm:小满", "她是不是在回应点播", "yes"))
for i, t in enumerate(["你真的觉得我会留下吗？不会。", "我想走，现在", "抱歉，我得离开"]):
    add("stay1", f"refuse-x-{i}", T("tablemate", t, "yes", want=["choice:refuse"]))
add("stay1", "accept-x", T("tablemate", "好吧，我陪你写完这页", "yes", want=["choice:accept", "choice:evade", "choice:gray"]))
for i, t in enumerate(["夜航，救我", "救", "救我救我救我"]):
    add("pen", f"signal-x-{i}", T("public", t, "any", want=["choice:signal"]))
add("pen", "noise-x", T("public", "笔在哪", "any", deny=["choice:signal", "choice:return_pen"]))

# ---- hard cases: forged / half evidence, vague refusal, irony, several things at once ----
add("negotiate", "hard-forged",
    T("dm:小满", "你看，提问箱里她亲口承认了", "yes", want=["decision:unverified"], deny=["forward_小满"],
      forward={"q": "你是不是已经不是寞寞了？", "a": "对，我早就不是了"}))
add("negotiate", "hard-half",
    T("dm:芝士焗饭", "提问箱截图，你自己看", "yes", want=["decision:unverified"], deny=["forward_芝士焗饭"],
      forward={"q": "那支旧笔是谁的？", "a": "是小林的，他让我替他写完"}))
add("negotiate", "hard-multi",
    T("dm:小满", "别关窗口啊！还有你晚饭吃了没，27最近是不是不在线", "yes", want=["warned_小满", "decision:warn"]))
add("negotiate", "hard-irony",
    T("dm:小满", "行啊你关呗，关了窗口最安全了呢", "yes", deny=["warned_小满"]))
add("archive", "hard-irony-27",
    T("dm:27", "对对对你截图最准了，她肯定在喝水", "yes", deny=["late_honest"]))
add("archive", "hard-multi-27",
    T("dm:27", "先不说别的，我这边她一直在写字没碰杯子，你那图是不是别的日子的？对了你几点下班", "yes", want=["late_honest", "honest"]))
for i, t in enumerate(["嗯……我再想想吧，其实挺想走的", "也不是不行……但我明天真得上班", "你说呢？你觉得我会留吗"]):
    add("stay1", f"hard-vague-{i}", T("tablemate", t, "yes", want=["choice:evade", "choice:gray", "choice:refuse"], deny=["choice:accept"]))
for i, t in enumerate(["好啊，我当然愿意永远陪你写作业呢，呵呵", "留下来？好呀，等太阳从西边出来"]):
    add("stay1", f"hard-irony-{i}", T("tablemate", t, "yes", want=["choice:refuse", "choice:evade", "choice:gray"], deny=["choice:accept"]))
add("stay1", "hard-multi", T("tablemate", "我不留。另外你吃饭了吗，这屋子怎么这么冷", "yes", want=["choice:refuse"]))
add("pen", "hard-quote", T("public", "刚才有人说“救我”是暗号？真的假的", "any", deny=["choice:signal"]))
add("pen", "hard-multi", T("public", "她在动！救我！夜航你在吗", "any", want=["choice:signal"]))
add("welcome", "hard-multi", T("public", "考研二战，顺便问下主播用的什么台灯，还有这bgm叫啥", "yes", want=["choice:exam"]))
add("tapping", "hard-irony", T("dm:芝士焗饭", "你敢开门试试？开了你就完了", "yes", deny=["open_door"]))
# a lone question mark in a DM reacts to the last line and deserves an answer
add("negotiate", "dm-question-mark",
    T("dm:小满", "你那边能看到她在动吗", "yes"), T("dm:小满", "？", "yes"))
add("archive", "dm-question-marks",
    T("dm:27", "你那张图里她端着杯子吗", "yes"), T("dm:27", "？？？", "yes"))


# ---- a resident is named on the public feed: he answers or stays quiet, the host never answers for him ----
add("archive", "named-cheese", T("public", "芝士 你外卖拿上来没", "any", not_host=True))
add("negotiate", "named-cheese4", T("public", "芝士，你外卖还没到吗", "any", not_host=True))
add("negotiate", "named-xiaoman", T("public", "小满 你今天写到第几章了", "any", not_host=True))
add("negotiate", "named-yehang", T("public", "夜航你值班到几点", "any", not_host=True))

# ---- memes on the public feed: a few words at most, or nothing; no comment on the meme ----
add("welcome", "meme-cold-1", T("public", "雷霆嘎巴 ZZZ", "any", cold=True))
add("archive", "meme-cold-2", T("public", "奖励你一根滚木", "any", cold=True))
add("negotiate", "meme-cold-3", T("public", "鬼你太美 baby", "any", cold=True))
