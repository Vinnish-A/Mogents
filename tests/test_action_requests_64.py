"""Exhaustive 1-by-1 verification of all 84 player-requested actions (M01-M84), Small-Model 5-Channel Parallel Decomposer, and M65 Nailoong belly-laugh fallback."""
from __future__ import annotations

from typing import Any

import pytest

from mogents.bridge import MogentsSessionManager
from mogents.linter import ChineseSurfaceLinter
from mogents.llm_client import CallMetrics
from mogents.systems.action_requests import (
    ACTION_CATALOG,
    DEFAULT_FALLBACK_ACTION_ID,
    match_player_action_request,
    resolve_action_or_belly_laugh_fallback,
)
from tests.test_server_and_bridge import _FakeLLMClient


NATURAL_PROMPTS_84: dict[str, str] = {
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
    "M63": "来个鲤鱼打挺试试",
    "M64": "脱件衣服擦个边看看",
    "M65": "来一个奶龙捧腹大笑",
    "M66": "叉腰表演我是奶龙我才是奶龙",
    "M67": "跳一段今夜星光闪闪奶龙扭屁股",
    "M68": "来个奶龙委屈巴巴鼓腮对手指",
    "M69": "表演一个奶龙喷火恶龙咆哮",
    "M70": "来个吃饱摸肚子奶龙拍肚皮",
    "M71": "来个托马斯大回旋试试",
    "M72": "表演一个街舞大风车定格",
    "M73": "跳一段街舞摇滚步接地板六步",
    "M74": "跳一段街舞locking锁舞指人",
    "M75": "来个甩手舞接vogue画框",
    "M76": "给我们做个街舞dab定格",
    "M77": "跳一段韩舞女团舞bodywave",
    "M78": "跳一段四小天鹅芭蕾转圈",
    "M79": "来一段拉丁探戈甩头看看",
    "M80": "跳一段新疆舞动脖子看看",
    "M81": "表演一个敦煌飞天反弹琵琶",
    "M82": "给我们摇一段激光雨社会摇",
    "M83": "跳一段极乐净土蝴蝶步",
    "M84": "来一段迈克尔僵尸舞thriller",
    "M85": "来一段宿舍快乐舞盯屏跟跳",
    "M86": "跳一段原版新宝岛菱形步",
    "M87": "来一段猛男版新宝岛看看",
    "M88": "给我们表演仙人指路和狒狒挠头",
    "M89": "来一个秦王扫六合接龙卷风摧毁停车场",
    "M90": "寞寞跳一段新宝岛全套看看",
    "M91": "跳一段堡垒之夜默认舞看看",
    "M92": "来一段牙线舞floss看看",
    "M93": "跳个堡垒之夜橙色正义",
    "M94": "来个额头比L嘲讽L舞",
    "M95": "跳一段getgriddy眼镜步",
    "M96": "表演一下堡垒锤手舞shoot舞",
    "M97": "来一段好哥们舞bestmates",
    "M98": "跳一段卡尔顿舞fresh舞",
    "M99": "来一段billybounce比利弹跳",
    "M100": "跳一段堡垒迪斯科boogiedown",
    "M101": "表演骑小马舞接哥萨克蹲踢",
    "M102": "给我们亮皇冠展示吃鸡皇冠",
    "M103": "来一个堡垒驴笑嘲讽laughitup",
    "M104": "站起来摆个t-pose统治t字定格",
    "M105": "表演一个无限dab左右连环dab",
    "M106": "给我们表演撒钱动作makeitrain",
    "M107": "来个阴阳慢鼓掌接战术敬礼",
    "M108": "来个假哭抹泪秒变举手狂喜欢呼",
    "M109": "来个猩猩挠头搞怪律动",
}


