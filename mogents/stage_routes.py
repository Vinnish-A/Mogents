import asyncio
import os
import secrets
import time
from contextlib import asynccontextmanager

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import composer, dialogue, wish
from .monet_contract import (
    Session,
    forget,
    jump_graph,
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
async def locked(sid, *, restoring=False):
    fresh = restoring and sid not in rooms
    try:
        current = room(sid, resume=not restoring)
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
            current.persist()
    except (ValueError, FileNotFoundError) as exc:
        if fresh:
            rooms.pop(sid, None)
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
        if not current.minimized:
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
        catalog = rules.replay_catalog(s)
        if day not in catalog or s.stage()["act"] not in ("II", "III", "IV"):
            raise HTTPException(404, "找不到")
        lines = [
            v for k, v in s.script.tables["vod"].items() if k.startswith(day + ":")
        ]
        lines.append("时长 " + catalog[day])
        return dict(lines=lines)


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
            current.drag_started is None or current.play_now() - current.drag_started < 3
        ):
            raise HTTPException(409, "拖动还没满三秒")
        if choice.startswith(("bind_", "early_")) or choice in (
            "stall",
            "paid_action",
            "use_wand",
            "recall",
            "code",
            "wrong",
            "safe",
            "trap",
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
    async with locked(sid, restoring=True) as current:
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


@router.post("/story/{sid}/{op}")
async def timer(sid: str, op: str, body: dict | None = None):
    async with locked(sid) as current:
        if op in ("minimize", "restore"):
            current.minimize(op == "minimize")
            return current.view()
        if op == "leave" and not (body and body.get("reason") == "switch"):
            # 从托盘真正退出时，已在别房的玩家也要从原有的离场余量接着倒数。
            current.minimize(False)
        if op in ("leave", "return"):
            stage = current.session.stage()
            # advance 已经结算超时，旧窗口的回房请求也要拿到同一份结局。
            if stage["ending"] or (op == "leave" and stage["away"]):
                return current.view()
            if op == "leave":
                room = current.room_status(stage)
                if body and body.get("reason") == "switch" and not room["can_leave"]:
                    raise HTTPException(409, "当前不能切换直播间")
                if stage["node"] in timing.GREETING:
                    return current.view()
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
                current.drag_started = current.play_now()
            return current.view()
        if op == "timeout" and current.drag_started is not None:
            raise HTTPException(409, "已经碰到笔了")
        if op == "screen":
            report(current, "away_screen", secrets.token_hex(10))
            return current.view()
        if op in ("shots", "controls"):  # 网页分别计数，到第八次才报给剧情
            if current.session.stage()["act"] not in ("II", "III", "IV"):
                return current.view()
            report(current, op, secrets.token_hex(10))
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
            current.apply(dict(op=op, elapsed=int(current.play_now()-start)))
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
            rules.push_door(current.session, int(room_number))
            current.reset_clock()
        elif req.code == pin:
            correct = room_number == door
        return dict(
            ok=True,
            matched=req.code == pin,
            true_room_matched=correct,
            stage=current.view(),
        )


class PenRow(BaseModel):
    speaker: str = Field(max_length=32)
    text: str = Field(max_length=320)


class PenRequest(SessionRequest):
    channel: str = "public"
    recent: list[PenRow] = Field(default_factory=list, max_length=6)


@router.post("/ghost-pen")
async def ghost(req: PenRequest):
    if req.channel not in {"public", "qbox", *("dm:" + a for a in rules.RESIDENTS)}:
        raise HTTPException(400, "无效窗口")
    async with locked(req.sid) as current:
        s = current.session
        if not req.recent or s.script.beats[s.state.node].act not in ("II", "III", "IV") or s.state.away:
            return dict(ok=True, candidates=[])
        ctx = dialogue.context(s, "灰字", "composer", history_limit=0)
        rows = [{"说话人": r.speaker, "内容": r.text} for r in req.recent]
        key = (current.ticket, req.channel, tuple((r.speaker, r.text) for r in req.recent))
        if key in current.cues:
            return dict(ok=True, candidates=current.cues[key])
        before = [line for (_, ch, _), values in current.cues.items() if ch == req.channel for line in values][-3:]
        current.cues[key] = []
        if len(current.cues) > 24:
            current.cues.pop(next(iter(current.cues)))
    # 它写得慢，不该挡住玩家已经发出去的那句话。
    line = await composer.suggest(s, ctx["card"], req.channel, rows, before)
    async with current.lock:
        if key not in current.cues or key[0] != current.ticket:
            return dict(ok=True, candidates=[])
        current.cues[key] = [line] if line else []
        return dict(ok=True, candidates=current.cues[key])
