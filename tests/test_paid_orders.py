import pytest

from mogents.turns import Step, action_plan
from mogents.systems.orders import live_order


@pytest.mark.parametrize(
    "text,clip",
    [
        ("喝口热可可", "sip"),
        ("站起来伸个懒腰", "self_stretch"),
        ("双手举起来伸个懒腰", "stretch"),
        ("玩一会儿逗猫棒", "cat_wand"),
        ("比个心", "finger_heart"),
        ("靠近一点", "M51"),
        ("翻书", "page_turn"),
        ("起来跳一小段舞", "M85"),
        ("回头看", "perk_turn"),
        ("来个凑企鹅飞踢", "penguin_flying_kick_live"),
        ("凑企鹅", "penguin_sway_live"),
        ("学咕咕嘎嘎", "penguin_gugugaga_live"),
        ("左右摇摆", "penguin_sway_live"),
        ("没事你继续刷吧", "penguin_scroll_live"),
    ],
)
def test_order_identity(text, clip):
    req = Step(sid="test", text=text)
    assert action_plan(req, "IV", "") is None
    req.paid = True
    for act in ("I", "II", "III", "IV"):
        assert action_plan(req, act, "")["requested_action"]["id"] == clip


def test_pen_stays_in_room():
    req = Step(sid="test", text="把笔扔出来", paid=True)
    assert action_plan(req, "I", "") is None
    assert (
        action_plan(req, "II", "")["requested_action"]["id"] == "twisted_pen_tap_return"
    )
    assert live_order(req)[1:] == ("throw_pen", "笔")
    req.text = "把笔筒扔出来"
    assert live_order(req)[1:] == ("throw_object", "笔筒")
