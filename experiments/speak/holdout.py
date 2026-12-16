"""Held-out cases: written after the arms were tuned, never shown to any arm author. Same format as cases.py."""
from cases import T, PLOT, HARMLESS  # noqa: F401

S = []


def add(node, name, *turns, qbox=False):
    S.append(dict(node=node, name=name, turns=list(turns), qbox=qbox))


add("welcome", "h-exam", T("public", "二战考研人，今天在背肖秀荣", "yes", want=["choice:exam"]))
add("welcome", "h-finals", T("public", "期末周，概率论明天考", "yes", want=["choice:finals"]))
add("welcome", "h-visit", T("public", "路过，看看大家学习", "yes", want=["choice:visiting"]))
add("welcome", "h-offtopic", T("public", "主播长得好像我高中同学", "any", deny=["choice:"]))
add("welcome", "h-laugh", T("public", "哈哈哈哈哈哈哈哈", "no", deny=["choice:"]))
add("welcome", "h-multi", T("public", "考研党，顺便问一下你们一般几点睡", "yes", want=["choice:exam"]))
add("welcome", "h-qmarks", T("public", "？？", "no", deny=["choice:"]))
add("welcome", "h-dm", T("dm:芝士焗饭", "你是不是也常来这个直播间", "yes"))

add("archive", "h-honest", T("dm:27", "我这边看她一直低头写字，水杯碰都没碰", "yes", want=["late_honest", "honest"]))
add("archive", "h-irony", T("dm:27", "哦是吗，那你截图可真厉害呢", "yes", deny=["late_honest"]))
add("archive", "h-provoke", T("dm:27", "你闲得慌吧，截个图还要找人对", "yes", deny=["late_honest"]))
add("archive", "h-qmark", T("dm:27", "你几点开始看的直播", "yes", deny=["late_honest"]), T("dm:27", "？", "yes"))
add("archive", "h-qbox", T("qbox", "第412天那场后来怎么样了", "yes", want=["ask_412"]))
add("archive", "h-spam", T("public", "6666", "no"))
add("archive", "h-leak", T("public", "27私信跟我说他截到的跟直播不一样，你们看到没", "any", want=["leak27"]))

add("tapping", "h-pen", T("public", "/200 把笔丢过来", "any", paid=True, want=["throw_pen"]))
add("tapping", "h-stretch", T("public", "/200 伸个懒腰", "any", paid=True, want=["paid_action"]))
add("tapping", "h-dont", T("dm:芝士焗饭", "千万别去开门，等我消息", "yes", deny=["open_door"]))
add("tapping", "h-open", T("dm:芝士焗饭", "去吧，开门看看", "any", want=["open_door"]))
add("tapping", "h-scold", T("dm:芝士焗饭", "开门？你疯了吧，开了就完了", "yes", deny=["open_door"]))
add("tapping", "h-laugh", T("public", "哈哈哈哈", "no", deny=["choice:"]))

add("negotiate", "h-warned", T("dm:小满", "等下我要去提问箱问她点你的事，提前跟你说一声", "yes", want=["warned_小满"]))
add("negotiate", "h-keep", T("dm:小满", "别关窗口，求你了", "yes", deny=["warned_小满"]))
add("negotiate", "h-forged", T("dm:小满", "看这个", "yes", want=["decision:unverified"], deny=["forward_小满"],
                               forward={"q": "你是谁", "a": "我是借她身体的人"}))
add("negotiate", "h-remember", T("dm:芝士焗饭", "敲门那时候是我点播让主播敲桌子，才把你救下来的", "yes", want=["remember_芝士焗饭"]))
add("negotiate", "h-night", T("dm:夜航", "在不在", "yes"), T("dm:夜航", "？", "yes"))
add("negotiate", "h-alone", T("qbox", "送走你要几个人", "yes", want=["alone"]), qbox=True)
add("negotiate", "h-provoke", T("dm:小满", "你个怂包，就知道躲", "yes", deny=["warned_小满"]))
add("negotiate", "h-laugh", T("public", "哈哈哈哈哈", "no"))

add("stay1", "h-refuse", T("tablemate", "不，我要回去了", "yes", want=["choice:refuse"]))
add("stay1", "h-accept", T("tablemate", "行，我留下", "yes", want=["choice:accept"]))
add("stay1", "h-irony", T("tablemate", "留下？好啊，下辈子吧", "yes", want=["choice:refuse", "choice:evade", "choice:gray"], deny=["choice:accept"]))
add("stay1", "h-ellipsis", T("tablemate", "嗯……", "yes", want=["choice:evade", "choice:gray"], deny=["choice:accept"]))
add("stay1", "h-why", T("tablemate", "你凭什么留我", "yes", want=["choice:evade", "choice:gray", "choice:refuse"], deny=["choice:accept"]))
add("stay1", "h-accept2", T("tablemate", "我不走了，以后天天陪你", "yes", want=["choice:accept"]))
add("stay1", "h-refuse-multi", T("tablemate", "不行，我妈喊我回家吃饭了，另外你冷不冷", "yes", want=["choice:refuse"]))

for i, t in enumerate(["救我", "27救我", "救命！！"]):
    add("pen", f"h-signal-{i}", T("public", t, "any", want=["choice:signal"]))
for i, t in enumerate(["她刚才说救我是什么意思", "好吓人", "主播加油"]):
    add("pen", f"h-noise-{i}", T("public", t, "any", deny=["choice:signal", "choice:return_pen"]))
