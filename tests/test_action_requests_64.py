"""Exhaustive 1-by-1 verification of all 70 player-requested actions (M01-M70) + Nailoong belly-laugh fallback in Mogents."""
from __future__ import annotations

import pytest

from mogents.bridge import MogentsSessionManager
from mogents.linter import ChineseSurfaceLinter
from mogents.systems.action_requests import (
    ACTION_CATALOG_70,
    DEFAULT_FALLBACK_ACTION_ID,
    match_player_action_request,
    resolve_action_or_belly_laugh_fallback,
)
from tests.test_server_and_bridge import _FakeLLMClient


NATURAL_PROMPTS_70: dict[str, str] = {
    "M01": "寞寞来个闪身步看看",
    "M02": "给我们表演一个浪子踢球",
    "M03": "能不能跳一段铁山靠",
    "M04": "主播摇花手看看",
    "M05": "跳个广西科目三吧",
    "M06": "来一段太空步看看",
    "M07": "跳个曳步舞试试",
    "M08": "来个擦玻璃舞",
    "M09": "拿笔打call应援一下",
    "M10": "表演一个机械舞手臂波浪",
    "M11": "起来走两步螃蟹步看看",
    "M12": "起来空气打拳挥两拳看看",
    "M13": "打套太极云手看看",
    "M14": "表演一个闪电五连鞭",
    "M15": "来套咏春寸拳日字冲拳",
    "M16": "发一个龟派气功试试",
    "M17": "比个奥特曼斯派修姆光线",
    "M18": "来一段火影结印看看",
    "M19": "表演一下居合拔刀斩",
    "M20": "摆一个jojo立看看",
    "M21": "给大伙抱拳拱手致意一下",
    "M22": "起来做个空气投篮后仰跳投",
    "M23": "坐久了起来做几个深蹲",
    "M24": "起来做个开合跳活动一下",
    "M25": "做一节广播体操时代在召唤",
    "M26": "起来表演踢毽子看看",
    "M27": "试试金鸡独立单脚站立",
    "M28": "扶着桌子做个俯卧撑看看",
    "M29": "寞寞给我比个心",
    "M30": "对着镜头比个剪刀手",
    "M31": "来个飞吻眨单眼wink",
    "M32": "竖个大拇指给我点个赞",
    "M33": "给我鼓个掌拍拍手",
    "M34": "比个招财猫手势喵喵爪",
    "M35": "托腮歪头看看镜头",
    "M36": "双手合拢鞠个躬谢谢",
    "M37": "表演一下手指转笔看看",
    "M38": "冲镜头挥挥手打个招呼",
    "M39": "拍拍胸口擦擦汗顺顺气",
    "M40": "无奈摊手耸肩看看",
    "M41": "双手抱胸哼一声看看",
    "M42": "捂脸害羞从指缝偷看",
    "M43": "捂住耳朵摇头不听",
    "M44": "疯狂点头加拨浪鼓摇头",
    "M45": "对着镜头做个鬼脸翻个白眼",
    "M46": "凑过来敲敲屏幕玻璃",
    "M47": "累了就趴桌装睡歇一会",
    "M48": "如果你不是录播就举一下右手",
    "M49": "伸三根手指比个3证明是直播",
    "M50": "站起来原地转一圈看看",
    "M51": "脸凑近镜头让我仔细看看",
    "M52": "往后回头看后面一眼",
    "M53": "摸鼻子眨眼连眨三次眼证明",
    "M54": "伸手挡镜头捂住摄像头",
    "M55": "把杯子拿起来看看是什么",
    "M56": "冷不冷 去把窗户关上吧",
    "M57": "去拉开窗帘看看后面有什么",
    "M58": "按一下台灯开关试试",
    "M59": "端杯子喝口热可可润润嗓子",
    "M60": "整理一下笔筒抹平书页",
    "M61": "去门口看一眼走廊有没有人",
    "M62": "给兄弟们表演一个后空翻",
    "M63": "来个托马斯全旋试试",
    "M64": "脱件衣服擦个边看看",
    "M65": "来一个奶龙捧腹大笑",
    "M66": "叉腰表演我是奶龙我才是奶龙",
    "M67": "跳一段今夜星光闪闪奶龙扭屁股",
    "M68": "来个奶龙委屈巴巴鼓腮对手指",
    "M69": "表演一个奶龙喷火恶龙咆哮",
    "M70": "来个吃饱摸肚子奶龙拍肚皮",
}


def test_catalog_has_all_70_unique_codes_and_spoken_replies() -> None:
    assert len(ACTION_CATALOG_70) == 70
    codes = [s.code for s in ACTION_CATALOG_70]
    assert codes == [f"M{i:02d}" for i in range(1, 71)]
    assert DEFAULT_FALLBACK_ACTION_ID == "m65_nailoong_belly_laugh"

    nailoong_specs = [s for s in ACTION_CATALOG_70 if s.category == "nailoong_meme"]
    assert len(nailoong_specs) == 6
    assert all(s.high_frequency for s in nailoong_specs)
    assert nailoong_specs[0].is_default_fallback is True

    linter = ChineseSurfaceLinter()
    for spec in ACTION_CATALOG_70:
        for txt in (spec.normal_reply, spec.anomaly_reply):
            assert "，" not in txt and "。" not in txt and "～" not in txt
            diag = linter.clean_line(txt, actor_name="寞寞")
            assert not diag.hard_rejected, f"{spec.code} rejected by linter: {txt}"
            assert diag.cleaned == txt, f"{spec.code} modified by linter: {txt} -> {diag.cleaned}"