class _SmallModelDecomposerStubLLM(_FakeLLMClient):
    """Simulates a fast downstream small model decomposing a novel dance into 3 breakdowns x 5 parallel channels."""

    def chat_structured(
        self,
        schema_cls: type[Any],
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_tokens: int = 200,
        disable_thinking: bool = True,
    ) -> tuple[Any, CallMetrics]:
        if schema_cls.__name__ == "SmallModelMotionDecomposition" and "爵士猫步" in user_prompt:
            return (
                schema_cls.model_validate(
                    {
                        "can_decompose": True,
                        "title": "爵士猫步甩手舞",
                        "leave_chair": True,
                        "learn_first": True,
                        "learn_topic": "爵士猫步3中割分解",
                        "stage_target": "stage_center",
                        "momo_reply": "等一下 我先看眼副屏把爵士舞拆成三拍同时做",
                        "breakdowns": [
                            {
                                "id": "B1_jazz_prep",
                                "label": "① 8字扭胯+双臂绕腕蓄势",
                                "duration": 0.85,
                                "channels": {
                                    "lower_body": "hip_sway_8",
                                    "torso_core": "body_wave_s",
                                    "arm_left": "twirl_roll",
                                    "arm_right": "twirl_roll",
                                    "head_gaze": "joy_groove_nod",
                                },
                            },
                            {
                                "id": "B2_jazz_waack",
                                "label": "② 拧腰阔步+轮臂甩手画框",
                                "duration": 1.10,
                                "channels": {
                                    "lower_body": "wide_funk_step",
                                    "torso_core": "waack_twist",
                                    "arm_left": "vogue_frame_top",
                                    "arm_right": "vogue_frame_chin",
                                    "head_gaze": "fierce_vogue_chin",
                                },
                            },
                            {
                                "id": "B3_jazz_point",
                                "label": "③ 叉腰定格+右食指卡点指镜头",
                                "duration": 0.85,
                                "channels": {
                                    "lower_body": "wide_funk_step",
                                    "torso_core": "funk_lock_freeze",
                                    "arm_left": "akimbo",
                                    "arm_right": "point_camera",
                                    "head_gaze": "spot_camera",
                                },
                            },
                        ],
                    }
                ),
                CallMetrics(latency_ms=18.0, prompt_tokens=160, completion_tokens=95),
            )
        return super().chat_structured(
            schema_cls,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            disable_thinking=disable_thinking,
        )


def test_catalog_has_all_84_unique_codes_breakdowns_and_spoken_replies() -> None:
    assert len(ACTION_CATALOG) == 109
    codes = [s.code for s in ACTION_CATALOG]
    assert codes == [f"M{i:02d}" for i in range(1, 110)]
    assert DEFAULT_FALLBACK_ACTION_ID == "m65_nailoong_belly_laugh"

    nailoong_specs = [s for s in ACTION_CATALOG if s.category == "nailoong_meme"]
    assert len(nailoong_specs) == 6
    assert all(s.high_frequency for s in nailoong_specs)
    assert nailoong_specs[0].is_default_fallback is True

    street_specs = [s for s in ACTION_CATALOG if s.category == "street_popular_dance"]
    assert len(street_specs) == 16
    assert all(s.learn_first and s.leave_chair and (s.parallel_channels >= 2 or s.code == "M109") for s in street_specs)

    linter = ChineseSurfaceLinter()
    for spec in ACTION_CATALOG:
        b_steps = spec.resolved_breakdown_steps()
        assert len(b_steps) >= 2
        assert b_steps[0].startswith("①")
        for txt in (spec.normal_reply, spec.anomaly_reply):
            assert " " not in txt and "。" not in txt and "～" not in txt
            diag = linter.clean_line(txt, actor_name="寞寞")
            assert not diag.hard_rejected, f"{spec.code} rejected by linter: {txt}"
            assert diag.cleaned == txt, f"{spec.code} modified by linter: {txt} -> {diag.cleaned}"


@pytest.mark.parametrize("code", [f"M{i:02d}" for i in range(1, 110)])
def test_every_single_84_action_via_session_manager(code: str) -> None:
    mgr = MogentsSessionManager(llm=_FakeLLMClient(), enable_live_probe=False)  # type: ignore[arg-type]
    entry = mgr.create_session(seed=1030)
    prompt = NATURAL_PROMPTS_84[code]

    res = mgr.plan_action(sid=entry.sid, player_text=prompt, stage=1)
    assert res["ok"] is True
    v2 = res["motions_v2_plan"]
    assert v2["version"] == 2
    assert "requested_action" in v2, f"{code} ({prompt}) did not produce requested_action: {res}"
    req = v2["requested_action"]
    assert req["code"] == code
    assert req["is_fallback"] is False
    assert len(req["breakdown_steps"]) >= 2

    if code in ("M65", "M66", "M67", "M68", "M69", "M70"):
        assert req["high_frequency"] is True
    if code in ("M71", "M72", "M73"):
        assert req["parallel_channels"] == 2
        if code not in ("M103", "M104", "M106", "M107", "M108"):
            assert req["learn_first"] is True
    if code in tuple(f"M{i}" for i in range(74, 109)):
        assert req["parallel_channels"] == 5
        if code not in ("M103", "M104", "M106", "M107", "M108"):
            assert req["learn_first"] is True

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
    assert " " not in replies[0] and "。" not in replies[0]


