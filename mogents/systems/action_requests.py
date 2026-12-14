"""Deterministic 64-Action Player Request Matcher & Spoken Response Compiler (`mogents/systems/action_requests.py`).

Maps natural spoken Chinese player requests in the livestream chat (e.g. "来个闪身步", "表演一个浪子踢球",
"摇花手看看", "原地转一圈", "去把窗户关一下", "做个后空翻") directly onto the 64 verified biomechanical
plans (`m01_dodge_step` .. `m64_fallback_cold_stare_refuse`) in `Motions/site/plans/requested-actions-catalog.js`.

Design invariants:
1. Spoken human Chinese replies follow natural Chinese grammar (`personas.py` & `ChineseSurfaceLinter`):
   use a normal Chinese comma `，` when a mid-sentence pause is needed, omit trailing periods `。` and
   tildes `～`, never substitute spaces for commas, avoid AI customer-service clichés or prop-clinging,
   and strictly avoid farewell taboos ("拜拜 / 再见").
2. Complex dances, martial arts, and tricks (`learn_first=True`) explicitly pair `watch_monitor_learn`
   with Momo's natural lead-in line ("等一下，我看眼旁边屏幕学一下") in S1-S2.
3. In S3+ horror phases (`S3_CALL_EMPTY_CHAIR`, `S4_TABLEMATE_SACRIFICE`, `S5_UNDERWORLD`), the same
   requested action automatically switches to `variant="anomaly"` (`eye_state="anomaly"`), turning
   player comedy requests into eerie deadpan mimicry.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any

from ..blackboard import Blackboard
from ..schemas import CharacterLine, EmbodiedIntent


@dataclass(frozen=True)
class RequestedActionSpec:
    code: str
    plan_id: str
    skill_id: str
    zh: str
    category: str
    leave_chair: bool
    learn_first: bool
    strong_phrases: tuple[str, ...]
    contextual_phrases: tuple[str, ...] = ()
    normal_reply: str = "好，给你比划一下"
    anomaly_reply: str = "这样吗"
    legacy_react: str = "smile"
    legacy_face: str = "gentle_smile"
    legacy_gesture: str | None = None
    legacy_uncanny: str = "none"
    high_frequency: bool = False
    is_default_fallback: bool = False
    parallel_channels: int = 1
    breakdown_steps: tuple[str, ...] = ()
    clip_name: str | None = None

    def resolved_breakdown_steps(self) -> list[str]:
        if self.breakdown_steps:
            return list(self.breakdown_steps)
        base = self.zh.split("/")[0].strip()[:8]
        return [f"① {base}·起势蓄力", f"② {base}·核心发力", f"③ {base}·收势归位"]


# Complete Requested-Action Canonical Catalog (aligned with `Motions/site/plans/requested-actions-catalog.js`)
ACTION_CATALOG_64: tuple[RequestedActionSpec, ...] = (
    # ---- Category 1: 网红 / 抽象 / 鬼畜整活类 (M01-M11) ----
    RequestedActionSpec(
        "M01", "m01_dodge_step", "dodge_step", "闪身步/蝴蝶步", "viral_dance",
        True, True,
        ("闪身步", "蝴蝶步", "拳击摇闪步", "左右闪身"),
        (),
        "等一下，我看眼旁边屏幕学一下怎么迈步", "学完了，你看清楚了吗",
    ),
    RequestedActionSpec(
        "M02", "m02_ronin_kick", "ronin_kick", "浪子踢球", "viral_dance",
        True, True,
        ("浪子踢球", "空气抽射", "凌空抽射", "浪子抽射", "空气踢球"),
        ("踢个球", "踢一脚球"),
        "等一下，我看眼屏幕学一下那个踢腿", "踢完了，球去哪了",
    ),
    RequestedActionSpec(
        "M03", "m03_shoulder_barge_dance", "shoulder_barge_dance", "铁山靠", "viral_dance",
        True, True,
        ("铁山靠", "唱跳运球", "唱跳rap", "只因舞", "空气运球靠肩"),
        (),
        "没练过这个，我先看眼旁边屏幕学两拍", "学会了，是这样靠吗",
    ),
    RequestedActionSpec(
        "M04", "m04_flower_hands", "flower_hands", "摇花手", "viral_dance",
        False, True,
        ("摇花手", "花手摇起来", "转花手"),
        ("来个花手", "摇个花手"),
        "我先看眼旁边屏幕的手势学一下", "这样摇够了吗",
    ),
    RequestedActionSpec(
        "M05", "m05_subject_three", "subject_three", "科目三", "viral_dance",
        True, True,
        ("科目三", "广西科目三", "江湖一笑科目三"),
        (),
        "等一下，我看眼屏幕跟着数两拍", "跳完了，脚踝没崴",
    ),
    RequestedActionSpec(
        "M06", "m06_moonwalk_slide", "moonwalk_slide", "太空步", "viral_dance",
        True, True,
        ("太空步", "月球漫步", "迈克尔滑步", "后滑太空步"),
        ("来个滑步", "滑步看看"),
        "等一下，我看眼屏幕怎么踩后滑步", "往后退的时候你在看我的脚吗",
    ),
    RequestedActionSpec(
        "M07", "m07_shuffle_dance", "shuffle_dance", "鬼步舞/曳步舞", "viral_dance",
        True, True,
        ("鬼步舞", "曳步舞", "奔跑滑步舞"),
        (),
        "先让我看眼屏幕的步子学一会", "步子对上了吗",
    ),
    RequestedActionSpec(
        "M08", "m08_wipe_glass_dance", "wipe_glass_dance", "擦玻璃舞", "viral_dance",
        False, False,
        ("擦玻璃舞", "擦玻璃手势舞"),
        ("擦玻璃动作", "表演擦玻璃", "来个擦玻璃"),
        "行，隔着屏幕给你擦擦", "擦干净了，现在看得更清楚了吧",
    ),
    RequestedActionSpec(
        "M09", "m09_leek_cheer_call", "leek_cheer_call", "甩葱/拿笔打Call", "viral_dance",
        False, False,
        ("甩葱舞", "甩葱歌", "拿笔打call", "挥笔应援", "打个call"),
        ("甩葱", "打call"),
        "拿笔挥两下给你加加油", "挥完了，你接着看吧",
        legacy_gesture="pen_to_chin",
    ),
    RequestedActionSpec(
        "M10", "m10_popping_wave", "popping_wave", "机械舞/电流波浪", "viral_dance",
        False, True,
        ("机械舞", "电流波浪", "手臂波浪舞", "popping波浪", "人体电流"),
        (),
        "我看眼旁边屏幕学一下手臂波浪", "关节是这样一段一段动的吗",
    ),
    RequestedActionSpec(
        "M11", "m11_penguin_crab_walk", "penguin_crab_walk", "企鹅摇/螃蟹步", "viral_dance",
        True, False,
        ("企鹅摇", "企鹅步", "螃蟹步", "横着走螃蟹步"),
        ("学企鹅走", "学螃蟹走"),
        "好，我站起来摇两步", "摇完了",
    ),

    # ---- Category 2: 武术 / 格斗 / 动漫中二招式类 (M12-M21) ----
    RequestedActionSpec(
        "M12", "m12_shadow_boxing_combo", "shadow_boxing_combo", "空气打拳/组合拳", "martial_anime",
        True, False,
        ("空气打拳", "刺拳直拳勾拳", "四连击组合拳", "挥两拳看看", "打套组合拳"),
        ("打两拳", "出两拳", "来套拳击"),
        "行，站起来挥两拳醒醒神", "打完了",
    ),
    RequestedActionSpec(
        "M13", "m13_tai_chi_cloud_hands", "tai_chi_cloud_hands", "太极推手/云手", "martial_anime",
        True, True,
        ("太极推手", "太极云手", "打套太极", "白鹤亮翅太极"),
        ("打太极", "来个太极"),
        "慢一点的我试试，先看眼屏幕学一下云手", "慢慢推完了",
    ),
    RequestedActionSpec(
        "M14", "m14_lightning_five_whips", "lightning_five_whips", "闪电五连鞭", "martial_anime",
        True, True,
        ("闪电五连鞭", "五连鞭", "接化发五连鞭"),
        ("来个接化发",),
        "这个动作好怪，我看眼屏幕学一下", "五下都打完了",
    ),
    RequestedActionSpec(
        "M15", "m15_wing_chun_chain_punch", "wing_chun_chain_punch", "咏春寸拳/日字冲拳", "martial_anime",
        False, True,
        ("日字冲拳", "咏春寸拳", "咏春连环拳", "叶问蹲冲拳"),
        ("来套咏春", "打个咏春"),
        "我看眼旁边屏幕学一下怎么出拳", "冲完了",
    ),
    RequestedActionSpec(
        "M16", "m16_kamehameha_beam", "kamehameha_beam", "龟派气功", "martial_anime",
        True, True,
        ("龟派气功", "卡梅卡梅哈", "蓄力发波", "推个气功波"),
        ("发个气功波",),
        "等一下，我看眼屏幕怎么蓄力推波", "推出去了，你接住了吗",
    ),
    RequestedActionSpec(
        "M17", "m17_ultraman_spacium_ray", "ultraman_spacium_ray", "奥特曼十字光线", "martial_anime",
        False, True,
        ("斯派修姆光线", "奥特曼光线", "十字光线", "发射奥特光线"),
        ("变身奥特曼", "比个奥特曼"),
        "我看眼屏幕确认一下左右手怎么搭十字", "比好了",
    ),
    RequestedActionSpec(
        "M18", "m18_naruto_hand_seals", "naruto_hand_seals", "火影忍者结印", "martial_anime",
        False, True,
        ("火影结印", "忍者结印", "豪火球结印", "千鸟结印", "双手结印"),
        ("结个印", "来个结印"),
        "手势有点快，我先盯着屏幕学两秒", "六个印都结完了",
    ),
    RequestedActionSpec(
        "M19", "m19_iaido_draw_slash", "iaido_draw_slash", "居合拔刀斩", "martial_anime",
        True, True,
        ("居合斩", "居合拔刀", "拔刀斩", "无想的一刀"),
        ("表演拔刀",),
        "没刀我就空手比划，先看眼屏幕学一下", "收鞘了",
    ),
    RequestedActionSpec(
        "M20", "m20_jojo_pose", "jojo_pose", "JoJo立", "martial_anime",
        True, True,
        ("jojo立", "替身使者站姿", "乔乔立"),
        (),
        "等一下，我看眼旁边屏幕怎么摆那个姿势", "挡着脸也能看见你",
    ),
    RequestedActionSpec(
        "M21", "m21_martial_salute", "martial_salute", "抱拳拱手礼", "martial_anime",
        False, False,
        ("抱拳拱手", "拱手礼", "江湖抱拳", "抱个拳"),
        ("拱个手", "抱拳致意"),
        "好，给少侠抱个拳", "礼数到了",
    ),

    # ---- Category 3: 体育 / 体能整活类 (M22-M28) ----
    RequestedActionSpec(
        "M22", "m22_air_jump_shot", "air_jump_shot", "空气投篮/后仰跳投", "sports_fitness",
        True, True,
        ("空气投篮", "后仰跳投", "急停跳投", "空手投篮"),
        ("投个篮", "表演投篮"),
        "我看眼旁边屏幕学一下投篮手势", "投出去了，进了吗",
    ),
    RequestedActionSpec(
        "M23", "m23_bodyweight_squats", "bodyweight_squats", "深蹲", "sports_fitness",
        True, False,
        ("做几个深蹲", "原地深蹲", "蹲起两个"),
        ("深蹲", "做深蹲"),
        "坐久了正好起来蹲两个", "蹲完了",
    ),
    RequestedActionSpec(
        "M24", "m24_jumping_jacks_leap", "jumping_jacks_leap", "开合跳/摸高跳", "sports_fitness",
        True, False,
        ("开合跳", "原地摸高跳", "跳两下看看"),
        ("蹦两下", "原地跳一下"),
        "行，轻点跳免得吵到楼下", "跳完了",
    ),
    RequestedActionSpec(
        "M25", "m25_radio_calisthenics", "radio_calisthenics", "广播体操", "sports_fitness",
        True, True,
        ("广播体操", "时代在召唤", "扩胸运动体侧运动", "第八套广播体操", "第九套广播体操"),
        ("做套体操",),
        "好久没做操了，我看眼屏幕回忆一下节拍", "一二三四做完了",
    ),
    RequestedActionSpec(
        "M26", "m26_high_knees_jianzi", "high_knees_jianzi", "高抬腿/踢毽子", "sports_fitness",
        True, False,
        ("高抬腿", "踢毽子", "空气踢毽子", "盘踢毽子"),
        ("踢两下毽子",),
        "好，起来活动一下腿", "踢完了",
    ),
    RequestedActionSpec(
        "M27", "m27_golden_rooster_stand", "golden_rooster_stand", "金鸡独立/单脚站立", "sports_fitness",
        True, False,
        ("金鸡独立", "单脚站立", "单腿站立平衡"),
        ("单脚站看看",),
        "我试试单脚能站几秒", "站稳了，一点没晃",
    ),
    RequestedActionSpec(
        "M28", "m28_desk_plank_pushup_try", "desk_plank_pushup_try", "撑桌俯卧撑", "sports_fitness",
        True, False,
        ("俯卧撑", "撑桌俯卧撑", "做个俯卧撑"),
        (),
        "地上凉，我扶着桌沿试两个吧", "撑完了，一点都不累",
    ),

    # ---- Category 4: 直播间传统艺能 / 营业互动类 (M29-M39) ----
    RequestedActionSpec(
        "M29", "m29_heart_gestures", "heart_gestures", "比心", "stream_idol",
        False, False,
        ("手指比心", "脸颊比心", "双手比心", "比个心", "给我比心"),
        ("比心",),
        "好，给你比一个", "比完了",
        legacy_react="shy", legacy_face="shy_blush",
    ),
    RequestedActionSpec(
        "M30", "m30_peace_v_sign", "peace_v_sign", "剪刀手/比耶", "stream_idol",
        False, False,
        ("剪刀手", "比个耶", "比v手势", "耶一个"),
        ("比耶",),
        "耶，算你打卡成功了", "比完了",
        legacy_react="smile",
    ),
    RequestedActionSpec(
        "M31", "m31_flying_kiss_wink", "flying_kiss_wink", "飞吻与Wink", "stream_idol",
        False, False,
        ("飞吻", "抛个媚眼", "眨单眼wink", "来个wink"),
        ("wink", "眨个单眼"),
        "就一下，别截屏啊", "眨完了，你眨眼了吗",
        legacy_react="shy", legacy_face="shy_blush",
    ),
    RequestedActionSpec(
        "M32", "m32_thumbs_ok_666", "thumbs_ok_666", "点赞/666/OK手势", "stream_idol",
        False, False,
        ("竖个大拇指", "点个赞手势", "比个666手势", "比个ok手势", "给我点个赞"),
        ("比个赞", "比个ok", "摇个666"),
        "好，给你点个大大的赞", "嗯，很棒",
        legacy_react="nod",
    ),
    RequestedActionSpec(
        "M33", "m33_applause_clap", "applause_clap", "鼓掌拍手", "stream_idol",
        False, False,
        ("鼓个掌", "拍拍手", "给我鼓掌", "鼓掌表扬"),
        ("鼓掌", "拍手"),
        "好，给你鼓鼓掌", "拍完手了",
    ),
    RequestedActionSpec(
        "M34", "m34_cat_paw_beckon", "cat_paw_beckon", "猫爪招财猫/兔耳", "stream_idol",
        False, False,
        ("招财猫手势", "猫爪手势", "学猫爪", "比个兔耳朵", "兔耳手势", "喵喵爪"),
        ("来个猫爪", "比个兔耳"),
        "就比一下，下不为例啊", "这样可以了吗",
        legacy_react="shy", legacy_face="shy_blush",
    ),
    RequestedActionSpec(
        "M35", "m35_cheek_prop_head_tilt", "cheek_prop_head_tilt", "托腮歪头杀", "stream_idol",
        False, False,
        ("托腮歪头", "歪头杀", "撑脸看镜头", "托个腮"),
        ("歪个头看看", "托腮看看"),
        "怎么了，看书看累了吗", "一直在看着你呢",
        legacy_react="tilt",
    ),
    RequestedActionSpec(
        "M36", "m36_grateful_bow", "grateful_bow", "双手合拢致谢鞠躬", "stream_idol",
        False, False,
        ("鞠个躬", "点头致谢", "弯腰鞠躬", "行个礼致谢"),
        ("鞠躬",),
        "谢谢你今晚来陪我自习", "谢谢你留下来",
        legacy_react="nod",
    ),
    RequestedActionSpec(
        "M37", "m37_pen_spin_trick", "pen_spin_trick", "自习室转笔", "stream_idol",
        False, True,
        ("转个笔", "表演转笔", "手指转笔", "转笔花式"),
        ("转笔看看", "转一下笔"),
        "我看眼旁边屏幕那个转笔慢放再试", "没掉在桌上",
        legacy_gesture="pen_to_chin",
    ),
    RequestedActionSpec(
        "M38", "m38_hello_goodbye_wave", "hello_goodbye_wave", "挥手打招呼", "stream_idol",
        False, False,
        ("挥挥手", "招招手", "挥手打个招呼", "冲镜头挥手"),
        ("挥个手",),
        "看到你了，坐下来一起写吧", "一直在这，谁也没走",
        legacy_react="warm_smile",
    ),
    RequestedActionSpec(
        "M39", "m39_pat_chest_wipe_brow", "pat_chest_wipe_brow", "擦汗拍胸口顺气", "stream_idol",
        False, False,
        ("擦擦汗", "拍拍胸口", "吓死我了顺顺气", "拍胸口压惊"),
        ("顺顺气", "擦个汗"),
        "呼，吓我一跳，没事了", "心跳不快，根本没跳",
    ),

    # ---- Category 5: 挑衅 / 搞怪 / 情绪表情包类 (M40-M47) ----
    RequestedActionSpec(
        "M40", "m40_shrug_spread_hands", "shrug_spread_hands", "摊手耸肩", "emote_playful",
        False, False,
        ("摊手耸肩", "耸个肩", "无奈摊手", "摊开双手"),
        ("摊个手", "耸耸肩"),
        "那我也没办法呀", "我也不知道呢",
    ),
    RequestedActionSpec(
        "M41", "m41_cross_arms_akimbo", "cross_arms_akimbo", "抱臂傲娇", "emote_playful",
        False, False,
        ("双手抱胸", "抱臂哼一声", "叉腰抱臂", "抱起胳膊"),
        ("抱个臂", "抱胸看看"),
        "快忙你的去，别老逗我", "我就这样盯着你",
    ),
    RequestedActionSpec(
        "M42", "m42_shy_cover_face_peek", "shy_cover_face_peek", "捂脸害羞指缝偷看", "emote_playful",
        False, False,
        ("捂脸害羞", "捂脸偷看", "指缝偷看", "害羞捂脸"),
        ("捂个脸",),
        "别一直盯着我看呀", "从指缝里也能看见你",
        legacy_react="shy", legacy_face="shy_blush",
    ),
    RequestedActionSpec(
        "M43", "m43_cover_ears", "cover_ears", "捂耳朵不听", "emote_playful",
        False, False,
        ("捂住耳朵", "捂耳朵不听", "不听不听捂耳朵"),
        ("捂耳朵", "捂个耳朵"),
        "不听不听，你别闹我了", "捂住了也听得见",
    ),
    RequestedActionSpec(
        "M44", "m44_frantic_nod_rattle_shake", "frantic_nod_rattle_shake", "疯狂点头/拨浪鼓摇头", "emote_playful",
        False, False,
        ("疯狂点头", "拨浪鼓摇头", "猛点头", "狂摇头", "拼命点头"),
        ("点点头看看", "摇摇头看看"),
        "嗯嗯嗯，知道了知道了", "听懂了",
        legacy_react="nod",
    ),
    RequestedActionSpec(
        "M45", "m45_silly_grimace_eyeroll", "silly_grimace_eyeroll", "做鬼脸/翻白眼", "emote_playful",
        False, False,
        ("做个鬼脸", "翻个白眼", "歪嘴鬼脸", "扮个鬼脸"),
        ("做鬼脸", "翻白眼"),
        "略，不理你了", "好看吗",
    ),
    RequestedActionSpec(
        "M46", "m46_knock_screen_glass", "knock_screen_glass", "敲屏幕玻璃", "emote_playful",
        False, False,
        ("敲敲屏幕", "敲屏幕玻璃", "敲一下镜头", "叩叩屏幕"),
        ("敲屏幕", "敲玻璃"),
        "喂，有没有在走神", "这层玻璃挺薄的",
    ),
    RequestedActionSpec(
        "M47", "m47_desk_slump_play_dead", "desk_slump_play_dead", "趴桌摆烂歇息", "emote_playful",
        False, False,
        ("趴桌子上", "趴桌装睡", "趴桌摆烂", "趴下歇会", "趴一会"),
        ("装个睡", "趴着休息一下"),
        "那就趴两秒歇口气", "趴着的时候也在看你",
    ),

    # ---- Category 6: 图灵测试 / 试探真人还是AI或鬼类 (M48-M55) ----
    RequestedActionSpec(
        "M48", "m48_turing_raise_hands", "turing_raise_hands", "图灵验真举手", "turing_verify",
        False, False,
        ("举一下左手", "举一下右手", "举起双手", "举左手看看", "举右手看看", "双手投降"),
        ("举左手", "举右手", "举双手", "举个手"),
        "这样举对了吧，我不是录播", "左手右手，都在这呢",
    ),
    RequestedActionSpec(
        "M49", "m49_turing_count_fingers", "turing_count_fingers", "伸指比数字1到5", "turing_verify",
        False, False,
        ("伸三根手指", "伸两根手指", "伸四根手指", "比个数字", "数手指1到5", "伸手指比个"),
        ("比个1", "比个2", "比个3", "比个4", "比个5", "比数字3", "比数字4"),
        "看清楚几根手指了吗", "你再数一遍，是几根",
    ),
    RequestedActionSpec(
        "M50", "m50_turing_spin_360", "turing_spin_360", "原地转一圈360度", "turing_verify",
        True, False,
        ("原地转一圈", "站起来转一圈", "转个360度", "转一圈看看"),
        ("转个圈", "转一圈"),
        "好，我站起来转一圈给你看", "转回来了，背后没有拉链吧",
    ),
    RequestedActionSpec(
        "M51", "m51_turing_lean_closeup", "turing_lean_closeup", "凑近镜头贴脸细看", "turing_verify",
        False, False,
        ("凑近镜头", "靠近摄像头", "贴近屏幕看看", "脸凑近一点"),
        ("凑近点看", "靠近镜头"),
        "离这么近看什么呀", "现在看清我的眼睛了吗",
        legacy_uncanny="stare",
    ),
    RequestedActionSpec(
        "M52", "m52_turing_look_behind_taboo", "turing_look_behind_taboo", "回头看后面禁忌", "turing_verify",
        False, False,
        ("回头看后面", "往后回头看一眼", "看看你身后", "转头看后面"),
        ("回头看看", "看下你背后"),
        "后面没什么，别让我回头", "不能全转过去，你也别回头",
        legacy_uncanny="pen_stop",
    ),
    RequestedActionSpec(
        "M53", "m53_turing_touch_nose_blink3", "turing_touch_nose_blink3", "摸鼻子摸耳朵眨眼三次", "turing_verify",
        False, False,
        ("摸鼻子眨眼", "摸下鼻子", "连眨三次眼", "眨三次眼证明", "眨三下眼", "眨左眼", "眨右眼", "摸鼻子摸耳朵", "捏一下左耳", "捏耳垂", "摸耳朵"),
        ("摸个鼻子", "眨眼三次"),
        "鼻子耳朵都摸了，眼也眨了三次", "连眨三下了，你数对了吗",
    ),
    RequestedActionSpec(
        "M54", "m54_turing_cover_lens", "turing_cover_lens", "伸手挡镜头", "turing_verify",
        False, False,
        ("伸手挡镜头", "捂住摄像头", "挡一下镜头", "把摄像头遮住"),
        ("挡镜头", "遮一下摄像头"),
        "挡住了，还能看见我吗", "手拿开了，你还在那",
    ),
    RequestedActionSpec(
        "M55", "m55_turing_show_prop", "turing_show_prop", "端起热可可杯展示", "turing_verify",
        False, False,
        ("把杯子拿起来看看", "展示一下杯子", "举起可可杯看看", "端起杯子给我看"),
        ("看看你的杯子", "举一下杯子"),
        "就普通的热可可，刚泡没多久", "杯子里已经凉透了",
        legacy_gesture="sip_cup",
    ),

    # ---- Category 7: 自习室环境交互类 (M56-M61) ----
    RequestedActionSpec(
        "M56", "m56_env_window_action", "env_window_action", "起身关窗与看雨", "environment",
        True, False,
        ("去把窗户关上", "起来关一下窗", "走到窗边看看雨", "去关个窗"),
        ("关一下窗", "去看看窗户"),
        "好，风是有点凉，我起来关一下窗", "窗户关上了，外面没人",
    ),
    RequestedActionSpec(
        "M57", "m57_env_curtain_check", "env_curtain_check", "起身检查后墙窗帘", "environment",
        True, False,
        ("去拉开窗帘看看", "检查一下窗帘后面", "拨开窗帘看一眼", "去看看窗帘"),
        ("拉开窗帘看看", "看下窗帘后面"),
        "窗帘后面就是墙，我去拨开给你看一眼", "看过了，什么都没有",
    ),
    RequestedActionSpec(
        "M58", "m58_env_toggle_lamp", "env_toggle_lamp", "伸手开关台灯", "environment",
        False, False,
        ("关一下台灯", "开关一下台灯", "按一下台灯开关", "把台灯闪一下"),
        ("调一下台灯", "按一下台灯"),
        "试了一下开关，灯没坏", "灭了又亮了",
    ),
    RequestedActionSpec(
        "M59", "m59_env_drink_cocoa", "env_drink_cocoa", "双手捧杯吹凉喝热可可", "environment",
        False, False,
        ("喝口热可可", "端杯子喝口水", "捧着杯子喝一口", "吹一吹喝口水"),
        ("去喝口水吧", "喝口水歇会", "喝一口可可"),
        "嗯，我喝一口润润嗓子，你也喝点水", "喝过了",
        legacy_gesture="sip_cup",
    ),
    RequestedActionSpec(
        "M60", "m60_env_pen_holder_book", "env_pen_holder_book", "整理笔筒与抹平书页", "environment",
        False, False,
        ("整理一下笔筒", "扶一下笔筒", "抹平书页", "理一下桌面书本"),
        ("收拾一下笔筒", "抚平一下书页"),
        "好，把笔筒和卷边捋整齐了", "摆正了",
    ),
    RequestedActionSpec(
        "M61", "m61_env_step_out_door", "env_step_out_door", "起身去门口查看动静", "environment",
        True, False,
        ("去门口看一眼", "去门边听听动静", "走到门口看看走廊", "去看看门锁没锁"),
        ("去门口听听", "看一眼门口"),
        "我去门边听一下，马上回来", "走廊里很安静，没人走动",
    ),

    # ---- Category 8: 越界 / 物理不可能点单兜底类 (M62-M64) ----
    RequestedActionSpec(
        "M62", "m62_fallback_polite_wave_off", "fallback_polite_wave_off", "礼貌摆手婉拒高危动作", "fallback",
        False, False,
        ("后空翻", "前空翻", "劈个叉", "一字马", "倒立洗头", "双手倒立", "空中转体"),
        ("来个劈叉", "翻个跟头", "表演倒立"),
        "这个真不会，屋里这么窄会摔着的", "身体折成那样会断的",
    ),
    RequestedActionSpec(
        "M63", "m63_fallback_awkward_attempt", "fallback_awkward_attempt", "看屏后笨拙比划半拍放弃", "fallback",
        True, True,
        ("铁板桥", "鲤鱼打挺", "街舞头转", "左脚踩右脚上天", "缩骨功"),
        (),
        "啊这个太难了吧，我看眼屏幕试半下", "看了一遍还是不会，差点没站稳",
    ),
    RequestedActionSpec(
        "M64", "m64_fallback_cold_stare_refuse", "fallback_cold_stare_refuse", "停笔冷盯拒演低俗点单", "fallback",
        False, False,
        ("脱件衣服", "脱衣服看看", "擦个边看看", "扭个骚的", "掀一下衣服"),
        (),
        "别开这种玩笑", "你再说一遍试试",
        legacy_react="none", legacy_face="cold_aloof", legacy_uncanny="pen_stop",
    ),

    # ---- Category 9: 奶龙高频标志性 Pose 与捧腹大笑通用兜底系列 (M65-M70) ----
    RequestedActionSpec(
        "M65", "m65_nailoong_belly_laugh", "nailoong_belly_laugh", "奶龙捧腹大笑", "nailoong_meme",
        True, False,
        ("奶龙捧腹大笑", "捧腹大笑", "奶龙大笑", "奶龙狂笑", "拍肚大笑", "笑到拍肚子", "仰天大笑", "哄堂大笑"),
        ("大笑一个", "狂笑一个", "笑一个大的", "奶龙笑"),
        "哈哈哈，肚子都要笑疼了", "好笑吗，我也在笑",
        legacy_react="laugh", legacy_face="gentle_smile",
        high_frequency=True, is_default_fallback=True,
    ),
    RequestedActionSpec(
        "M66", "m66_nailoong_im_nailoong_akimbo", "nailoong_im_nailoong_akimbo", "我是奶龙挺肚叉腰", "nailoong_meme",
        True, False,
        ("我是奶龙", "我才是奶龙", "奶龙叉腰", "奶龙挺肚", "奶龙得意", "变身奶龙"),
        ("学个奶龙", "模仿奶龙", "摆个奶龙pose"),
        "我是奶龙，我才是奶龙", "你猜我是谁",
        legacy_react="smile", legacy_face="gentle_smile",
        high_frequency=True,
    ),
    RequestedActionSpec(
        "M67", "m67_nailoong_starlight_butt_wiggle", "nailoong_starlight_butt_wiggle", "今夜星光闪闪奶龙扭屁股", "nailoong_meme",
        True, False,
        ("今夜星光闪闪", "我爱你的心满满", "奶龙扭屁股", "奶龙摇摆舞", "奶龙跳舞", "星光闪闪舞"),
        ("扭屁股舞", "扭个屁股", "奶龙摇"),
        "就跳两拍，别录屏啊", "跳完了，你还想看吗",
        legacy_react="shy", legacy_face="shy_blush",
        high_frequency=True,
    ),
    RequestedActionSpec(
        "M68", "m68_nailoong_pout_poke_fingers", "nailoong_pout_poke_fingers", "奶龙委屈巴巴鼓腮对手指", "nailoong_meme",
        False, False,
        ("奶龙委屈", "委屈巴巴对手指", "鼓腮对手指", "委屈对手指"),
        ("对手指", "委屈巴巴", "装个委屈", "戳手指"),
        "我又没惹你，别凶我呀", "你不喜欢我这样吗",
        legacy_react="shy", legacy_face="shy_blush",
        high_frequency=True,
    ),
    RequestedActionSpec(
        "M69", "m69_nailoong_fire_breath_roar", "nailoong_fire_breath_roar", "奶龙奶凶鼓腮亮爪喷火", "nailoong_meme",
        True, False,
        ("奶龙喷火", "恶龙咆哮", "嗷呜喷火", "奶凶咆哮", "小恐龙喷火", "奶龙亮爪"),
        ("嗷呜一口", "喷个火看看", "亮爪吓唬"),
        "嗷呜，吓到你没有", "嗷呜",
        legacy_react="smile", legacy_face="gentle_smile",
        high_frequency=True,
    ),
    RequestedActionSpec(
        "M70", "m70_nailoong_pat_tummy_greedy", "nailoong_pat_tummy_greedy", "奶龙摸圆肚拍肚皮打嗝", "nailoong_meme",
        False, False,
        ("奶龙拍肚皮", "奶龙摸肚子", "拍拍圆肚子", "吃饱摸肚子", "干饭奶龙", "摸肚子打嗝"),
        ("拍拍肚皮", "摸摸肚子"),
        "宵夜还没吃呢，肚子都是空的", "已经吃饱了",
        legacy_react="smile", legacy_face="gentle_smile",
        high_frequency=True,
    ),

    # ---- Category 10: 街舞大招与网友高频必点经典舞蹈类（先看旁边屏幕学动作 -> 多通道并行执行，M71-M85 & M109） ----
    RequestedActionSpec(
        "M71", "m71_bboy_thomas_flare", "bboy_thomas_flare_core", "街舞托马斯大回旋", "street_popular_dance",
        True, True,
        ("托马斯大回旋", "托马斯全旋", "托马斯回旋", "街舞托马斯", "地板托马斯", "thomasflare"),
        ("来个托马斯", "做个大回旋"),
        "这动作太夸张了，我看眼旁边屏幕试试", "转完了，地有点凉",
        parallel_channels=2,
        breakdown_steps=("① 摇滚步拧身下潜左掌撑地", "② 双掌交替撑地分腿圆周回旋", "③ 推地收腿起身B-girl抱臂定格"),
    ),
    RequestedActionSpec(
        "M72", "m72_bboy_windmill_freeze", "bboy_windmill_freeze_core", "街舞大风车接单手定格Freeze", "street_popular_dance",
        True, True,
        ("街舞大风车", "大风车定格", "单手大风车", "地板大风车", "街舞风车", "nikefreeze", "babyfreeze", "单手定格", "街舞freeze"),
        ("来个大风车", "做个freeze", "街舞定格"),
        "太难了，我盯着旁边屏幕试一下啊", "撑住了，你看稳不稳",
        parallel_channels=2,
        breakdown_steps=("① 旋身下潜螺旋风车扫腿", "② 单手撑地空中斜踢Nike定格", "③ 推地弹起收势站稳"),
    ),
    RequestedActionSpec(
        "M73", "m73_bboy_toprock_6step", "bboy_toprock_6step_core", "街舞摇滚步接地板六步", "street_popular_dance",
        True, True,
        ("摇滚步", "地板六步", "街舞六步", "toprock", "6step", "sixstep", "bboy地板动作", "breaking地板步"),
        ("跳段breaking", "来段bboy", "跳个街舞地板"),
        "地板动作我没练过，看眼旁边屏幕学两步", "六步踩完了",
        parallel_channels=2,
        breakdown_steps=("① 左右交叉摇滚步开胸甩腕", "② 下潜换手撑地环绕地板六步", "③ 弹起起身指镜头Battle定格"),
    ),
    RequestedActionSpec(
        "M74", "m74_hiphop_locking_point", "chan_lower_body", "街舞Locking锁舞指人", "street_popular_dance",
        True, True,
        ("锁舞", "locking", "锁舞指人", "绕腕锁舞", "街舞locking"),
        ("跳段街舞", "来段hiphop", "跳个街舞"),
        "这动作手脚挺绕的，我看眼旁边屏幕学两拍", "指到你了，别走神",
        parallel_channels=5,
        breakdown_steps=("① 律动弹膝+双腕高举绕环Twirl", "② 阔步沉胯+耸肩架肘急停Lock", "③ 左叉腰+右食指卡点暴指镜头Point"),
    ),
    RequestedActionSpec(
        "M75", "m75_street_waacking_vogue", "chan_lower_body", "街舞Waacking甩手接Vogue画框", "street_popular_dance",
        True, True,
        ("甩手舞", "waacking", "voguing", "vogue画框", "脸部画框舞", "超模折手舞", "折手舞"),
        ("跳个vogue", "甩手画框"),
        "等一下，我看眼旁边屏幕怎么比那个手势", "框住我的脸了吗",
        parallel_channels=5,
        breakdown_steps=("① 拧腰摆胯+双臂高速过顶甩手Waack", "② 顶胯急停+上下错层Vogue脸部画框"),
    ),
    RequestedActionSpec(
        "M76", "m76_hiphop_dab_groove", "chan_lower_body", "街舞律动接经典Dab定格", "street_popular_dance",
        True, True,
        ("dab定格", "街舞dab", "做个dab", "比个dab", "斜指掩面dab"),
        ("来个dab", "摆个dab"),
        "这个我知道，看眼旁边屏幕确认下姿势", "低头挡住了",
        parallel_channels=5,
        breakdown_steps=("① 街舞交叉踏步摇摆蓄势", "② 深弓步沉身+低头掩面斜举手臂Dab定格"),
    ),
    RequestedActionSpec(
        "M77", "m77_kpop_body_wave_groove", "chan_lower_body", "韩舞女团S型BodyWave波浪", "street_popular_dance",
        True, True,
        ("bodywave", "胸腹波浪", "身体波浪舞", "韩舞女团舞", "女团扭胯舞", "s型bodywave", "kpop女团舞"),
        ("跳段女团舞", "跳个韩舞", "扭个波浪"),
        "女团舞我不太会，看眼旁边屏幕试一下", "跳完了，别笑我",
        legacy_react="shy", legacy_face="shy_blush",
        parallel_channels=5,
        breakdown_steps=("① 胸腔前顶向骨盆传导S型BodyWave", "② 侧顶胯叉腰+单手比耶营业定格"),
    ),
    RequestedActionSpec(
        "M78", "m78_ballet_pirouette_swan", "chan_lower_body", "芭蕾天鹅臂踮脚旋转与四小天鹅", "street_popular_dance",
        True, True,
        ("四小天鹅", "天鹅湖芭蕾", "芭蕾转圈", "芭蕾舞步", "踮脚芭蕾", "天鹅臂芭蕾"),
        ("跳段芭蕾", "跳个天鹅湖", "来个芭蕾"),
        "好久没转过圈了，我看眼旁边屏幕找下感觉", "转完一圈站稳了",
        parallel_channels=5,
        breakdown_steps=("① 踮脚尖五位碎步+头顶花冠天鹅臂", "② 右足吸腿原地360度芭蕾旋转", "③ 双臂如天鹅羽翼轻颤展开致礼"),
    ),
    RequestedActionSpec(
        "M79", "m79_latin_tango_rose_pose", "chan_lower_body", "拉丁扭胯接探戈甩头定格", "street_popular_dance",
        True, True,
        ("拉丁舞", "探戈甩头", "伦巴扭胯", "探戈舞步", "恰恰扭胯", "拉丁探戈"),
        ("跳段探戈", "跳个拉丁", "来段恰恰"),
        "等我瞄一眼旁边屏幕，学一下最后那个甩头", "甩头那一下看清了吗",
        parallel_channels=5,
        breakdown_steps=("① 拉丁8字扭胯+单臂高扬绕花", "② 探戈大弓步反弓+戏剧性甩头定格"),
    ),
    RequestedActionSpec(
        "M80", "m80_xinjiang_neck_slide", "chan_lower_body", "新疆舞锁肩移颈与翻腕托盘手", "street_popular_dance",
        True, True,
        ("新疆舞", "新疆移颈", "动脖子舞", "维吾尔族舞", "歪脖子新疆舞", "移颈翻腕"),
        ("动一下脖子", "表演动脖子", "移个脖子"),
        "脖子好难单独动，我看眼旁边屏幕试试", "脖子动起来了，肩没晃吧",
        parallel_channels=5,
        breakdown_steps=("① 双肩锁平+头颈左右卡点移颈+翻腕托盘手", "② 托腕轻快旋转一周定格移颈微笑"),
    ),
    RequestedActionSpec(
        "M81", "m81_dunhuang_flying_pipa", "chan_lower_body", "敦煌飞天三道弯反弹琵琶", "street_popular_dance",
        True, True,
        ("反弹琵琶", "敦煌飞天", "敦煌舞", "三道弯飞天", "飞天琵琶舞"),
        ("跳段古典舞", "来个敦煌", "跳个飞天"),
        "手要背到后面去是吧，我看眼屏幕比划一下", "背在后面也能弹",
        parallel_channels=5,
        breakdown_steps=("① 双手兰花指胸前旋腕起势", "② 单腿后勾三道弯S曲线+肩后反弹琵琶"),
    ),
    RequestedActionSpec(
        "M82", "m82_social_shake_laser_rain", "chan_lower_body", "社会摇与激光雨高频卡点", "street_popular_dance",
        True, True,
        ("社会摇", "激光雨", "精神小伙摇", "卡点社会摇", "激光雨摇摆"),
        ("摇一段社会摇", "来段激光雨"),
        "这个手脚好快，我看眼旁边屏幕跟两拍", "摇完了，胳膊好酸",
        parallel_channels=5,
        breakdown_steps=("① 高频摆胯+双臂斜向交替切拍激光雨", "② 花手收拍+指镜头卡点收尾"),
    ),
    RequestedActionSpec(
        "M83", "m83_jile_jingtu_butterfly_step", "chan_lower_body", "极乐净土蝴蝶步与花魁扇手", "street_popular_dance",
        True, True,
        ("极乐净土", "极乐净土蝴蝶步", "花魁蝴蝶步", "宅舞极乐净土", "血洗b站宅舞"),
        ("跳个宅舞", "来段极乐净土"),
        "这个步子挺绕的，我看眼旁边屏幕学一下", "脚步没乱吧",
        legacy_react="shy", legacy_face="shy_blush",
        parallel_channels=5,
        breakdown_steps=("① 左右交替内扣蝴蝶步+花魁双腕翻扇", "② 旋身360度兰花指绽放定格"),
    ),
    RequestedActionSpec(
        "M84", "m84_zombie_thriller_dance", "chan_lower_body", "迈克尔僵尸舞Thriller", "street_popular_dance",
        True, True,
        ("僵尸舞", "迈克尔僵尸舞", "thriller舞", "战栗僵尸舞", "植物大战僵尸舞"),
        ("学个僵尸跳", "跳个僵尸"),
        "我看眼旁边屏幕，学一下那个僵尸举手的样子", "像不像",
        parallel_channels=5,
        breakdown_steps=("① 耸肩弓背双举僵爪+向左僵直重踏横移", "② 双爪卡点抽动+向右僵直重踏横移逼近"),
    ),
    RequestedActionSpec(
        "M85", "m85_dorm_hoodie_happy_dance", "chan_lower_body", "宿舍盯屏跟跳破功快乐舞", "street_popular_dance",
        True, True,
        ("宿舍快乐舞", "宿舍盯屏舞", "宿舍破功舞", "偷拍破防舞", "卫衣宿舍舞", "盯屏跟跳舞", "破功蹲防舞"),
        ("跳个宿舍舞", "来段宿舍跟跳"),
        "我盯着旁边屏幕跟着跳啊，你别偷拍我", "看见你在拍我了，别看",
        legacy_react="shy", legacy_face="shy_blush",
        parallel_channels=5,
        breakdown_steps=(
            "① 侧身半蹲盯屏+过顶双拳交替拉绳捣锤",
            "② 收肘胸前小碎拳搓摇+沉胯垂臂下摆蓄力",
            "③ 双臂冲顶大开合45度斜上欢快波浪挥舞",
            "④ 撤肘回胸错位架拳+鼻前双手合拢聚拍",
            "⑤ 猛转头对镜头咧嘴灿笑+左高举右横摆",
            "⑥ 绷不住破功垂手+背身抱头害羞深蹲躲镜头",
        ),
    ),

    # ---- Category 11: 《新宝岛》全系列专题舞蹈（原版菱形步 + 猛男C位甩肚 + 仙人指路/狒狒挠头 + 秦王扫六合/龙卷风 + 全套串烧，M86-M90） ----
    RequestedActionSpec(
        "M86", "m86_shin_takarajima_diamond_step", "chan_lower_body", "原版新宝岛复古菱形舞步", "shin_takarajima_series",
        True, True,
        ("原版新宝岛", "鱼韵新宝岛", "新宝岛菱形步", "新宝岛啦啦队", "新宝岛复古跨步", "shintakarajima原版"),
        ("跳个菱形步",),
        "原版的步子挺有意思，我看眼旁边屏幕踩两拍", "一二三四，跨完了",
        parallel_channels=5,
        breakdown_steps=(
            "① 四拍复古菱形跨步+左高右低啦啦队斜线臂",
            "② 反向循环菱形回踏+右高左低啦啦队斜线臂",
            "③ 双臂齐举过顶复古摇摆收拍",
        ),
    ),
    RequestedActionSpec(
        "M87", "m87_mengnan_shin_takarajima_c_debut", "chan_lower_body", "猛男版新宝岛C位死盯甩肚舞", "shin_takarajima_series",
        True, True,
        ("猛男版新宝岛", "猛男新宝岛", "新宝岛猛男", "猛男跳舞", "c位猛男", "猛男甩肚", "菲律宾猛男舞"),
        ("学个猛男跳",),
        "这个是不是要板着脸跳，我看眼屏幕忍住不笑", "我没笑，盯紧了吗",
        legacy_react="none", legacy_face="neutral_focus",
        parallel_channels=5,
        breakdown_steps=(
            "① 面无表情板着脸直视镜头+岔腿马步鼓点顶胯甩肚",
            "② 直视镜头不眨眼+双臂交替猛男划船寸劲拳",
            "③ 阔步压迫锁肩+单手笔直指向镜头",
        ),
    ),
    RequestedActionSpec(
        "M88", "m88_shin_takarajima_xianren_baboon", "chan_lower_body", "猛男新宝岛随风摇摆接仙人指路与猩猩摸头", "shin_takarajima_series",
        True, True,
        ("仙人指路", "狒狒挠头", "猩猩摸头", "新宝岛仙人指路", "新宝岛狒狒挠头", "双臂过顶随风摇摆"),
        ("表演挠头摇摆", "表演摸头压腿"),
        "名字怎么这么怪，我看眼旁边屏幕学两下", "压腿摸头跳完了，腿好酸",
        legacy_react="none", legacy_face="neutral_focus",
        parallel_channels=5,
        breakdown_steps=(
            "① 双臂举过头顶随风摇摆：宽步晃胯+双臂平行柔弧过顶同步左右摇摆",
            "② 仙人指路与猩猩摸头(第1-2拍)：68cm相扑侧压腿+一臂侧平伸直另一臂圆弧摸头顶对调",
            "③ 仙人指路与猩猩摸头(第3-4拍)：左右深压弓步双脉冲+过顶圆弧丝滑换手摸头死盯镜头",
        ),
    ),
    RequestedActionSpec(
        "M89", "m89_shin_takarajima_qinwang_tornado", "chan_lower_body", "猛男新宝岛秦王扫六合与龙卷风摧毁停车场", "shin_takarajima_series",
        True, True,
        ("秦王扫六合", "龙卷风摧毁停车场", "新宝岛龙卷风", "猛男solo", "猛男横扫千军"),
        ("来个龙卷风转圈",),
        "名字一个比一个离谱，我看眼屏幕怎么转圈", "停车场还在吗",
        legacy_react="none", legacy_face="neutral_focus",
        parallel_channels=5,
        breakdown_steps=(
            "① 秦王扫六合：沉胯拧腰+双臂大幅水平横扫",
            "② 龙卷风摧毁停车场：双臂风车抡圆360度旋风转体",
            "③ 旋风急停叉腰死盯镜头霸气定格",
        ),
    ),
    RequestedActionSpec(
        "M90", "m90_shin_takarajima_grand_medley", "chan_lower_body", "新宝岛全套王牌名场面大串烧", "shin_takarajima_series",
        True, True,
        ("新宝岛", "跳一段新宝岛", "新宝岛串烧", "完整版新宝岛", "新宝岛全套", "宝岛舞"),
        ("来段宝岛", "跳个宝岛"),
        "整套连起来好长啊，我盯着旁边屏幕跳一遍", "整套跳完了，给你们比个心",
        parallel_channels=5,
        breakdown_steps=(
            "① 原版新宝岛四拍复古菱形跨步+斜线啦啦队臂",
            "② 猛男C位灵魂死盯+鼓点甩肚划船卡点拳",
            "③ 68cm相扑侧弓步压腿+一臂侧平仙人指路另一臂圆弧猩猩摸头交替",
            "④ 龙卷风旋身360度接破亿猛男双手比心ThankYou",
        ),
    ),

    # ---- Category 12: 《堡垒之夜 Fortnite》全套18项殿堂级舞蹈与嘲讽/胜利动作系列 (M91-M108) ----
    RequestedActionSpec(
        "M91", "m91_fn_default_dance_moves", "chan_lower_body", "堡垒之夜默认舞DanceMoves", "fortnite_suite",
        True, True,
        ("堡垒之夜默认舞", "堡垒默认舞", "defaultdance", "dancemoves", "turkdance", "堡垒之夜经典舞"),
        ("跳个默认舞", "跳段堡垒之夜"),
        "我看眼旁边屏幕，跟着拍手摇两下试试", "最后那一下拍手听见了吗",
        parallel_channels=5,
        breakdown_steps=(
            "① 响亮拍掌起势+双前臂胸前滚筒翻摇",
            "② 阔步沉胯+胸前错层抱臂歪头急停",
            "③ 右指斜刺苍穹滑踏+拍掌利落收拍",
        ),
    ),
    RequestedActionSpec(
        "M92", "m92_fn_floss_dance", "chan_lower_body", "堡垒之夜牙线舞Floss", "fortnite_suite",
        True, True,
        ("牙线舞", "floss舞", "flossdance", "背包男孩舞", "甩手牙线舞", "堡垒牙线舞"),
        ("跳个floss", "甩个牙线"),
        "手和胯反着甩好容易顺拐，我看眼屏幕找下拍子", "胳膊差点拧成麻花",
        legacy_react="none", legacy_face="neutral_focus",
        parallel_channels=5,
        breakdown_steps=(
            "① 冷脸死盯+骨盆与双拳180度反相前后扫胯",
            "② 二倍频高速狂暴牙线抽拉冲刺",
        ),
    ),
    RequestedActionSpec(
        "M93", "m93_fn_orange_justice", "chan_lower_body", "堡垒之夜橙色正义OrangeJustice", "fortnite_suite",
        True, True,
        ("橙色正义", "orangejustice", "橙衣男孩舞", "堡垒橙色正义"),
        ("跳个橙色正义",),
        "这手脚甩得好疯，我看眼旁边屏幕试一下", "甩完了，头有点晕",
        parallel_channels=5,
        breakdown_steps=(
            "① 内扣扭膝高频弹跳+胸前拍掌外甩腕",
            "② 橡胶腿狂弹+左右臂一冲顶一扫膝反相狂甩",
        ),
    ),
    RequestedActionSpec(
        "M94", "m94_fn_take_the_l", "chan_lower_body", "堡垒之夜嘲讽L舞TakeTheL", "fortnite_suite",
        True, True,
        ("takethel", "take the l", "额头比l", "嘲讽l舞", "堡垒l舞", "比个l嘲讽"),
        ("来个l舞",),
        "是你让我比的啊，我看眼旁边屏幕怎么跳", "这可不算我骂人",
        parallel_channels=5,
        breakdown_steps=(
            "① 右手额头高比L字+左叉腰+左右甩小腿欢跳",
            "② 持续额前亮L字歪头得意蹦跳嘲讽",
        ),
    ),
    RequestedActionSpec(
        "M95", "m95_fn_get_griddy", "chan_lower_body", "堡垒之夜眼镜步GetGriddy", "fortnite_suite",
        True, True,
        ("getgriddy", "griddy", "眼镜步", "捂眼眼镜舞", "堡垒眼镜舞", "比眼镜跳"),
        ("跳个griddy",),
        "先往后甩手再比眼镜对吧，我看眼屏幕试试", "透过手指缝也能看清你",
        parallel_channels=5,
        breakdown_steps=(
            "① 弓身脚跟交替前点碎步+双臂向后大幅甩荡",
            "② 双手齐举眼前比出OK小眼镜+脚跟弹跳点头",
        ),
    ),
    RequestedActionSpec(
        "M96", "m96_fn_hype_shoot", "chan_lower_body", "堡垒之夜锤手跳HypeShoot", "fortnite_suite",
        True, True,
        ("hype舞", "shoot舞", "shootdance", "单脚锤手跳", "堡垒锤手舞", "踢腿砸锤舞"),
        ("跳个hype", "跳个shoot"),
        "单脚跳还要一边挥拳，我看眼旁边屏幕找下拍子", "单脚跳得小腿好酸",
        parallel_channels=5,
        breakdown_steps=(
            "① 左足单脚弹跳右腿前踢+右拳同步向下猛力砸锤",
            "② 加速二连砸锤踢腿+指镜头定格",
        ),
    ),
    RequestedActionSpec(
        "M97", "m97_fn_best_mates", "chan_lower_body", "堡垒之夜好哥们舞BestMates", "fortnite_suite",
        True, True,
        ("bestmates", "好哥们舞", "好朋友摆臂舞", "堡垒好哥们", "彩虹摆臂踢腿舞"),
        ("跳个好哥们",),
        "这个看起来好开心，我看眼旁边屏幕学两步", "甩起来确实挺解压的",
        parallel_channels=5,
        breakdown_steps=(
            "① 左右欢快侧踢踏步+双臂平行彩虹大横摆",
            "② 加大摆幅欢快摇摆+比耶营业收拍",
        ),
    ),
    RequestedActionSpec(
        "M98", "m98_fn_fresh_carlton", "chan_lower_body", "堡垒之夜卡尔顿舞Fresh", "fortnite_suite",
        True, True,
        ("卡尔顿舞", "carlton舞", "fresh舞", "堡垒fresh", "新鲜王子舞"),
        ("跳个卡尔顿",),
        "我看眼旁边屏幕，跟着晃两步试试", "拍子踩准了吧",
        parallel_channels=5,
        breakdown_steps=(
            "① 左右宽幅迈步顶胯+双臂同步左右高荡响指",
            "② 轻快旋身360度接复古摇摆灿笑收尾",
        ),
    ),
    RequestedActionSpec(
        "M99", "m99_fn_billy_bounce", "chan_lower_body", "堡垒之夜比利弹跳步BillyBounce", "fortnite_suite",
        True, True,
        ("billybounce", "比利弹跳", "比利摇摆步", "堡垒比利舞"),
        ("跳个比利弹跳",),
        "腿要很放松地扭来扭去，我看眼旁边屏幕学两拍", "膝盖都要扭软了",
        parallel_channels=5,
        breakdown_steps=(
            "① 松弛扭膝高频弹跳+双臂腰胸自由交替甩摆",
            "② 交叉滑踏+胸前错层抱臂酷飒收拍",
        ),
    ),
    RequestedActionSpec(
        "M100", "m100_fn_boogie_down", "chan_lower_body", "堡垒之夜复古迪斯科BoogieDown", "fortnite_suite",
        True, True,
        ("boogiedown", "堡垒迪斯科", "迪斯科指天舞", "复古boogie"),
        ("跳段迪斯科", "来个迪斯科"),
        "很复古的那种迪斯科对吧，我看眼屏幕跳两拍", "指完天转回来了",
        parallel_channels=5,
        breakdown_steps=(
            "① 8字迪斯科顶胯+右食指冲天左叉腰",
            "② 反向顶胯切换+左食指冲天右叉腰",
            "③ 迪斯科360度转圈接叉腰指镜头",
        ),
    ),
    RequestedActionSpec(
        "M101", "m101_fn_squat_kick_pony", "chan_lower_body", "堡垒之夜骑小马接哥萨克蹲踢", "fortnite_suite",
        True, True,
        ("哥萨克蹲踢", "斯拉夫蹲踢", "squatkick", "ridethepony", "骑小马舞", "堡垒蹲踢"),
        ("来个蹲踢", "跳个骑小马"),
        "先骑马再蹲着踢腿也太累了，我看眼屏幕试一下", "蹲着踢腿真的好费膝盖",
        parallel_channels=5,
        breakdown_steps=(
            "① 骑小马：马步颠簸弹跳+左握缰绳右挥头顶套马索",
            "② 哥萨克蹲踢：胸前抱臂沉胯深蹲+左右脚跟交替前踢",
        ),
    ),
    RequestedActionSpec(
        "M102", "m102_fn_crowning_achievement", "chan_lower_body", "堡垒之夜亮胜利皇冠CrowningAchievement", "fortnite_suite",
        True, True,
        ("亮皇冠", "胜利皇冠", "吃鸡皇冠", "crowningachievement", "展示皇冠", "堡垒皇冠"),
        ("亮个皇冠",),
        "假装手上托着吃鸡皇冠垫子给你看一眼", "今晚这一把算我赢",
        parallel_channels=5,
        breakdown_steps=(
            "① 双掌平托空气丝绒垫向镜头庄重亮出胜利皇冠",
            "② 左手托垫+右手高竖第一名食指骄傲炫耀胜场",
        ),
    ),
    RequestedActionSpec(
        "M103", "m103_fn_laugh_it_up", "chan_lower_body", "堡垒之夜驴笑嘲讽LaughItUp", "fortnite_suite",
        True, False,
        ("驴笑嘲讽", "laughitup", "堡垒驴笑", "指人狂笑嘲讽", "嘲讽大笑"),
        ("来个驴笑",),
        "哈哈哈，你刚才是不是空枪了", "笑完嗓子都有点哑",
        legacy_react="laugh", legacy_face="gentle_smile",
        parallel_channels=5,
        breakdown_steps=(
            "① 大幅后仰捧肚+右手指着对面无情仰头狂笑",
            "② 笑到弯腰跺脚+左手捧腹右手抹笑泪喘气",
        ),
    ),
    RequestedActionSpec(
        "M104", "m104_fn_t_pose", "chan_lower_body", "堡垒之夜统治级T字定格TPose", "fortnite_suite",
        True, False,
        ("tpose", "t-pose", "摆个t字", "统治t字", "t字定格", "压迫感t字"),
        ("来个t字",),
        "站直平举一动不动是吧，看谁先眨眼", "手举平还挺累的",
        legacy_react="none", legacy_face="neutral_focus",
        parallel_channels=5,
        breakdown_steps=(
            "① 咔哒并步立正+双臂180度水平笔直展开成标准T字",
            "② 全身静止不眨眼+双臂平举直视镜头",
        ),
    ),
    RequestedActionSpec(
        "M105", "m105_fn_infinite_dab", "chan_lower_body", "堡垒之夜无限连环Dab", "fortnite_suite",
        True, True,
        ("无限dab", "infinitedab", "连环dab", "左右连环dab", "高速dab"),
        ("来个无限dab",),
        "左右来回连着甩是吧，我看眼屏幕跟一下", "连甩三下脖子都快闪了",
        parallel_channels=5,
        breakdown_steps=(
            "① 深沉胯右臂掩额+左臂斜射苍穹高速Dab",
            "② 弹起换边左臂掩额+右臂反向斜射苍穹Dab",
            "③ 三连极速换边终极深弓步Dab定格",
        ),
    ),
    RequestedActionSpec(
        "M106", "m106_fn_make_it_rain", "chan_lower_body", "堡垒之夜撒钱动作MakeItRain", "fortnite_suite",
        True, False,
        ("makeitrain", "撒钱动作", "堡垒撒钱", "撒钞票", "漫天撒钱"),
        ("表演撒钱", "撒个钱看看"),
        "拿草稿纸当钞票给你撒两把", "撒完了，记得帮我捡回来",
        parallel_channels=5,
        breakdown_steps=(
            "① 左掌托钞+右手连续四连拍高速前搓漫天撒钱",
            "② 双臂高扬漫天抛洒+叉腰比耶得意收尾",
        ),
    ),
    RequestedActionSpec(
        "M107", "m107_fn_slow_clap_salute", "chan_lower_body", "堡垒之夜阴阳慢鼓掌接敬礼", "fortnite_suite",
        True, False,
        ("慢鼓掌", "slowclap", "阴阳鼓掌", "嘲讽慢拍手", "战术敬礼", "堡垒敬礼"),
        ("给我敬个礼", "行个军礼"),
        "慢悠悠给你鼓三下掌，再敬个礼", "礼毕",
        parallel_channels=5,
        breakdown_steps=(
            "① 半眯眼歪头冷视+极其缓慢重拍三下阴阳慢鼓掌",
            "② 并步立正挺胸+右手眉弓标准战术敬礼定格",
        ),
    ),
    RequestedActionSpec(
        "M108", "m108_fn_waterworks_jubilation", "chan_lower_body", "堡垒之夜假哭抹泪秒变狂喜欢呼", "fortnite_suite",
        True, False,
        ("waterworks", "jubilation", "假哭抹泪", "堡垒假哭", "举手狂喜欢呼", "假哭变欢呼"),
        ("装哭一个", "举手欢呼一个"),
        "呜呜装哭两秒，骗你的其实开心得很", "变脸够快吧",
        parallel_channels=5,
        breakdown_steps=(
            "① 假哭Waterworks：低头缩肩双手轮流揉眼角假装呜咽",
            "② 狂喜Jubilation：瞬间抬头灿笑+双拳冲天高频碎步欢呼",
        ),
    ),
    RequestedActionSpec(
        "M109", "m109_ape_scratch_head_groove", "ape_scratch_head_groove", "猛男新宝岛猩猩摸头相扑压腿律动", "street_popular_dance",
        True, True,
        ("猩猩挠头", "猩猩摸头", "大猩猩挠头", "猴子挠头", "猿猴挠头", "猩猩律动", "学猩猩挠头"),
        ("挠头摆胯", "学猴子跳", "摸头压腿"),
        "怎么老点这种怪动作，我看眼旁边屏幕学两下", "摸完头了，你在笑什么",
        parallel_channels=1,
        breakdown_steps=(
            "① 68cm超宽相扑侧弓步第1-2拍压腿+一臂侧平微扬伸直另一臂圆弧摸头交替",
            "② 相扑侧弓步第3-4拍双脉冲深压腿+过顶圆弧丝滑换手猩猩摸头死盯镜头",
            "③ 收臂并步立正平顺归位",
        ),
    ),
)

ACTION_CATALOG_70 = ACTION_CATALOG_64
ACTION_CATALOG_84 = ACTION_CATALOG_64
ACTION_CATALOG_85 = ACTION_CATALOG_64
ACTION_CATALOG_90 = ACTION_CATALOG_64
ACTION_CATALOG_108 = ACTION_CATALOG_64
ACTION_CATALOG_109 = ACTION_CATALOG_64
DEFAULT_FALLBACK_ACTION_ID = "m65_nailoong_belly_laugh"

PEN_HOLDER_ACTION_SPECS: tuple[RequestedActionSpec, ...] = (
    RequestedActionSpec(
        "A01", "a01_act1_return_knock_holder_spill", "play_clip", "拉椅回座碰桌震倒笔筒旧笔滚出桌沿", "pen_holder_suite",
        False, False,
        ("回座撞倒笔筒", "拉椅撞桌震倒笔筒", "膝盖碰桌震倒笔筒", "旧黄笔滚出桌沿"),
        (),
        "呀，拉椅子不小心撞到桌子把笔筒碰倒了", "笔筒倒了，那支黄色的笔滚去你那边了",
        legacy_react="surprised", legacy_face="surprised_small",
        clip_name="act1_return_knock_holder_spill",
    ),
    RequestedActionSpec(
        "A02", "a02_hold_hands_out_wait_and_catch", "play_clip", "微倾捧手等笔并柔和缓冲接住", "pen_holder_suite",
        False, False,
        ("捧手等笔接笔", "双手捧着接笔", "递回旧圆珠笔"),
        (),
        "谢谢你帮我捡回来，接稳啦", "接到了，还是温的",
        legacy_react="smile", legacy_face="warm_smile",
        clip_name="hold_hands_out_wait_and_catch",
    ),
    RequestedActionSpec(
        "A03", "a03_upright_holder_pick_one_by_one", "env_pen_holder_book", "扶正笔筒逐支捡回散落笔并抹平书页", "pen_holder_suite",
        False, False,
        ("逐支把笔捡回笔筒", "一支一支捡笔插回笔筒", "扶起笔筒逐支收笔"),
        (),
        "我把笔筒扶好，一支支收回去", "一支接一支，全都收进笔筒了",
        legacy_react="nod", legacy_face="soft_smile",
        clip_name="upright_holder_pick_one_by_one",
    ),
    RequestedActionSpec(
        "A04", "a04_uncaught_pen_fade_to_blackout", "play_clip", "未接到笔笑意消退撤手归位", "pen_holder_suite",
        False, False,
        ("没接到笔笑意消退", "等不到递笔撤手"),
        (),
        "没捡到也没关系，我拿备用笔写", "不还给我吗，那我自己收好",
        legacy_react="none", legacy_face="neutral_focus",
        clip_name="uncaught_pen_fade_to_blackout",
    ),
    RequestedActionSpec(
        "A05", "a05_startle_knock_holder_scramble", "play_clip", "惊颤碰倒笔筒手忙脚乱双掌按桌拦笔", "pen_holder_suite",
        False, False,
        ("惊颤碰倒笔筒拦笔", "手忙脚乱按桌拦笔"),
        (),
        "吓我一跳，差点全滚下桌子了", "手滑碰倒了，已经按住了",
        legacy_react="surprised", legacy_face="shy",
        clip_name="startle_knock_holder_scramble",
    ),
    RequestedActionSpec(
        "A06", "a06_tease_tip_pen_holder", "play_clip", "盯镜头挑逗式推倒共享笔筒", "pen_holder_suite",
        False, False,
        ("故意推倒笔筒", "挑逗推倒笔筒看看"),
        (),
        "又不是故意的，我马上捡起来", "再推倒一次，你还会帮我捡吗",
        legacy_react="tilt", legacy_face="curious",
        clip_name="tease_tip_pen_holder",
    ),
    RequestedActionSpec(
        "A07", "a07_reconnect_cold_snatch_insert", "play_clip", "重连后零笑意单右手冷漠夺笔插回", "pen_holder_suite",
        False, False,
        ("冷漠单手夺笔插回", "重连夺回旧圆珠笔"),
        (),
        "拿回来了，继续做题", "这支笔本来就不该离开桌子",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="stare",
        clip_name="reconnect_cold_snatch_insert",
    ),
    RequestedActionSpec(
        "A08", "a08_provoke_fake_drop_pen_refuse", "play_clip", "悬于桌沿假装松手丢笔又猛捏紧插回", "pen_holder_suite",
        False, False,
        ("假装丢笔又捏紧插回", "桌沿悬笔假装松手"),
        (),
        "骗你的，怎么可能真扔掉", "差一点就松手了，你刚才紧张了吗",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="stare",
        clip_name="provoke_fake_drop_pen_refuse",
    ),
)

CUTE_DAILY_ACTION_SPECS: tuple[RequestedActionSpec, ...] = (
    RequestedActionSpec(
        "B01", "b01_welcome_pause_tuck_wave", "play_clip", "停笔拢发收肘浅笑挥手迎客", "cute_daily",
        False, False,
        ("停笔拢发挥手迎客", "收肘浅笑打招呼"),
        (),
        "晚上好呀，找个舒服的位置一起自习吧", "你来了，坐吧",
        legacy_react="wave", legacy_face="soft_smile", legacy_gesture="wave_small",
        clip_name="welcome_pause_tuck_wave",
    ),
    RequestedActionSpec(
        "B02", "b02_pen_spin_fumble_cute_save", "play_clip", "转笔打滑微惊双手合捧救场", "cute_daily",
        False, False,
        ("转笔打滑双手接住", "转笔失误救场看看"),
        (),
        "差点飞出去，好险接住了", "笔差点掉了，还好手快",
        legacy_react="shy", legacy_face="shy",
        clip_name="pen_spin_fumble_cute_save",
    ),
    RequestedActionSpec(
        "B03", "b03_erase_blow_sweep_crumbs", "play_clip", "擦字俯身轻吹橡皮屑并拂净书页", "cute_daily",
        False, False,
        ("吹橡皮屑拂干净书页", "擦掉错字吹吹橡皮屑"),
        (),
        "这一行抄错了，擦干净重写", "擦掉了，纸面干净了",
        legacy_react="nod", legacy_face="neutral_focus",
        clip_name="erase_blow_sweep_crumbs",
    ),
    RequestedActionSpec(
        "B04", "b04_sip_cocoa_cup_both_hands", "play_clip", "双手捧热可可吹气闭眼暖饮", "cute_daily",
        False, False,
        ("双手捧杯吹气喝可可", "捧着热可可吹吹再喝"),
        (),
        "还有点烫，吹两下再喝一口", "可可快凉透了，还是喝一口吧",
        legacy_react="smile", legacy_face="warm_smile", legacy_gesture="sip_cup",
        clip_name="sip_cocoa_cup_both_hands",
    ),
    RequestedActionSpec(
        "B05", "b05_chin_rest_lip_tap_ponder", "play_clip", "左手托腮思考右手笔帽轻叩下唇", "cute_daily",
        False, False,
        ("左手托腮笔帽点唇思考", "托腮敲嘴唇想题"),
        (),
        "让我想想下一步怎么写", "刚才走神想事情去了",
        legacy_react="think", legacy_face="thinking", legacy_gesture="pen_to_chin",
        clip_name="chin_rest_lip_tap_ponder",
    ),
    RequestedActionSpec(
        "B06", "b06_tuck_hair_pearl_pin", "play_clip", "避开右鬓珍珠发卡轻柔拢发至耳后", "cute_daily",
        False, False,
        ("避开发卡拢头发到耳后", "别碰珍珠发卡理一下鬓发"),
        (),
        "头发老滑下来挡视线，我别一下", "发卡还在，没松",
        legacy_react="shy", legacy_face="soft_smile", legacy_gesture="hair_tuck",
        clip_name="tuck_hair_pearl_pin",
    ),
    RequestedActionSpec(
        "B07", "b07_phone_touch_peek_mute", "play_clip", "视线先行轻点手机亮屏瞥看静音", "cute_daily",
        False, False,
        ("点亮桌角手机看一眼静音", "瞄一眼手机点静音"),
        (),
        "看眼时间，把手机按回静音免得吵", "手机没新消息，还是老时间",
        legacy_react="nod", legacy_face="neutral_focus",
        clip_name="phone_touch_peek_mute",
    ),
    RequestedActionSpec(
        "B08", "b08_stifle_yawn_pat_cheeks", "play_clip", "掩口憋住小哈欠后双掌轻拍两颊提神", "cute_daily",
        False, False,
        ("捂嘴憋哈欠拍拍脸提神", "憋个小哈欠拍两下脸"),
        (),
        "有点犯困，拍两下脸清醒一下", "不困，拍两下就好了",
        legacy_react="shy", legacy_face="sleepy", legacy_gesture="rub_eyes",
        clip_name="stifle_yawn_pat_cheeks",
    ),
    RequestedActionSpec(
        "B09", "b09_danmaku_glance_shy_nod", "play_clip", "视线扫副屏微挑眉矜持双点头回应", "cute_daily",
        False, False,
        ("扫眼弹幕矜持点两下头", "看副屏弹幕弯眼双点头"),
        (),
        "嗯嗯，看到你发的弹幕啦", "看见了，我记着呢",
        legacy_react="nod", legacy_face="soft_smile", legacy_gesture="nod_double",
        clip_name="danmaku_glance_shy_nod",
    ),
    RequestedActionSpec(
        "B10", "b10_notebook_page_turn_smooth", "play_clip", "提笔让位左手翻页并沿中缝抹平", "cute_daily",
        False, False,
        ("翻一页笔记本抹平中缝", "左手翻书页压平书脊"),
        (),
        "这页草稿写满了，翻一页接着写", "翻过去还是同一页字",
        legacy_react="nod", legacy_face="neutral_focus",
        clip_name="notebook_page_turn_smooth",
    ),
    RequestedActionSpec(
        "B11", "b11_wrist_roll_relief_sigh", "play_clip", "写题手酸抬腕轻柔绕圈舒缓", "cute_daily",
        False, False,
        ("写字手酸转转手腕放松", "活动一下酸了的右手腕"),
        (),
        "握笔久了手有点酸，活动两下松快多了", "手一点也不酸，可以一直写下去",
        legacy_react="nod", legacy_face="soft_smile", legacy_gesture="stretch",
        clip_name="wrist_roll_relief_sigh",
    ),
    RequestedActionSpec(
        "B12", "b12_adjust_collar_focus_settle", "play_clip", "左指轻整领口吸气收心投入演算", "cute_daily",
        False, False,
        ("理一下领口深呼吸收心", "整整衣领重新专心写题"),
        (),
        "深呼吸收收心，接着往下写", "坐好了，继续写吧",
        legacy_react="nod", legacy_face="neutral_focus",
        clip_name="adjust_collar_focus_settle",
    ),
)

HORROR_STORYLINE_ACTION_SPECS: tuple[RequestedActionSpec, ...] = (
    RequestedActionSpec(
        "C01", "c01_rooster_jolt_locked_iris", "play_clip", "诡异鸡鸣肩手惊颤而双瞳锁死镜头", "horror_storyline",
        False, False,
        ("鸡鸣肩手惊颤瞳孔锁镜头", "半夜鸡叫惊颤盯镜头"),
        (),
        "大半夜怎么会有鸡叫，吓得手都抖了一下", "你听见外面的鸡叫了吗，我一直看着你呢",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="stare",
        clip_name="rooster_jolt_locked_iris",
    ),
    RequestedActionSpec(
        "C02", "c02_neck_snap_hand_keeps_writing", "play_clip", "右手演算不停头颈陡转32度盯镜头", "horror_storyline",
        False, False,
        ("手继续写字脖子猛转盯镜头", "右手不停笔突然歪脖子看人"),
        (),
        "手写顺了，不用低头也能算下去", "手自己在写，我在看你",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="stare",
        clip_name="neck_snap_hand_keeps_writing",
    ),
    RequestedActionSpec(
        "C03", "c03_tap_fingers_desk_2tier", "play_clip", "停笔左食中指敲击木桌两档加速", "horror_storyline",
        False, False,
        ("左手食中指敲桌子两档加速", "停下笔用手指越来越快敲桌面"),
        (),
        "卡壳的时候就习惯敲两下桌面找思路", "你在听我敲桌子的声音吗，越来越快了",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="pen_stop",
        clip_name="tap_fingers_desk_2tier",
    ),
    RequestedActionSpec(
        "C04", "c04_twisted_perfunctory_demo", "play_clip", "敷衍异变态小幅僵腕假笑营业", "horror_storyline",
        False, False,
        ("敷衍异变态小幅挥手假笑", "半幅僵硬敷衍营业动作"),
        (),
        "好，给你比划一下", "这样比划够了吗，我一直在笑呀",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="smile_hold",
        clip_name="twisted_perfunctory_demo",
    ),
    RequestedActionSpec(
        "C05", "c05_stance_contract_stillness", "play_clip", "契约死寂定格呼吸归零穿透凝视", "horror_storyline",
        False, False,
        ("契约死寂定格零呼吸凝视", "呼吸彻底停止死盯屏幕"),
        (),
        "我没动，刚刚在屏住气听声音", "答应留下来的话，就不用再动了",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="stare",
        clip_name="stance_contract_stillness",
    ),
    RequestedActionSpec(
        "C06", "c06_stance_alien_curiosity_tilt", "play_clip", "非人好奇匀速歪头22度审视屏幕外", "horror_storyline",
        False, False,
        ("非人好奇匀速歪头22度", "不眨眼歪头22度审视镜头"),
        (),
        "嗯？你刚才那句话有点奇怪", "你在屏幕那边，到底是什么样子呢",
        legacy_react="none", legacy_face="curious", legacy_uncanny="stare",
        clip_name="stance_alien_curiosity_tilt",
    ),
    RequestedActionSpec(
        "C07", "c07_stance_shell_rejection_glitch", "play_clip", "画面与肩膀极快抖动一下后恢复平静", "horror_storyline",
        False, False,
        ("画面闪烁卡顿三帧抽搐回平静", "骨骼闪烁抖三帧立刻恢复正常"),
        (),
        "摄像头刚才闪了一下吧，我没事", "刚才走神晃了一下，没事",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="stare",
        clip_name="stance_shell_rejection_glitch",
    ),
    RequestedActionSpec(
        "C08", "c08_tablemate_closeup_push_cup2", "play_clip", "将第二只可可杯平滑推向同桌席位", "horror_storyline",
        False, False,
        ("把第二杯可可推给同桌位置", "往右前方同桌席位推杯子"),
        (),
        "这杯给你推过去一点，小心别洒了", "你的位置留好了，这杯是给你的",
        legacy_react="none", legacy_face="soft_smile", legacy_uncanny="smile_hold",
        clip_name="tablemate_closeup_push_cup2",
    ),
    RequestedActionSpec(
        "C09", "c09_day1031_hard_freeze_12s_stare", "play_clip", "第1031天笔尖骤冻缓慢抬头12秒死凝", "horror_storyline",
        False, False,
        ("第1031天停笔抬头死盯十二秒", "笔尖骤然冻住慢慢抬头凝视"),
        (),
        "第1031天了，你还在看吗", "笔停了，轮到你坐过来了",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="pen_stop",
        clip_name="day1031_hard_freeze_12s_stare",
    ),
    RequestedActionSpec(
        "C10", "c10_curtain_glance_double_take", "play_clip", "余光瞥身后窗帘猛转头二次确认", "horror_storyline",
        False, False,
        ("余光瞥窗帘猛回头确认两次", "二次回头确认身后窗帘动静"),
        (),
        "刚才总觉得窗帘动了一下，回头看又没风", "窗帘后面刚才是不是多了一个影子",
        legacy_react="none", legacy_face="concerned", legacy_uncanny="stare",
        clip_name="curtain_glance_double_take",
    ),
    RequestedActionSpec(
        "C11", "c11_pen_hover_phantom_trace", "play_clip", "笔尖悬空4毫米无声空转正脸假笑盯人", "horror_storyline",
        False, False,
        ("笔尖悬空四毫米空转假笑盯人", "不落纸面悬空画圈盯着镜头"),
        (),
        "笔尖没碰到纸，我在脑子里默算呢", "不用写在纸上，名字已经画好了",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="smile_hold",
        clip_name="pen_hover_phantom_trace",
    ),
    RequestedActionSpec(
        "C12", "c12_asymmetric_eye_lag_stare", "play_clip", "双瞳异步追踪右眼滞后220毫秒扫视", "horror_storyline",
        False, False,
        ("双瞳异步右眼滞后扫视", "左右眼不同步延迟追踪"),
        (),
        "盯卷子太久，眼睛有点跟不上焦了", "左眼先看见你，右眼也跟过来了",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="stare",
        clip_name="asymmetric_eye_lag_stare",
    ),
    RequestedActionSpec(
        "C13", "c13_lamp_flicker_frozen_listening", "play_clip", "台灯闪烁屏息侧耳倾听后眼珠滑向镜头", "horror_storyline",
        False, False,
        ("台灯闪烁屏住呼吸侧耳听门外", "侧耳听完走廊动静眼珠先滑向镜头"),
        (),
        "嘘，台灯刚闪了一下，走廊好像有脚步声", "门外没人，我在听你那边的呼吸声",
        legacy_react="none", legacy_face="concerned", legacy_uncanny="stare",
        clip_name="lamp_flicker_frozen_listening",
    ),
    RequestedActionSpec(
        "C14", "c14_fourth_wall_lean_close_whisper", "play_clip", "俯身撑桌打破第四面墙贴近镜头无声低语", "horror_storyline",
        False, False,
        ("俯身撑桌贴近镜头低语", "打破第四面墙凑近屏幕轻声说"),
        (),
        "（小声）别出声，替我看清角落那几个字", "（小声）离近一点，我只说给你一个人听",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="stare",
        clip_name="fourth_wall_lean_close_whisper",
    ),
)

BRANCH_AND_IB_ACTION_SPECS: tuple[RequestedActionSpec, ...] = (
    RequestedActionSpec(
        "D01", "d01_taunt_lonely_chuckle", "play_clip", "孤立嘲讽轻笑托腮半垂眼睑冷笑点笔杆", "branch_and_ib",
        False, False,
        ("孤立嘲讽轻笑", "托腮半垂眼冷笑点笔杆", "没人理你呀冷笑"),
        (),
        "公屏今天这么安静呀，没人接你的话呢", "喊那么大声，列表里也没人理你呀",
        legacy_react="none", legacy_face="soft_smile", legacy_uncanny="smile_hold",
        clip_name="taunt_lonely_chuckle",
    ),
    RequestedActionSpec(
        "D02", "d02_smirk_freeze_iris_lock", "play_clip", "冷笑骤敛三帧归零双瞳死锁镜头", "branch_and_ib",
        False, False,
        ("冷笑骤敛三帧归零", "笑意三帧归零死锁镜头"),
        (),
        "刚才那个词，你是跟谁学来的", "谁教你的那个词，我看见了",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="stare",
        clip_name="smirk_freeze_iris_lock",
    ),
    RequestedActionSpec(
        "D03", "d03_patronizing_retrieve_pen", "play_clip", "反悔还笔从容拈笔朝镜头虚点安抚再插回", "branch_and_ib",
        False, False,
        ("反悔还笔轻蔑安抚", "拈笔朝镜头虚点安抚插回"),
        (),
        "还是递回来了呀，乖，我帮你收好", "现在知道递回来了，乖，坐好别乱跑",
        legacy_react="none", legacy_face="soft_smile", legacy_uncanny="smile_hold",
        clip_name="patronizing_retrieve_pen",
    ),
    RequestedActionSpec(
        "D04", "d04_qbox_casual_brush_off", "play_clip", "提问箱低头写题随手拨页轻摆敷衍岔开", "branch_and_ib",
        False, False,
        ("提问箱随手岔开", "低头写题随手拨页敷衍"),
        (),
        "外面的事我哪知道呀，我又没出过门", "我一直坐在屋里，哪知道外头的事",
        legacy_react="shake", legacy_face="neutral_focus",
        clip_name="qbox_casual_brush_off",
    ),
    RequestedActionSpec(
        "D05", "d05_qbox_boundary_lean_bite", "play_clip", "提问箱结界弹回停笔撑桌前倾冷审反咬", "branch_and_ib",
        False, False,
        ("提问箱结界弹回反咬", "停笔撑桌前倾冷审纸上没有"),
        (),
        "纸上没有的东西，我也写不出来", "你非要问那扇门的话，纸上没有的写不出来",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="pen_stop",
        clip_name="qbox_boundary_lean_bite",
    ),
    RequestedActionSpec(
        "D06", "d06_vod_dm_intercept_erase", "play_clip", "回放私聊抓包停笔猛偏头桌沿干脆横抹删消息", "branch_and_ib",
        False, False,
        ("私聊抓包横抹删消息", "猛偏头盯镜头桌沿横抹"),
        (),
        "自习时间别在底下传小纸条，我替你擦掉了", "跟死人聊了四秒半，够了吧，我替你抹掉了",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="stare",
        clip_name="vod_dm_intercept_erase",
    ),
    RequestedActionSpec(
        "D07", "d07_soft_call_out_regular", "play_clip", "视线斜飘右侧在线列表再回眸弯眼轻笑点名", "branch_and_ib",
        False, False,
        ("视线飘在线列表回眸点名", "公屏借刀温柔点名"),
        (),
        "他在列表里挂着呢，你叫他一声看他回不回", "我也看见他的绿点亮着，你帮我喊他一下呀",
        legacy_react="smile", legacy_face="warm_smile",
        clip_name="soft_call_out_regular",
    ),
    RequestedActionSpec(
        "D08", "d08_tablemate_evasion_3tier", "play_clip", "同桌装傻三轮步步紧逼替你按下发送键", "branch_and_ib",
        False, False,
        ("同桌装傻三轮紧逼", "步步紧逼替你按发送键"),
        (),
        "字都替你打好了，我帮你在发送键上点一下", "别装傻了，手指伸过来，我替你按发送",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="stare",
        clip_name="tablemate_evasion_3tier",
    ),
    RequestedActionSpec(
        "D09", "d09_ib_blackout_crawl_demand_pen", "play_clip", "Ib黑屏破框迫近手撑桌面爬近玻璃伸手索笔", "branch_and_ib",
        False, False,
        ("黑屏破框迫近伸手索笔", "手撑桌面爬近玻璃索笔"),
        (),
        "灯灭了，把那支黄色的笔递给我", "别藏了，手伸过来，把我的笔还给我",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="stare",
        clip_name="ib_blackout_crawl_demand_pen",
    ),
    RequestedActionSpec(
        "D09b", "d09b_ib_crawl_lunge_snatch_blackout", "play_clip", "Ib黑屏索笔超时贴脸扑出屏幕抓走旧笔黑屏", "branch_and_ib",
        False, False,
        ("黑屏索笔超时贴脸扑出抓笔", "贴脸扑出屏幕抓走旧笔"),
        (),
        "不肯给的话，我自己伸手过来拿了", "时间到了，我自己过来抓走了",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="stare",
        clip_name="ib_crawl_lunge_snatch_blackout",
    ),
    RequestedActionSpec(
        "D10", "d10_ib_spot_escape_brace_frame_exit", "play_clip", "察觉有人逃跑单手扶住直播间画框边缘跨出屏幕追杀", "branch_and_ib",
        False, False,
        ("单手扶画框边缘跨出屏幕", "察觉逃跑扶住画框跨出屏幕"),
        (),
        "列表里少了一个绿点，我出去抓完再回来找你", "有人偷偷溜出去了，我先出去一趟",
        legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="stare",
        clip_name="ib_spot_escape_brace_frame_exit",
    ),
)

EXTENDED_ACTION_CATALOG: tuple[RequestedActionSpec, ...] = (
    ACTION_CATALOG_64
    + PEN_HOLDER_ACTION_SPECS
    + CUTE_DAILY_ACTION_SPECS
    + HORROR_STORYLINE_ACTION_SPECS
    + BRANCH_AND_IB_ACTION_SPECS
)


REQUESTED_ACTIONS_BY_ID: dict[str, RequestedActionSpec] = {
    spec.plan_id: spec for spec in EXTENDED_ACTION_CATALOG
}
for _sp in EXTENDED_ACTION_CATALOG:
    REQUESTED_ACTIONS_BY_ID[_sp.code] = _sp
    REQUESTED_ACTIONS_BY_ID[_sp.code.lower()] = _sp
    if _sp.skill_id != "play_clip" and _sp.skill_id not in REQUESTED_ACTIONS_BY_ID:
        REQUESTED_ACTIONS_BY_ID[_sp.skill_id] = _sp
    if _sp.clip_name:
        REQUESTED_ACTIONS_BY_ID[_sp.clip_name] = _sp
        REQUESTED_ACTIONS_BY_ID[_sp.clip_name.lower()] = _sp

WRAITH_ACTION_SPEC = RequestedActionSpec(
    "W01", "w01_horror_wraith_stalk_4beat", "play_clip", "中式白衣女鬼四拍步态：非对称拖行×抽帧碎念×借黑瞬移扑抓", "wraith_climax",
    True, False,
    ("女鬼四拍步态", "白衣女鬼拖行扑抓"),
    (),
    "……", "抓到你了",
    legacy_react="none", legacy_face="neutral_focus", legacy_uncanny="stare",
    clip_name="horror_wraith_stalk",
)
for _wk in ("W01", "w01", "w01_horror_wraith_stalk_4beat", "horror_wraith_stalk"):
    REQUESTED_ACTIONS_BY_ID[_wk] = WRAITH_ACTION_SPEC

# Cues confirming the player is asking Momo to perform/do something when matching `contextual_phrases`
REQUEST_CUE_RE = re.compile(
    r"(来个|来一|跳个|跳一|做个|做一|整一个|整活|表演|演示|比划|试试|试下|看看|看一眼|给我|帮我|能不能|可以吗|好不好|请你|你去|去把|快去|主播)"
)

# Narrative lore / puzzle / meme queries that must NEVER be intercepted by the action matcher
LORE_OR_MEME_GUARD_RE = re.compile(
    r"(868|密码|铁门|17题|第十七题|芝士|夜航|小满|小林|V我50|v\s*me\s*50|crazy\s*thursday|前方高能|弹幕护体)",
    re.IGNORECASE,
)

GOODBYE_TABOO_RE = re.compile(r"(拜拜|再见|886|走了啊|先溜了|下播)")
CHINESE_NUM_MAP = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5}

# Explicit demand for an unmapped performance / dance / pose / trick -> falls back to M65 `m65_nailoong_belly_laugh`!
GENERIC_UNMAPPED_ACTION_DEMAND_RE = re.compile(
    r"(整一个|整点活|整活|表演|来一段|来段|来一个|跳一段|跳一支|跳一套|跳个|跳支|跳段|做一段|做个|摆个|演个|演一段|学个|模仿个)"
    r"[^，。？！]{0,10}"
    r"(活|舞|才艺|动作|pose|姿势|小品|表情包|杂技|绝活|科目[四五六七八九十4-9])"
    r"|(表演个|表演一下|整一个新活|随便跳一下|随便演一下)",
    re.IGNORECASE,
)


@dataclass
class ActionRequestMatch:
    spec: RequestedActionSpec
    variant: LiteralVariant
    extra_args: dict[str, Any] = field(default_factory=dict)
    momo_line: CharacterLine | None = None
    embodied: EmbodiedIntent = field(default_factory=EmbodiedIntent)
    is_fallback: bool = False

    def to_plan_directive(self) -> dict[str, Any]:
        merged_args = dict(self.extra_args)
        if self.spec.clip_name and self.spec.skill_id == "play_clip":
            merged_args.setdefault("clip", self.spec.clip_name)
        out = {
            "id": self.spec.plan_id,
            "code": self.spec.code,
            "skill_id": self.spec.skill_id,
            "leave_chair": self.spec.leave_chair,
            "learn_first": self.spec.learn_first,
            "high_frequency": self.spec.high_frequency,
            "is_fallback": self.is_fallback,
            "parallel_channels": self.spec.parallel_channels,
            "breakdown_steps": self.spec.resolved_breakdown_steps(),
            "variant": self.variant,
            "twisted_perfunctory": self.variant == "anomaly",
            "args": merged_args,
        }
        if self.spec.clip_name:
            out["clip_name"] = self.spec.clip_name
        return out


LiteralVariant = str  # "normal" | "anomaly"


def _extract_extra_args(spec: RequestedActionSpec, norm_text: str, raw_text: str) -> tuple[dict[str, Any], str | None]:
    """Extracts fine-grained parameter overrides (left/right hand, finger count 1..5, goodbye taboo)."""
    args: dict[str, Any] = {}
    override_reply: str | None = None

    if spec.code == "M48":
        has_l = "左手" in norm_text
        has_r = "右手" in norm_text
        if has_l and not has_r:
            args["which"] = "L"
        elif has_r and not has_l:
            args["which"] = "R"
        elif "双手" in norm_text or "投降" in norm_text or "两只手" in norm_text:
            args["which"] = "both"

    elif spec.code == "M49":
        m_digit = re.search(r"([1-5])", norm_text)
        if m_digit:
            args["number"] = int(m_digit.group(1))
        else:
            for zh_n, val in CHINESE_NUM_MAP.items():
                if f"{zh_n}根" in norm_text or f"比个{zh_n}" in norm_text or f"数字{zh_n}" in norm_text:
                    args["number"] = val
                    break

    elif spec.code == "M32":
        if "666" in norm_text:
            args["mode"] = "666"
        elif "ok" in norm_text:
            args["mode"] = "ok"
        elif "赞" in norm_text or "拇指" in norm_text:
            args["mode"] = "thumbs"

    elif spec.code == "M44":
        if "点头" in norm_text and "摇头" not in norm_text and "拨浪鼓" not in norm_text:
            args["mode"] = "nod"
        elif "摇头" in norm_text or "拨浪鼓" in norm_text:
            args["mode"] = "shake"

    elif spec.code == "M38" and GOODBYE_TABOO_RE.search(raw_text):
        args["context"] = "goodbye"
        override_reply = "别说那两个字，早点睡"

    elif spec.code == "D08":
        if "一轮" in norm_text or "一档" in norm_text or "tier1" in norm_text:
            args["tier"] = 1
        elif "二轮" in norm_text or "二档" in norm_text or "tier2" in norm_text:
            args["tier"] = 2
        elif "三轮" in norm_text or "三档" in norm_text or "tier3" in norm_text:
            if "全" not in norm_text and "装傻三轮" not in norm_text:
                args["tier"] = 3

    return args, override_reply


def is_unmapped_action_demand(player_text: str) -> bool:
    raw = (player_text or "").strip()
    if not raw or len(raw) > 72 or LORE_OR_MEME_GUARD_RE.search(raw):
        return False
    if GENERIC_UNMAPPED_ACTION_DEMAND_RE.search(raw):
        return True
    return bool(REQUEST_CUE_RE.search(raw) and re.search(r"(一边.+一边|同时|左手.+右手|右手.+左手|先.+再)", raw))


def match_player_action_request(
    player_text: str,
    blackboard: Blackboard | None = None,
    *,
    explicit_id: str | None = None,
    allow_generic_fallback: bool = True,
) -> ActionRequestMatch | None:
    """Deterministically matches a player chat message (or explicit action ID) to one of the 64 verified plans."""
    raw = (player_text or "").strip()
    if explicit_id and explicit_id in REQUESTED_ACTIONS_BY_ID:
        matched_spec = REQUESTED_ACTIONS_BY_ID[explicit_id]
    else:
        if not raw or len(raw) > 56 or LORE_OR_MEME_GUARD_RE.search(raw):
            return None
        norm = re.sub(r"\s+", "", raw.lower())
        norm_deinfixed = re.sub(
            r"([摇跳比做扭摆转拍眨捂托捏举伸弯点晃敲摸揉擦])(?:一|两|三|几)?(?:次|遍|下|拍|个|段|回)",
            r"\1",
            norm,
        )
        has_request_cue = bool(REQUEST_CUE_RE.search(raw)) or len(norm) <= 8

        best_spec: RequestedActionSpec | None = None
        best_len = 0

        for spec in EXTENDED_ACTION_CATALOG:
            for kw in spec.strong_phrases:
                kw_l = kw.lower()
                if (kw_l in norm or kw_l in norm_deinfixed) and len(kw_l) > best_len:
                    best_spec = spec
                    best_len = len(kw_l)
            if has_request_cue:
                for kw in spec.contextual_phrases:
                    kw_l = kw.lower()
                    if (kw_l in norm or kw_l in norm_deinfixed) and len(kw_l) > best_len:
                        best_spec = spec
                        best_len = len(kw_l)

        is_fallback = False
        if best_spec is None and GOODBYE_TABOO_RE.search(raw) and ("挥手" in raw or "挥个手" in raw):
            best_spec = REQUESTED_ACTIONS_BY_ID["M38"]

        if allow_generic_fallback and best_spec is None and GENERIC_UNMAPPED_ACTION_DEMAND_RE.search(raw):
            best_spec = REQUESTED_ACTIONS_BY_ID[DEFAULT_FALLBACK_ACTION_ID]
            is_fallback = True

        matched_spec = best_spec
    if explicit_id:
        is_fallback = False

    if matched_spec is None:
        return None

    return _build_match_outcome(matched_spec, raw, blackboard, is_fallback=is_fallback)


def resolve_action_or_belly_laugh_fallback(
    requested_action_hint: str | None,
    player_text: str,
    blackboard: Blackboard | None = None,
) -> ActionRequestMatch:
    """Resolves an LLM-detected `request_action` hint or player text to M01-M70, falling back to M65 `nailoong_belly_laugh`."""
    hint = (requested_action_hint or "").strip()
    if hint and hint in REQUESTED_ACTIONS_BY_ID:
        return _build_match_outcome(REQUESTED_ACTIONS_BY_ID[hint], player_text, blackboard, is_fallback=False)
    direct = match_player_action_request(player_text or hint, blackboard)
    if direct is not None:
        return direct
    fb_spec = REQUESTED_ACTIONS_BY_ID[DEFAULT_FALLBACK_ACTION_ID]
    return _build_match_outcome(fb_spec, player_text, blackboard, is_fallback=True)


def _build_match_outcome(
    matched_spec: RequestedActionSpec,
    raw: str,
    blackboard: Blackboard | None,
    *,
    is_fallback: bool = False,
) -> ActionRequestMatch:
    phase = blackboard.objective.phase if blackboard is not None else "S1_WARM_UNEASE"
    is_anomaly_phase = phase in ("S3_CALL_EMPTY_CHAIR", "S4_TABLEMATE_SACRIFICE", "S5_UNDERWORLD")
    is_cold_refusal = matched_spec.code in ("M64", "A07", "A08") or matched_spec.category == "horror_storyline" or (matched_spec.category == "branch_and_ib" and matched_spec.code not in ("D04", "D07"))
    variant: LiteralVariant = "anomaly" if (is_anomaly_phase or is_cold_refusal) else "normal"

    norm_for_args = re.sub(r"\s+", "", (raw or "").lower())
    extra_args, override_reply = _extract_extra_args(matched_spec, norm_for_args, raw or "")

    if is_fallback and matched_spec.code == "M65":
        reply_text = "那个不会，我笑给你看" if is_anomaly_phase else "那个我不会，给你学个奶龙捧腹大笑吧"
    else:
        reply_text = override_reply or (
            matched_spec.anomaly_reply if is_anomaly_phase else matched_spec.normal_reply
        )
    eye_state = "anomaly" if variant == "anomaly" else ("gaze" if matched_spec.category == "turing_verify" else "daily")
    desync_ms = 380 if is_cold_refusal else (260 if is_anomaly_phase else 0)

    embodied = EmbodiedIntent(
        eye_state=eye_state,  # type: ignore[arg-type]
        react="none" if variant == "anomaly" else matched_spec.legacy_react,  # type: ignore[arg-type]
        face="neutral_focus" if is_anomaly_phase else matched_spec.legacy_face,
        face_weight=0.65 if variant == "normal" else 0.35,
        gesture=matched_spec.legacy_gesture,  # type: ignore[arg-type]
        uncanny="pen_stop" if is_cold_refusal else matched_spec.legacy_uncanny,  # type: ignore[arg-type]
        desync_pause_ms=desync_ms,
    )

    return ActionRequestMatch(
        spec=matched_spec,
        variant=variant,
        extra_args=extra_args,
        momo_line=CharacterLine(speaker="寞寞", text=reply_text, channel="public"),
        embodied=embodied,
        is_fallback=is_fallback,
    )
