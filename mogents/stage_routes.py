import asyncio
import os
import secrets
import time
from contextlib import asynccontextmanager

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from . import dialogue, wish
from .monet_contract import (
    Session,
    forget,
    jump_graph,
    ring,
    room,
    rooms,
    script,
    rules,
    timing,
    world,
)
from .nickname import NicknameGatekeeper, NicknameSessionState
from .turns import Step, play, report, stage_lines, reaction_lines

router = APIRouter(prefix="/api/mogents")


@asynccontextmanager
async def locked(sid):
    try:
        current = room(sid)
        async with current.lock:
            if rooms.get(sid) is not current:
                raise ValueError("expired")
            now = time.monotonic()
            while current.recent and now - current.recent[0] > 60:
                current.recent.popleft()
            if len(current.recent) >= int(os.getenv("MOMO_PER_MIN", "120")):
                raise HTTPException(429, "请求太频繁了")
            current.recent.append(now)
            current.advance()
            yield current
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(400, "无效的会话、操作或存档") from exc


async def review_nickname(name, *, sid=""):
    gate = NicknameGatekeeper(llm=dialogue.client(), enable_live_probe=True)

    async def review(names):
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(gate.review, name, names), 7.4
            )
            return result.public_payload()
        except Exception as exc:
            dialogue.log.warning(
                "nickname review unavailable error=%s", type(exc).__name__
            )
            raise HTTPException(503, "昵称审核暂时不可用") from exc

    if not sid:
        return await review(None)
    async with locked(sid) as current:
        if not hasattr(current, "names"):
            current.names = NicknameSessionState()
        return await review(current.names)


@router.get("/health")
def health():
    return dict(
        ok=True,
        nodes=len(script().beats),
        entry=script().entry,
        active_sessions=len(rooms),
    )


class Jump(BaseModel):
    node: str


if os.environ.get("MOMO_DEBUG") == "1":
    @router.post("/story/{sid}/jump")
    async def jump_to(sid: str, body: Jump):
        report = await asyncio.to_thread(jump_graph)
        if body.node not in report["witnesses"]:
            raise HTTPException(404, "没有这个断点")
        async with locked(sid) as current:
            current.jump(body.node, report)
            await current.finish_messages()
            return dict(current.view(), scene=current.scene(), lines=stage_lines(current))


@router.get("/story/{sid}")
async def story(sid: str):
    async with locked(sid) as current:
        # 会话在打开网页时就建了，玩家发出「在吗」才算进房
        if current.session.state.node not in (*timing.GREETING, "removed"):
            current.store.enter()
        await current.finish_messages()
        wish.stir(current)
        return dict(current.view(), scene=current.scene(), lines=stage_lines(current))


@router.get("/story/{sid}/intimacy")
async def board(sid: str):
    async with locked(sid) as current:
        if current.session.stage()["act"] == "V":
            raise HTTPException(409, "现在看不到直播间的榜单")
        return dict(names=rules.intimacy_board(current.session.seed))


@router.get("/story/{sid}/replay/{day}")
async def replay_clip(sid: str, day: str):
    async with locked(sid) as current:
        s = current.session
        flag = {"412": "v412", "655": "v655", "868": "v868", "0": "day0"}.get(day)
        if (
            not flag
            or not s.state.values[flag]
            or s.stage()["act"] not in ("II", "III", "IV")
        ):
            raise HTTPException(404, "列表里没有这一天的回放")
        lines = [
            v for k, v in s.script.tables["vod"].items() if k.startswith(day + ":")
        ]
        lines.append("时长 " + rules.replay_catalog(s)[day])
        return dict(lines=lines)


@router.get("/story/{sid}/ring")
async def graph(sid: str):
    async with locked(sid) as current:
        return ring(current.session)


@router.post("/story/{sid}/choose/{choice}")
async def choose(sid: str, choice: str, body: dict | None = None):
    async with locked(sid) as current:
        view = current.view()
        if body and body.get("ticket") and body["ticket"] != current.ticket:
            raise HTTPException(409, "过期的选择")
        if view["remaining"] == 0:
            current.apply(dict(op="timeout", elapsed=view["timeout"]))
            await current.finish_messages()
            return current.view()
        if choice == "cross" and (
            current.drag_started is None or time.monotonic() - current.drag_started < 3
        ):
            raise HTTPException(409, "拖动还没满三秒")
        if choice.startswith(("bind_", "early_")) or choice in (
            "stall",
            "paid_action",
            "recall",
            "code",
            "wrong",
            "safe",
            "trap",
            "under_30",
            "true_door",
        ):
            raise HTTPException(400, "请通过兑换或验门接口提交")
        current.apply(dict(op="choice", name=choice))
        if current.session.state.node == "good":
            await reaction_lines(current, choice, "玩家已经把笔还给你了。")
        await current.finish_messages()
        return dict(current.view(), lines=stage_lines(current))