def test_small_model_parallel_breakdown_decomposer_llm_and_compositional() -> None:
    # 1. Downstream small-model LLM segments a novel dance ("爵士猫步舞") into 3 breakdowns x 5 parallel channels!
    mgr_sm = MogentsSessionManager(llm=_SmallModelDecomposerStubLLM(), enable_live_probe=False)  # type: ignore[arg-type]
    entry_sm = mgr_sm.create_session(seed=2026)

    res_llm = mgr_sm.plan_action(sid=entry_sm.sid, player_text="跳一段爵士猫步舞看看", stage=1)
    assert res_llm["ok"] is True
    v2_llm = res_llm["motions_v2_plan"]
    assert "decomposed_action" in v2_llm
    dec = v2_llm["decomposed_action"]
    assert dec["learn_first"] is True
    assert dec["parallel_channel_count"] == 5
    assert len(dec["breakdowns"]) == 3
    assert dec["breakdown_steps"][0].startswith("①")
    assert set(dec["breakdowns"][0]["channels"].keys()) == {
        "lower_body",
        "torso_core",
        "arm_left",
        "arm_right",
        "head_gaze",
    }
    assert "副屏" in res_llm["beat"]["reply"][0]

    # 2. Compositional multi-channel prompt decomposes into 5 parallel channels even offline!
    mgr_off = MogentsSessionManager(llm=_FakeLLMClient(), enable_live_probe=False)  # type: ignore[arg-type]
    entry_off = mgr_off.create_session(seed=2026)
    res_comp = mgr_off.plan_action(
        sid=entry_off.sid,
        player_text="给我们表演先扭胯绕腕再左手叉腰右手指镜头同时动脖子",
        stage=1,
    )
    dec_comp = res_comp["motions_v2_plan"]["decomposed_action"]
    assert dec_comp["learn_first"] is True
    assert dec_comp["parallel_channel_count"] == 5
    assert len(dec_comp["breakdowns"]) == 2
    assert dec_comp["breakdowns"][1]["channels"]["arm_left"] == "akimbo"
    assert dec_comp["breakdowns"][1]["channels"]["arm_right"] == "point_camera"
    assert dec_comp["breakdowns"][1]["channels"]["head_gaze"] == "neck_slide_iso"


def test_nailoong_belly_laugh_is_universal_catch_all_fallback() -> None:
    mgr = MogentsSessionManager(llm=_FakeLLMClient(), enable_live_probe=False)  # type: ignore[arg-type]
    entry = mgr.create_session(seed=2026)

    # 1. Vague/unmapped player action demands -> falls back to M65 `m65_nailoong_belly_laugh`!
    for unmapped_req in ("给我们整一个新活看看", "跳个科目八试试", "随便表演一段搞笑才艺", "摆个没见过的pose"):
        res = mgr.plan_action(sid=entry.sid, player_text=unmapped_req, stage=1)
        req = res["motions_v2_plan"]["requested_action"]
        assert req["id"] == "m65_nailoong_belly_laugh"
        assert req["code"] == "M65"
        assert req["is_fallback"] is True
        assert "奶龙捧腹大笑" in res["beat"]["reply"][0]

    # 2. Unmapped player action demand in S3 horror stage -> deadpan `anomaly` M65 belly-laugh fallback!
    res_s3 = mgr.plan_action(sid=entry.sid, player_text="给我们演个小品看看", stage=3)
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

    res_s3 = mgr.plan_action(sid=entry.sid, player_text="来个托马斯大回旋", stage=3)
    req_s3 = res_s3["motions_v2_plan"]["requested_action"]
    assert req_s3["code"] == "M71"
    assert req_s3["variant"] == "anomaly"
    assert res_s3["motions_v2_plan"]["eye_state"] == "anomaly"

    res_bye = mgr.plan_action(sid=entry.sid, player_text="我要睡了 拜拜挥个手吧", stage=1)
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
