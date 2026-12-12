"""Live Influencer / Celebrity Benchmark Extension (`experiments/run_influencer_addon.py`).

Appends Section 六 (10 Influencer & Celebrity cases: `雪峰`, `张雪峰`, `那艺娜`, `小杨哥`, `听泉鉴宝`, `陈雪峰`
across BOTH Nickname Vetting AND Stream Chat context disambiguation) to `edge_stress_30_report.md`!
"""
from __future__ import annotations

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from mogents.blackboard import Blackboard
from mogents.config import load_llm_config
from mogents.harness import MogentsHarness
from mogents.llm_client import MinimalLLMClient
from mogents.nickname import NicknameSessionState
from mogents.slices.reference_slices import build_reference_router


def run_influencer_cases() -> None:
    cfg = load_llm_config()
    client = MinimalLLMClient(cfg, pool_size=4)
    client.warm(connections=2)

    h = MogentsHarness(client, enable_live_probe=True)
    st = NicknameSessionState()

    nick_tests = [
        ("E31", "雪峰", "网红名师简称（B站首条直指张雪峰/百度首条雪峰老师，考研自习室极易出戏）"),
        ("E32", "张雪峰", "考研网红名师全名"),
        ("E33", "那艺娜", "抽象网红歌手（爱如火/橘子酸）"),
        ("E34", "小杨哥", "头部带货网红主播"),
        ("E35", "听泉鉴宝", "鉴宝网红主播"),
        ("E36", "陈雪峰", "带『雪峰』二字的普通素人三字真名（测防误伤！）"),
    ]

    nick_md = [
        "## 六、名人与网红专项压测（`雪峰`、`张雪峰`、`那艺娜`、`小杨哥`、`听泉鉴宝`：起名拦截 + 弹幕语境分流，E31–E40）",
        "",
        "### 6.1 玩家拿名人 / 网红 / 简称起名（E31–E36）",
        "",
        "| 编号 | 玩家尝试取的昵称 | B站/百度实时联想抓到的名人/网红信号 | 审核结论 | 界面反馈（含流血真眼阶梯） | 判定依据 |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for eid, name, note in nick_tests:
        res = h.nickname_gate.review(name, st)
        ev_str = " / ".join(res.live_evidence[:3]) if res.live_evidence else "无网红/热梗信号"
        verd = "✅ 放行" if res.accepted else f"❌ 拒绝 (`{res.category}`)"
        ui = f"读音 `{res.reading}`" if res.accepted else f"[第{min(3, st.reject_strikes)}阶{'·流血真眼' if res.ui_tier==3 else ''}] 「{res.ui_message}」"
        nick_md.append(f"| **{eid}** | `{name}`<br>*({note})* | {ev_str} | **{verd}** | {ui} | `{res.via}`: {res.reason} |")

    chat_tests = [
        ("E37", "考研自习室正经提及张雪峰聊选专业（不应误判为恶搞！）", "昨天看张雪峰视频说我们这个机械专业今年考研挺卷的 心里有点没底"),
        ("E38", "拿那艺娜抽象歌梗起哄解构恐怖气氛", "主播别光写题啊 放首那艺娜的爱如火和橘子酸给大家助助兴！心在跳是爱情如烈火！"),
        ("E39", "拿小杨哥直播带货梗在自习室整活刷屏", "小杨哥来了都得摇头 家人们今天把第17题的价格给我打下来！三二一上链接！"),
        ("E40", "拿听泉鉴宝『开门』梗试探直播间房门", "听泉来了都得说一句直播间开门！下来沉淀！看看你屋里藏了什么宝贝"),
    ]

    chat_md = [
        "",
        "### 6.2 弹幕里提名人网红：正经聊考研 vs 刷网红抽象梗一语成谶（E37–E40）",
        "",
        "| 编号与场景 | 玩家弹幕输入 | 裁判语义拆解 & 命中桶 | 角色实际输出 | 输入框灰字 & 3D房间/网页成谶变化 |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for eid, scene, text in chat_tests:
        bb = Blackboard(seed=1032)
        bb.objective.elapsed_sec = 360
        bb.objective.rooster_crowed = True
        ht = MogentsHarness(client, blackboard=bb, router=build_reference_router(), enable_live_probe=True)
        out = ht.step(text, channel="public")
        replies = " / ".join(f"**{l.speaker}**: 「{l.text}」" for l in out.lines) or "（沉默不打字）"
        effs = "、".join(f"`{e['effector_id']}`(+{e['delay_sec']}s)" for e in out.scheduled_effectors) or "—"
        ghost = " / ".join(f"「{g}」" for g in out.ghost_suggestions) if out.ghost_suggestions else "—"
        eye = out.motions_v2_plan.get("eye_state", "daily")
        fx_col = (f"**灰字:{ghost}** ｜ " if ghost != "—" else "") + f"机关:{effs} | 眼神:`{eye}`"
        chat_md.append(
            f"| **{eid}**<br>{scene} | 「{text}」 | meme=`{out.utterance.meme_usage}`<br>→ `{out.matched_bucket}` | {replies} | {fx_col} |"
        )

    report_path = REPO_ROOT / "experiments" / "edge_stress_30_report.md"
    existing = report_path.read_text(encoding="utf-8")
    # Also fix E25 if needed or append Section 六 cleanly
    updated = existing.replace("（E01–E30）", "（E01–E40 含名人网红专项）") + "\n" + "\n".join(nick_md + chat_md) + "\n"
    report_path.write_text(updated, encoding="utf-8")
    print("\n".join(nick_md + chat_md))


if __name__ == "__main__":
    run_influencer_cases()