@router.post("/story/{sid}/save/{slot}")
async def save(sid: str, slot: int):
    async with locked(sid) as current:
        return current.save(slot)


@router.post("/story/{sid}/restore/{slot}")
async def restore(sid: str, slot: int, body: dict | None = None):
    async with locked(sid) as current:
        return current.restore(slot, loading=bool(body and body.get("loading")))


class Receipt(BaseModel):
    game_result: str | None = None
    ticket: str
    name: str


@router.post("/story/{sid}/settle")
async def settle(sid: str, receipt: Receipt):
    async with locked(sid) as current:
        active = current.session.stage()["active"]
        if not active or receipt.ticket != current.ticket or active[1] != receipt.name:
            raise HTTPException(409, "演出回执已过期")
        op = "action_settled" if active[0] == "action" else "finish"
        if (
            active[0] == "action"
            and current.elapsed() < timing.NOT_BEFORE.get(active[1], 0)
        ):
            raise HTTPException(409, "铃还没响")
        if receipt.game_result and active == ("action", "focus"):
            current.results.append(dict(game="focus", result=receipt.game_result))
        if op == "action_settled":
            stage_lines(current, record=True)
        current.apply(dict(op=op, name=receipt.name))
        await current.finish_messages()
        return dict(current.view(), lines=stage_lines(current))


class Rewind(BaseModel):
    at: int


@router.post("/story/{sid}/rewind")
async def rewind(sid: str, body: Rewind):
    async with locked(sid) as current:
        if current.session.state.node != "Ω":
            raise HTTPException(409, "只有在明亮的房间里才能回到断点")
        current.rewind(body.at)
        return current.view()


@router.post("/story/{sid}/{op}")
async def timer(sid: str, op: str, body: dict | None = None):
    async with locked(sid) as current:
        if op in ("pause", "resume"):
            current.hold_player(op == "pause")
            return current.view()
        if op == "timeout" and current.held_at is not None:
            return current.view()
        if op == "timeout" and (
            current.session.state.node in ("archive", "anonymous", "negotiate", "rest", "knock", "hiding", "gone")
            or current.session.state.node == "clear"
            and "IV" in current.session.state.summaries
        ):
            return current.view()
        if body and body.get("ticket") and body["ticket"] != current.ticket:
            raise HTTPException(409, "过期的操作")
        if op in ("replay_open", "replay_control", "game_start", "game_end"):
            report(current, op, secrets.token_hex(10))
            return current.view()
        if op == "retry":
            session = current.session
            if current.landed is None or session.state.node != "dead":
                raise HTTPException(409, "当前不能重试筒子楼")
            checkpoint = next(
                row
                for row in reversed(session.checkpoints)
                if row["node"] in ("stairs", "gate")
            )
            current.session = session.restore_checkpoint(checkpoint["at"])
            current.reset_clock()
            current.advance()
            return current.view()
        if op == "asked":
            # pen：她托腮、伸手、爬过来要笔，演完玩家才看得懂。called、ready：她探出来的半路上喊「救我」，
            # 要等她探到最后一刻才算数。拿笔的 30 秒都从那一刻重新算
            what = {"pen": "pen", "called": "plea", "ready": "plea"}.get(current.session.state.node)
            if what and what not in current.asked and current.drag_started is None:
                current.asked.add(what)
                current.reset_clock()
            return current.view()
        if op == "touch":
            view = current.view()
            if "cross" not in view["choices"]:
                raise HTTPException(409, "现在不能拖笔")
            if view["remaining"] == 0:
                current.apply(dict(op="timeout", elapsed=view["timeout"]))
                await current.finish_messages()
                return current.view()
            if current.drag_started is None:
                current.drag_started = time.monotonic()
            return current.view()
        if op == "timeout" and current.drag_started is not None:
            raise HTTPException(409, "已经碰到笔了")
        if op == "screen":
            report(current, "away_screen", secrets.token_hex(10))
            return current.view()
        if op == "shots":  # 截图截到第八级，她发疯
            if current.session.stage()["act"] == "I":
                return current.view()
            report(current, "shots", secrets.token_hex(10))
            return current.view()
        if op == "leave":
            return current.apply(dict(op=op))
        if op in ("timeout", "return"):
            start = current.since
            if op == "return":
                if current.left_at is None:
                    raise HTTPException(409, "当前没有断线")
                if current.outside:
                    if body and body.get("late"):
                        current.stay_out()
                    else:
                        current.apply(dict(op=op, elapsed=0))
                    await current.finish_messages()
                    return current.view()
                start = current.left_at
            current.apply(dict(op=op, elapsed=int(time.monotonic()-start)))
            await current.finish_messages()
            return current.view()
        raise HTTPException(400)


