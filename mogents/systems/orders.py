"""Paid descriptions whose live-camera version differs from a catalogue plan."""

import re


LABELS = {"sip": "喝口热可可", "song": "一首歌", "stretch": "伸个懒腰", "finger_heart": "比心",
          "cat_wand": "逗猫棒", "turn": "回头看一眼", "look": "看镜头3秒"}
MENU = {
    "sip": ("sip", "drink", "杯子"),
    "song": ("read_monitor", "speak", ""),
    "stretch": ("stretch", "gesture", ""),
    "finger_heart": ("finger_heart", "gesture", ""),
    "cat_wand": ("cat_wand", "gesture", ""),
    "turn": ("perk_turn", "face", ""),
    "look": ("perk_look", "face", ""),
}
ORDERS = [
    (r"飞踢|飞踹|踹(?:我|镜头|屏幕)", "penguin_flying_kick_live", "stand", ""),
    (r"咕+嘎+|咕咕嘎", "penguin_gugugaga_live", "stand", ""),
    (r"继续刷吧", "penguin_scroll_live", "stand", ""),
    (r"追给|新晋新星", "penguin_chase_live", "stand", ""),
    (r"隐形女特务|拷打.*特务", "penguin_spy_live", "stand", ""),
    (r"糖哭|唐哭", "penguin_cry_live", "stand", ""),
    (r"唐笑|糖笑", "penguin_laugh_live", "stand", ""),
    (r"甲沟炎", "penguin_toe_live", "stand", ""),
    (r"凑企鹅|左右摇摆", "penguin_sway_live", "stand", ""),
    (r"(?:站起|起身|^起来).*(?:懒腰|伸展)|^站起来$", "self_stretch", "stand", ""),
    (r"伸个?懒腰", *MENU["stretch"]),
    (r"喝(?:一?口|点)?(?:热可可|可可|水|茶)", *MENU["sip"]),
    (r"逗猫棒|逗猫杆", *MENU["cat_wand"]),
    (r"比个?心|小心心", *MENU["finger_heart"]),
    (r"挥挥?手|招手", "wave_small", "gesture", ""),
    (r"翻(?:一|下|开)?[页书]|下一页", "page_turn", "reach", "书"),
    (r"写字|做题|继续写", "write_fast", "reach", "书"),
    (r"拿手机|看手机", "look_phone", "reach", "手机"),
    (r"理头发|撩头发", "hair_tuck", "reach", "头发"),
    (r"凑近|靠近一点|贴脸", "M51", "lean", ""),
    (r"点点?头", "nod_double", "face", ""),
    (r"笑一下", "small_laugh", "face", ""),
    (r"回头看", *MENU["turn"]),
    (r"看镜头", *MENU["look"]),
    (r"说句话|说一句话", "perk_look", "speak", ""),
    (r"打个招呼", "wave_small", "gesture", ""),
    (r"^(?:起来|站起来)?跳(?:一小段|一段|个)?舞$", "M85", "stand", ""),
]


def label(req):
    """The order as the whole room reads it."""
    return LABELS.get(req.text, req.text) if req.channel == "perk" else req.text


def live_order(req):
    if req.channel == "perk":
        return MENU.get(req.text)
    text = req.text.strip()
    thrown = re.fullmatch(
        r"(?:请|帮我|给我)?(?:把)?(?:那支|那本|这个|旧)?(笔筒|笔|杯子|书)(?:扔|丢)(?:出来|出去|过来|给我)",
        text,
    )
    if thrown:
        obj = thrown[1]
        if obj == "笔":
            return "twisted_pen_tap_return", "throw_pen", obj
        return "twisted_dead_stare", "throw_object", obj
    for pattern, clip, kind, target in ORDERS:
        if re.search(pattern, text):
            return clip, kind, target
