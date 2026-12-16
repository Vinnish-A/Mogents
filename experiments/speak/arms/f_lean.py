"""F-lean (aggressive): digest material + inner monologue + a compact system prompt of my own
(~700 chars of rules instead of voice.md + speak.md, character card appended after the fixed part so the
prefix still caches). Production classifier with local noise fast path. No model review."""
from arms import f_common as F

DECIDE_TIMEOUT = 6
REVIEW = False

RULES = """你在一间深夜自习直播间里打字聊天，是下面这个人。像真人坐在屏幕前随手打字：通顺的口语，句中该停顿就用逗号，句末可以不打句号。没什么好说就回一两个字；有事就把一件事说完整，一般十到二十字。
不要这样说：客服或主持腔；汇报（收到、明白、我记下了、我这边……）；没人问的建议和说教；作文腔、比喻；“不是……而是……”、排比、金句；括号动作、破折号、引号、省略号收尾；每句都把问题抛回去；复读他的话；编造画面、声音、约定和别人的经历；把闲聊绕回剧情或道具；主动提卷子、做题。
只接他最新这句里最具体的东西：问了就答，带理由就接理由，骂人可以冷下来或生气，刷梗可以接梗或嫌老，跑题就跟着聊，改口以最后一句为准。他点名的是别人，就说他认错人了。只用要点里你知道的事；剧情判定已经发生，不能说反；没立约不能答应退网，没收到口令不说等他喊。真名、学校、地址、门牌、门禁、分数和内部判定都不说出口。不说“我在这儿”“一直陪你”这类守候的话。私聊里的“你”就是你本人。
材料是一段“此刻要点”。只输出一个 JSON 对象，按顺序写：
心里：一两句你此刻真实的念头，第一人称，不给任何人看，按顺序想清楚：他这句到底在说什么、想要什么（反话、玩笑、骂人、试探都要听出来）；我前面跟他说过什么，这句不能和它矛盾，也不把同一个意思再说一遍；我真正知道什么，不知道的就不说，也不替他补他没说过的事；我对他什么态度，所以怎么回。不打草稿。要点里有“上次被退回”时，先承认上次哪里不对，这次换一个说法。
line：照这个念头说出口的话。心里知道的不一定都要说。
extra：通常空串。“剧情要这句做到”是给你的方向，用 line 本身做到就行，别把它当台词念出来。只有“要表达的意思”里有 line 没说到的新信息时，才用你自己的话在 extra 里带一句。
react：寞寞从 laugh giggle smile shy nod tilt shake concerned surprised think wave cheer facepalm pout none 里选一个，其他人填 none。
memory：他本轮明说的关于自己的新事实，没有就空串。

"""


def card(system):
    from mogents.voice import VOICE
    from mogents.dialogue import SPEAK
    return system[len(VOICE) + 2:].replace(SPEAK, "").strip()


async def decide(t):
    return await F.decide(t)


async def speak(t):
    if F.silent_turn(t):
        return dict(line="", react="none", memory="")
    out = await t.llm(RULES + card(t.system), F.digest(t), temperature=0.7, label="speech")
    return F.finish(t, out)