class SessionRequest(BaseModel):
    sid: str


@router.post("/forget")
async def clear(req: SessionRequest):
    try:
        return dict(ok=True, removed=await forget(req.sid))
    except ValueError as exc:
        raise HTTPException(400) from exc


@router.post("/v6-step")
async def step(req: Step):
    async with locked(req.sid) as current:
        return await play(current, req)


class Game(SessionRequest):
    result: str
    game_id: str


@router.post("/qbox/reopen")
async def reopen(req: Game):
    async with locked(req.sid) as current:
        if req.game_id and req.game_id in current.game_receipts:
            return current.game_receipts[req.game_id]
        event = {
            "win": "dark_done",
            "stay": "dark_done",
            "lose": "dark_lost",
            "lost": "dark_lost",
            "fail": "dark_lost",
            "cooldown": "box_cooldown",
        }.get(req.result)
        if not event:
            raise HTTPException(400, "无效的游戏结果")
        ok = report(current, event, req.game_id or secrets.token_hex(10))
        await current.finish_messages()
        view = current.view()
        out = dict(ok=ok, stage=view, qbox_quota=view["qbox_quota"])
        if req.game_id:
            if len(current.game_receipts) >= 64:
                del current.game_receipts[next(iter(current.game_receipts))]
            current.game_receipts[req.game_id] = out
        return out


class Sync(SessionRequest):
    seed: int | None = None
    exited_actors: list[str] | None = None
    qbox_solution_not_asked: bool = True
    pen_named: bool = False


def state(current):
    return dict(
        ok=True,
        stage=current.view(),
        exited_actors=current.exited,
        qbox_solution_not_asked=not current.tainted,
        taints=dict(qboxSolutionNotAsked=not current.tainted),
        **(
            current.outcome()
            if current.session.stage()["ending"]
            else {}
        ),
    )


@router.post("/session-state")
async def sync(req: Sync):
    async with locked(req.sid) as current:
        if req.seed and not current.session.records:
            current.session = Session(script(), req.seed)
        if req.pen_named:
            report(current, "pen_named", secrets.token_hex(10))
        if req.exited_actors is not None:
            for actor in rules.departures(
                current.session,
                [actor for actor in req.exited_actors if actor in current.called],
            ):
                report(current, "exit_" + actor, secrets.token_hex(10))
        current.tainted |= not req.qbox_solution_not_asked
        await current.finish_messages()
        return state(current)


@router.get("/session-state")
@router.get("/ledger")
async def ledger(sid: str):
    async with locked(sid) as current:
        await current.finish_messages()
        await current.aftermath()
        return state(current)


class Door(SessionRequest):
    code: str = ""
    entered_room: str = ""


@router.post("/verify-door")
async def verify(req: Door):
    async with locked(req.sid) as current:
        pin, door = world(current.session.seed)
        stage = current.view()
        room_number = req.entered_room.zfill(4)
        correct = False
        if stage["node"] == "gate":
            current.apply(
                dict(op="choice", name="code" if req.code == pin else "wrong")
            )
        elif stage["node"] == "stairs" and req.entered_room:
            correct = room_number == door
            rules.push_door(current.session, current.store, int(room_number))
            current.reset_clock()
        elif req.code == pin:
            correct = room_number == door
        return dict(
            ok=True,
            matched=req.code == pin,
            true_room_matched=correct,
            stage=current.view(),
        )


@router.post("/ghost-pen")
async def ghost(req: SessionRequest):
    async with locked(req.sid) as current:
        ctx = dialogue.context(current.session, "灰字", "composer", history_limit=0)
        suggestions = [x["text"] for x in ctx["examples"] if not x["intent"]]
        if suggestions:
            return dict(ok=True, candidates=suggestions)
        key = (current.session.state.node, len(current.session.dialogue))
        if key not in current.cues:
            result = await dialogue.speak(
                current,
                "灰字",
                "composer",
                record=False,
                task="接着刚才的聊天，写一句我可以发出去的话。",
            )
            if not result["line"]:
                return dict(ok=False, candidates=[])
            current.cues = {key: [result["line"]]}
        return dict(ok=True, candidates=current.cues[key])