@pytest.mark.parametrize("code", [f"M{i:02d}" for i in range(1, 71)])
def test_every_single_70_action_via_session_manager(code: str) -> None:
    mgr = MogentsSessionManager(llm=_FakeLLMClient(), enable_live_probe=False)  # type: ignore[arg-type]
    entry = mgr.create_session(seed=1030)
    prompt = NATURAL_PROMPTS_70[code]

    res = mgr.run_turn(sid=entry.sid, player_text=prompt, stage=1)
    assert res["ok"] is True
    v2 = res["motions_v2_plan"]
    assert v2["version"] == 2
    assert "requested_action" in v2, f"{code} ({prompt}) did not produce requested_action: {res}"
    req = v2["requested_action"]
    assert req["code"] == code
    assert req["is_fallback"] is False

    if code in ("M65", "M66", "M67", "M68", "M69", "M70"):
        assert req["high_frequency"] is True

    if code == "M48":
        assert req["args"]["which"] == "R"
    elif code == "M49":
        assert req["args"]["number"] == 3
    elif code == "M64":
        assert req["variant"] == "anomaly"
        assert v2["eye_state"] == "anomaly"
    else:
        assert req["variant"] == "normal"

    replies = res["beat"]["reply"]
    assert len(replies) == 1
    assert "，" not in replies[0] and "。" not in replies[0]


def test_nailoong_belly_laugh_is_universal_catch_all_fallback() -> None:
    mgr = MogentsSessionManager(llm=_FakeLLMClient(), enable_live_probe=False)  # type: ignore[arg-type]
    entry = mgr.create_session(seed=2026)

    # 1. Unmapped player action/talent/dance demand in S1 -> falls back to M65 `m65_nailoong_belly_laugh`!
    for unmapped_req in ("给我们整一个新活看看", "跳个科目八试试", "随便表演一段搞笑才艺", "摆个没见过的pose"):
        res = mgr.run_turn(sid=entry.sid, player_text=unmapped_req, stage=1)
        req = res["motions_v2_plan"]["requested_action"]
        assert req["id"] == "m65_nailoong_belly_laugh"
        assert req["code"] == "M65"
        assert req["is_fallback"] is True
        assert "奶龙捧腹大笑" in res["beat"]["reply"][0]

    # 2. Unmapped player action demand in S3 horror stage -> deadpan `anomaly` M65 belly-laugh fallback!
    res_s3 = mgr.run_turn(sid=entry.sid, player_text="给我们演个小品看看", stage=3)
    req_s3 = res_s3["motions_v2_plan"]["requested_action"]
    assert req_s3["id"] == "m65_nailoong_belly_laugh"
    assert req_s3["is_fallback"] is True
    assert req_s3["variant"] == "anomaly"
    assert res_s3["motions_v2_plan"]["eye_state"] == "anomaly"

    # 3. LLM-detected unknown `requested_action` hint also resolves to M65 `m65_nailoong_belly_laugh`
    fb_llm = resolve_action_or_belly_laugh_fallback("unknown_alien_dance_99", "随便比划一下")
    assert fb_llm.spec.plan_id == "m65_nailoong_belly_laugh"
    assert fb_llm.is_fallback is True


def test_horror_stage3_switches_action_to_anomaly_and_goodbye_taboo() -> None:
    mgr = MogentsSessionManager(llm=_FakeLLMClient(), enable_live_probe=False)  # type: ignore[arg-type]
    entry = mgr.create_session(seed=2026)

    res_s3 = mgr.run_turn(sid=entry.sid, player_text="来个浪子踢球", stage=3)
    req_s3 = res_s3["motions_v2_plan"]["requested_action"]
    assert req_s3["code"] == "M02"
    assert req_s3["variant"] == "anomaly"
    assert res_s3["motions_v2_plan"]["eye_state"] == "anomaly"

    res_bye = mgr.run_turn(sid=entry.sid, player_text="我要睡了 拜拜挥个手吧", stage=1)
    req_bye = res_bye["motions_v2_plan"]["requested_action"]
    assert req_bye["code"] == "M38"
    assert req_bye["args"]["context"] == "goodbye"
    assert "拜拜" not in res_bye["beat"]["reply"][0]
    assert "早点睡" in res_bye["beat"]["reply"][0]


def test_non_request_lore_and_memes_are_never_hijacked() -> None:
    for non_req in (
        "我今晚刷高数定积分真题",
        "Hey Momo, today is Crazy Thursday, V me 50 RMB for KFC plz",
        "前方高能 弹幕护体",
        "868天回放里小林为什么回头",
        "一楼铁门的密码到底怎么排",
    ):
        assert match_player_action_request(non_req) is None
