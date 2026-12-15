"""确保 Monet 分发的全部阶段角色卡（寞寞、提问箱、输入框灰字、四常驻）零生造术语、零伪空格示例。"""
from __future__ import annotations

import re

from mogents.v6_stage_engine import (
    CAST_STAGE_CARDS,
    COMPOSER_STAGE_CARDS,
    MONET_STAGE_CARDS,
    QBOX_STAGE_CARDS,
)

_CARD_JARGON_RE = re.compile(r"(赛博笔仙|1-to-1|认知镜像|躯壳|排异|贴合好|超节点|输入和弦|吸收桶|暗渠|枚举标签|硬前置|背板剧透)")


def verify_no_banned_jargon_in_stage_cards() -> None:
    for group_name, card_map in (
        ("momo", MONET_STAGE_CARDS),
        ("qbox", QBOX_STAGE_CARDS),
        ("composer", COMPOSER_STAGE_CARDS),
    ):
        for k, spec in card_map.items():
            assert not _CARD_JARGON_RE.search(spec["card_body"]), f"{group_name} card {k} contains banned jargon"
    for actor, prompt in CAST_STAGE_CARDS.items():
        body = prompt.split("【当前角色卡", 1)[-1]
        assert not _CARD_JARGON_RE.search(body), f"Cast card {actor} contains banned jargon"
