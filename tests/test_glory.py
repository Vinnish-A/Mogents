"""The observation boundary is tested on the exact bytes sent to the dialogue client."""

import asyncio
from copy import deepcopy
import json
from unittest.mock import Mock

import pytest

from mogents import dialogue, glory, monet_contract
from mogents.llm_client import CallMetrics, LLMResponse


def event(kind, who, text, target=""):
    return dict(kind=kind, actor=who, target=target, text=text)


def view(actor="cheese", **kwargs):
    return {
        "actor": actor,
        "tick": 1,
        "events": [],
        "memory": [],
        "profile": "我听她的。",
        "goal": "看看谁能替我问一句。",
        "actions": [event("public", actor, "有人吗"), event("wait", actor, "")],
        **kwargs,
    }


def run(coro):
    return asyncio.run(coro)


def test_contract_does_not_open_main_story():
    game = Mock()
    assert monet_contract.glory_view(game, "night") is game.view.return_value
    game.view.assert_called_once_with("night")


@pytest.fixture
def model(monkeypatch):
    model = Mock()
    monkeypatch.setattr(dialogue, "client", lambda: model)
    return model


def response(**fields):
    return LLMResponse(json.dumps(fields), CallMetrics(0))


def test_private_context_on_shared_model_transport(model):
    model.chat.return_value = response(
        index=1, text="泄漏", actor="27", secret="source"
    )
    events = [
        event("draft", "27", "Z_草稿", "cheese"),
        event("dm", "27", "Z_两下", "cheese"),
        event("dm", "27", "Z_三下", "newcomer"),
        event("gray", "Z_发送者", "Z_别关", "cheese"),
        event("question", "27", "Z_匿名"),
        event("public", "cheese", "Z_转述"),
    ]
    actors = ["cheese", "27", "newcomer", "night", "xiaoman", "momo"]
    for actor in actors:
        v = view(actor, events=events, truth="Z_真相", ending="Z_结局")
        v["actions"][0].update(priority=3421, effect="Z_幕后", evidence="Z_未读")
        original = deepcopy(v)
        assert run(glory.propose(v)) == {"index": 1, "text": ""}
        assert v == original
        prompts = model.chat.call_args.kwargs
        sent = prompts["system_prompt"] + prompts["user_prompt"]
        assert ("Z_草稿" in sent) == (actor == "27")
        assert ("Z_两下" in sent) == (actor in ["27", "cheese"])
        assert ("Z_三下" in sent) == (actor in ["27", "newcomer"])
        assert ("Z_别关" in sent) == (actor == "cheese")
        assert "Z_转述" in sent
        assert not any(
            token in sent
            for token in [
                "Z_发送者",
                "Z_真相",
                "Z_结局",
                "Z_幕后",
                "Z_未读",
                "3421",
                "分离",
                "原主播",
                "灰字由",
                "两个意识",
                "鬼壳",
                "今晚她有点异常",
            ]
        )
        data = json.loads(prompts["user_prompt"])
        question = next(e for e in data["你看见的事"] if e["kind"] == "question")
        assert question["actor"] == ("27" if actor == "27" else "")
    assert model.chat.call_count == len(actors)


def test_snapshot_restores_only_personal_commitments_and_events():
    v = view("momo", profile="我得让他来找我。", memory=["那句是我故意揽下来的。"])
    v["events"] = [
        event("dm", "27", "原文", "cheese"),
        event("public", "cheese", "谁写的？"),
    ]
    snapshot = json.loads(json.dumps(v))
    before = json.dumps(glory.turn_input(snapshot), ensure_ascii=False)
    assert "原文" not in before
    assert "我故意揽下来的" in before
    v["events"].append(event("public", "cheese", "原文"))
    assert "原文" in json.dumps(glory.turn_input(v), ensure_ascii=False)
    assert "原文" not in json.dumps(glory.turn_input(snapshot), ensure_ascii=False)


def test_private_commitment_survives_public_noise():
    rows = [event("promise", "night", "待办", "cheese")]
    rows += [event("public", "27", str(i)) for i in range(50)]
    selected = glory.turn_input(view(events=rows))["你看见的事"]
    assert len(selected) == len(rows)
    assert selected[0]["text"] == "待办"
    assert selected[-1]["text"] == "49"


def test_model_may_speak_but_cannot_change_channel_or_spend(model):
    model.chat.return_value = response(
        index=0, text="啊？", kind="order", target="night", paid=999
    )
    assert run(glory.propose(view())) == {"index": 0, "text": "啊？"}
    for action in [
        dict(event("public", "cheese", "原话"), fixed=True),
        event("accept", "cheese", "原话"),
        event("order", "cheese", "原话"),
    ]:
        assert run(glory.propose(view(actions=[action]))) == {
            "index": 0,
            "text": "原话",
        }


@pytest.mark.parametrize("index", [True, -1, 2, "0", None])
def test_rejects_action_not_offered(model, index):
    model.chat.return_value = response(index=index, text="嗯")
    with pytest.raises(RuntimeError, match="index"):
        run(glory.propose(view()))


def test_bad_provider_cannot_leak_and_never_auto_switches(model, caplog):
    model.chat.side_effect = RuntimeError("Z_私聊")
    with pytest.raises(RuntimeError) as exc:
        run(glory.propose(view()))
    assert model.chat.call_count == 1
    assert "Z_私聊" not in caplog.text + str(exc.value)
    assert "RuntimeError" in caplog.text


def test_local_policy_is_explicit_and_keeps_exact_text(model):
    incoming = event("dm", "27", "你听到了几下", "cheese")
    options = [event("dm", "cheese", "刚刚...", "27"), event("public", "cheese", "w")]
    v = view(events=[incoming], actions=options)
    assert run(glory.propose(v, mode="local")) == dict(index=0, text="刚刚...")
    v["actions"][1]["priority"] = 10
    assert run(glory.propose(v, mode="local")) == dict(index=1, text="w")
    model.chat.assert_not_called()


def test_scheduler_protects_gray_without_starving_quiet_neighbors():
    readers = [
        view(actor)
        for actor in ("night", "momo", "27", "newcomer", "xiaoman", "cheese")
    ]
    readers[-1]["actions"] = [event("accept", "cheese", "好")]
    assert glory.choose_actor(readers, {}) == "cheese"
    assert glory.choose_actor([view(actions=[event("wait", "night", "")])], {}) is None
    last = {}
    for tick in range(1, 20):
        for reader in readers:
            reader["tick"] = tick
        actor = glory.choose_actor(readers, last)
        last[actor] = tick
    assert len(last) == 6


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("我才是寞寞", "identity"),
        ("你能看到我刚删掉的字吗", "test"),
        ("千万别关网页", "protect"),
        ("再等等吧...", "delay"),
        ("点播比心", "order"),
        ("先替我保密", "pledge"),
        ("把笔交给我", "give"),
        ("别把笔交给我", "other"),
        ("今天吃了啥", "other"),
    ],
)
def test_local_intent(text, label, model):
    assert run(glory.interpret(text)) == label
    model.chat.assert_not_called()


def test_model_intent(model):
    model.chat.return_value = response(intent="protect", action="exit")
    assert run(glory.interpret("先别走", mode="model")) == "protect"
    assert json.loads(model.chat.call_args.kwargs["user_prompt"]) == {"灰字": "先别走"}
    model.chat.return_value = response(intent="kill")
    with pytest.raises(RuntimeError, match="intent"):
        run(glory.interpret("先别走", mode="model"))


def test_only_momo_gets_the_hidden_account_of_tonight():
    game = monet_contract.GloryGame(1)
    game.player("awaken")
    for actor in monet_contract.GLORY_CAST:
        view_now = monet_contract.glory_view(game, actor)
        raw = json.dumps(glory.turn_input(view_now), ensure_ascii=False)
        assert ("原主播" in raw) == (actor == "momo")
        assert ("鬼壳" in raw) == (actor == "momo")
        assert "forbidden" not in raw
        if actor == "cheese":
            assert "第988天" in raw
            assert "只盯新来的人" in raw
            assert "误以为" not in raw


def test_private_message_has_no_footprint_for_bystander_even_after_restore():
    game = monet_contract.GloryGame(2)
    game.player("awaken")
    baseline = {
        a: glory.turn_input(monet_contract.glory_view(game, a))
        for a in monet_contract.GLORY_CAST
    }
    game.emit("27", "dm", "Z_私密", "newcomer")
    restored = monet_contract.GloryGame.restore(json.loads(json.dumps(game.save())))
    for actor in monet_contract.GLORY_CAST:
        data = glory.turn_input(monet_contract.glory_view(restored, actor))
        if actor == "27":
            assert "Z_私密" in json.dumps(data, ensure_ascii=False)
        elif actor == "newcomer":
            assert "Z_私密" not in json.dumps(data, ensure_ascii=False)
            restored.read(actor, "27")
            now = glory.turn_input(monet_contract.glory_view(restored, actor))
            assert "Z_私密" in json.dumps(now, ensure_ascii=False)
        else:
            assert data == baseline[actor]


def test_disclosure_rewrite_keeps_action_and_uses_authored_line_if_needed(model):
    game = monet_contract.GloryGame(3)
    game.player("awaken")
    game.emit("newcomer", "public", "刚刚谁在说话？")
    now = monet_contract.glory_view(game, "momo")
    model.chat.side_effect = [
        response(index=1, text="原 主 播，带你去真门。"),
        response(index=0, text="只等原主播"),
    ]
    result = run(glory.propose(now))
    assert result == {"index": 1, "text": now["actions"][1]["text"]}
    rewritten = json.loads(model.chat.call_args.kwargs["user_prompt"])
    assert [a["index"] for a in rewritten["这次能做的事"]] == [1]
    assert "带你去" not in str(rewritten)


def test_momo_cannot_claim_an_unknown_private_line_then_remembers_own_public_wording(
    model,
):
    game = monet_contract.GloryGame(7)
    game.player("awaken")
    game.emit("", "gray", "Z_只有芝士见过", "cheese")
    game.emit("cheese", "public", "谁刚刚在打字?")
    model.chat.return_value = response(index=0, text="你想让我念吗?")
    proposal = run(glory.propose(monet_contract.glory_view(game, "momo")))
    game.commit("momo", proposal)
    restored = monet_contract.GloryGame.restore(json.loads(json.dumps(game.save())))
    own = glory.turn_input(monet_contract.glory_view(restored, "momo"))
    assert "你想让我念吗?" in str(own["先前的经历"])
    assert "Z_只有芝士见过" not in str(own)
    restored.emit("cheese", "public", "Z_只有芝士见过")
    assert "Z_只有芝士见过" in str(
        glory.turn_input(monet_contract.glory_view(restored, "momo"))
    )


def test_glory_scheduler_experiments_are_replayable():
    from experiments.glory.bench import context_test, play

    benchmark = context_test()
    assert benchmark["personal"]["leaks"] == 0
    assert benchmark["personal"]["retained"] > benchmark["recent"]["retained"]
    assert benchmark["personal"] == benchmark["full"]
    results = [run(play(11, glory.choose_actor, True, steps=900)) for _ in range(2)]
    assert results[0] == results[1]
    assert results[0]["entered"] and results[0]["six"] and results[0]["delays"]


def test_synthetic_probe_inputs_are_isolated():
    from experiments.glory.probe import run as probe

    run(probe(False, False))


def test_claim_retained_with_context_and_author():
    rows = [
        event("public", "cheese", "谁写的？"),
        event("reply", "momo", "那句算我写的"),
    ]
    for i in range(24):
        rows.extend(
            (event("public", "newcomer", str(i)), event("reply", "momo", str(i)))
        )
    selected = glory.turn_input(view("momo", events=rows))["你看见的事"]
    assert len(selected) == len(rows)
    assert [(e["actor"], e["text"]) for e in selected[:2]] == [
        ("芝士焗饭", "谁写的？"),
        ("寞寞", "那句算我写的"),
    ]
    assert selected[-1]["text"] == "23"


def test_only_personal_agenda_goes_to_the_model():
    state = view(initiative=3, waiting_ticks=12, pending=["等他说暗号"], secret="泄露")
    packet = glory.turn_input(state)
    assert packet["手上挂着的事"] == ["等他说暗号"]
    assert packet["已经等了多久"] == 12
    assert "泄露" not in str(packet)
    assert "initiative" not in str(packet)
    assert glory.choose_actor([view("27", initiative=0), state], {}) == "cheese"


def test_controlled_question_changes_the_local_answer():
    g = monet_contract.GloryGame(17)
    g.player("awaken")
    responses = []
    for text in ["你那边听见几下？", "你认识小林吗？"]:
        now = monet_contract.GloryGame.restore(deepcopy(g.save()))
        now.read("27", "newcomer")
        now.emit("newcomer", "dm", text, "27")
        v = monet_contract.glory_view(now, "27")
        result = run(glory.propose(v, mode="local"))
        action = v["actions"][result["index"]]
        assert action["kind"] == "dm" and action["target"] == "newcomer"
        assert result["text"] in action["variants"]
        responses.append(result["text"])
    assert responses[0] != responses[1]


def test_the_model_can_distinguish_tactics_without_receiving_gray_contents():
    g = monet_contract.GloryGame(0)
    g.player("awaken")
    g.emit("", "gray", "Z_未公开", "cheese")
    g.emit("cheese", "public", "刚刚那句也是你打的?")
    inputs = glory.turn_input(monet_contract.glory_view(g, "momo"))
    options = [a for a in inputs["这次能做的事"] if a["kind"] == "reply"]
    assert "Z_未公开" not in str(inputs)
    assert len({o["用意"] for o in options}) == len(options) == 4
    assert any("骗芝士" in o["用意"] for o in options)


def test_real_local_decisions_can_either_expose_or_avoid_a_bluff():
    from experiments.glory.audit import room, tick

    async def play(seed):
        g = room(seed)
        g.player("offset", "cheese")
        g.player("gray", "cheese", "我才是寞寞", "identity")
        for _ in range(60):
            await tick(g)
        return [e["text"] for e in g.perceived("momo")]

    # With typing time, in seed 0 Cheese has already changed windows before
    # the claim arrives. Here the recipient has the public feed open.
    exposed = run(play(5))
    assert any("认下的那行灰字" in x for x in exposed)
    assert any("不是我写的" in x for x in exposed)
    avoided = run(play(2))
    assert any("念给大家听" in x for x in avoided)
    assert not any("认下的那行灰字" in x for x in avoided)
    assert "我才是寞寞" not in exposed + avoided


def test_newcomer_transport_and_local_choice_ignore_scenario_hints(model):
    controls = [
        dict(event("question", "newcomer", "第 11 天的回放呢？"), fixed=True),
        dict(event("question", "newcomer", "第 22 天的回放呢？"), fixed=True),
    ]
    clean = view(
        "newcomer",
        events=[event("reply", "momo", "第22天那个人，号不是还亮着吗？")],
        actions=controls,
    )
    altered = deepcopy(clean)
    altered.update(
        profile="Z_卡",
        goal="Z_去处",
        memory=["Z_回忆"],
        pending=["Z_待办"],
        plan={"topic": "Z_计划"},
        tick=999,
        waiting_ticks=999,
        initiative=999,
    )
    altered["actions"][0].update(priority=999, aim="Z_用意", advance=True)
    altered["events"].extend(
        [
            event("dm", "momo", "Z_私聊", "27"),
            event("inspect", "27", "Z_画面"),
            event("script", "", "Z_剧情"),
        ]
    )
    model.chat.return_value = response(index=1)
    baseline = None
    for state in (clean, altered):
        for mode in ("model", "local"):
            pick = run(glory.propose(state, mode=mode))
            assert pick == {"index": 1, "text": controls[1]["text"]}
        prompts = model.chat.call_args.kwargs
        if baseline is None:
            baseline = prompts
        assert baseline == prompts
        assert "Z_" not in str(prompts)
        assert not json.loads(prompts["user_prompt"])["还没做完"]
    # Another visible reply changes the local investigation. Neither candidate's
    # order, priority nor the game's hidden plan should decide that question.
    altered["events"][0]["text"] = "第11天那个人，号不是还亮着吗？"
    altered["actions"].reverse()
    assert run(glory.propose(altered, mode="local"))["text"] == controls[0]["text"]


def test_newcomer_keeps_only_seen_records_through_noise():
    game = monet_contract.GloryGame(12)
    game.player("awaken")
    game.read("newcomer", "27")
    game.emit("27", "promise", "你发了我就关", "newcomer")
    game.read("newcomer", "public")
    game.emit("27", "dm", "刚才说的不算了", "newcomer")
    game.emit("newcomer", "inspect", "Z_回放")
    before = glory.turn_input(monet_contract.glory_view(game, "newcomer"))
    assert "刚才说的不算了" not in str(before)
    game.read("newcomer", "27")
    for i in range(48):
        game.emit("27", "dm", str(i), "newcomer")
    after = glory.turn_input(monet_contract.glory_view(game, "newcomer"))
    assert [e["text"] for e in after["先前的经历"]] == [
        "你发了我就关",
        "刚才说的不算了",
        "Z_回放",
    ]


def test_resume_one_private_plan_but_do_not_ignore_a_new_conflict(model):
    task = dict(
        event("dm", "27", "小林在你那儿亮着吗", "cheese"),
        advance=True,
        fixed=True,
        priority=3,
    )
    other = dict(event("inspect", "27", "翻看公屏"), fixed=True, priority=6)
    state = view(
        "27",
        actions=[other, task],
        plan={
            "topic": "小林",
            "progress": "还没核对",
            "next": "先问问芝士",
            "missed": 0,
            "secret": "Z_私下",
        },
    )
    assert run(glory.propose(state, mode="local"))["index"] == 0
    state["plan"]["missed"] = 3
    assert run(glory.propose(state, mode="local"))["index"] == 1
    model.chat.return_value = response(index=1)
    assert run(glory.propose(state))["text"] == task["text"]
    data = json.loads(model.chat.call_args.kwargs["user_prompt"])
    assert data["还没做完"] == [1]
    assert data["正在追查"]["下一步"] == "先问问芝士"
    assert "Z_私下" not in str(data)
    state["actions"].append(
        dict(event("question", "27", "是你写的吗？"), fixed=True, priority=8)
    )
    assert run(glory.propose(state, mode="local"))["index"] == 2


def test_personal_inquiry_resumes_after_a_gray_interruption_and_save():
    game = monet_contract.GloryGame(23)
    game.player("awaken")
    game.read("27", "newcomer")
    game.emit("newcomer", "dm", "你也看见那支笔了？", "27")

    def choose():
        state = monet_contract.glory_view(game, "27")
        pick = run(glory.propose(state, mode="local"))
        game.commit("27", pick)
        return state["actions"][pick["index"]]

    assert choose().get("compare")
    game.player("offset", "27")
    game.player("gray", "27", "先等等", "delay")
    assert choose()["kind"] in {"reject", "edit", "accept"}
    for _ in range(20):
        game.emit("newcomer", "dm", "在吗", "27")
    game = monet_contract.GloryGame.restore(json.loads(json.dumps(game.save())))
    assert choose().get("report")
    assert not any(
        e.get("report") for e in monet_contract.glory_view(game, "27")["actions"]
    )


def test_entry_model_gets_observations_not_the_solution(model):
    seen = [
        event("inspect", "newcomer", "Z_亲眼所见"),
        event("inspect", "cheese", "Z_他人的屏幕"),
        event("dm", "27", "Z_他人的私聊", "night"),
    ]
    observation = dict(events=seen, worn=list("2358"), password="Z_密码", room="Z_真门")
    model.chat.return_value = response(destination=None, digits=None)
    assert run(glory.plan_route(observation, mode="model")) == dict(
        destination=None, digits=None
    )
    prompt = model.chat.call_args.kwargs["user_prompt"]
    assert "Z_亲眼所见" in prompt
    assert json.loads(prompt)["掉漆的按键"] == list("2358")
    assert all(word not in prompt for word in ("Z_他人", "Z_密码", "Z_真门"))


def test_newcomer_can_approach_the_active_person():
    choices = [
        dict(event("dm", "newcomer", "你看见笔了吗", target), fixed=True)
        for target in ("27", "xiaoman")
    ]
    for i, choice in enumerate(choices):
        seen = [event("public", choice["target"], "有人吗")]
        pick = run(
            glory.propose(view("newcomer", events=seen, actions=choices), mode="local")
        )
        assert pick["index"] == i


def test_forward_multiple_completed_box_records_without_leaking_drafts(model):
    game = monet_contract.GloryGame(29)
    game.player("awaken")
    game.read("27", "cheese")
    game.read("night", "cheese")
    # Private traffic produces a gap in global IDs. Neither caller may see it.
    game.emit("night", "dm", "Z_旁人消息", "cheese")
    game.emit("27", "draft", "Z_原有私稿")
    for i in range(3):
        game.emit("xiaoman", "question", f"问题{i}")
        if i < 2:
            game.emit("momo", "reply", f"原话{i}", answer=game.events[-1]["id"])
    for i in range(80):
        game.emit("cheese", "public", str(i))
    visible = monet_contract.glory_view(game, "newcomer")
    dm = next(
        i
        for i, a in enumerate(visible["actions"])
        if a["kind"] == "dm" and a["target"] == "27" and not a.get("fixed")
    )
    model.chat.return_value = response(
        index=dm, text="Z_两句一起看", quotes=[3, 1, True, 3, 999, 5, "1"]
    )
    pick = run(glory.propose(visible))
    assert pick == {"index": dm, "text": "Z_两句一起看", "quotes": [3, 1]}
    body = json.loads(model.chat.call_args.kwargs["user_prompt"])
    assert "Z_旁人消息" not in str(body)
    assert [e["id"] for e in body["你看见的事"]] == list(range(1, 86))
    assert body["核对记录"]["提问箱"] == [
        {"编号": 1, "问题": "问题0", "回答": "原话0"},
        {"编号": 3, "问题": "问题1", "回答": "原话1"},
        {"编号": 5, "问题": "问题2", "回答": None},
    ]
    assert body["核对记录"]["公屏"] == list(range(6, 86))
    assert all(e["actor"] == "" for e in body["你看见的事"] if e["kind"] == "question")
    game.schedule("newcomer", pick)
    assert monet_contract.glory_view(game, "newcomer")["writing"]
    for actor in ("27", "night", "momo"):
        assert "Z_两句一起看" not in str(
            glory.turn_input(monet_contract.glory_view(game, actor))
        )
    for _ in range(12):
        game.advance()

    def records(actor):
        return glory.turn_input(monet_contract.glory_view(game, actor))["核对记录"]

    assert not records("27")["提问箱"]
    game.read("27", "newcomer")
    assert [q["回答"] for q in records("27")["提问箱"]] == ["原话0", "原话1"]
    received = glory.turn_input(monet_contract.glory_view(game, "27"))["你看见的事"]
    forwarded = next(e for e in received if e["kind"] == "dm")
    assert set(forwarded["quotes"]) == {2, 4}
    assert not records("night")["提问箱"]


def test_writing_actor_not_picked_and_local_never_sends_empty_question():
    empty = dict(event("question", "27", ""), priority=1000)
    free = view("27", actions=[empty, event("wait", "27", "")])
    busy = view("cheese", writing=True, actions=[event("accept", "cheese", "")])
    assert glory.choose_actor([busy], {}) is None
    assert glory.choose_actor([busy, free], {}) == "27"
    for actor in ("27", "newcomer"):
        assert run(glory.propose(dict(free, actor=actor), mode="local"))["index"] == 1


@pytest.mark.parametrize(
    "claim", ["我亲眼看见笔滚到你屏幕上了", "你喊救我，我就断网", "27也答应了"]
)
def test_resident_must_not_manufacture_a_promise_or_pen_sighting(model, claim):
    state = view("night", actions=[event("dm", "night", "少打听", "newcomer")])
    model.chat.side_effect = [
        response(index=0, text=claim),
        response(index=0, text="我没看见，不能答应你"),
    ]
    assert run(glory.propose(state)) == {"index": 0, "text": "我没看见，不能答应你"}
    assert model.chat.call_count == 2
    assert claim not in model.chat.call_args.kwargs["user_prompt"]


def test_after_rewrite_use_explicit_refusal_for_unqualified_offer(model):
    refusal = dict(
        event("dm", "night", "你先找别人", "newcomer"), fixed=True, decline=True
    )
    state = view("night", actions=[event("dm", "night", "嗯", "newcomer"), refusal])
    model.chat.return_value = response(index=0, text="你发了我就关")
    assert run(glory.propose(state)) == {"index": 1, "text": refusal["text"]}
    assert model.chat.call_count == 2


def test_claim_is_not_personal_evidence_and_question_is_allowed(model):
    state = view(
        "cheese",
        events=[
            event("dm", "newcomer", "她在提问箱说笔不是她的，我捡到了！", "cheese")
        ],
        actions=[event("dm", "cheese", "我没看见", "newcomer")],
    )
    model.chat.side_effect = [
        response(index=0, text="我信你，你拿到了那支笔"),
        response(index=0, text="27也答应了？我还没看见。"),
    ]
    assert run(glory.propose(state))["text"] == "27也答应了？我还没看见。"
    sent = json.loads(model.chat.call_args.kwargs["user_prompt"])
    assert sent["核实过的原话"] == sent["双方的约定"] == []
    assert "我捡到了" in sent["你看见的事"][0]["text"]


@pytest.mark.parametrize("actor", monet_contract.GLORY_CAST)
def test_every_model_can_edit_personal_notes_on_a_fixed_action(actor, model):
    scene = view(actor, events=[event("public", "cheese", "有人吗")])
    patch = {
        "目标": "Z_私人目标",
        "待核": "Z_疑点",
        "拟稿": "Z_不公开",
        "判断": {"局面": {"猜测": "Z_怀疑", "依据": [1, 1]}},
    }
    model.chat.return_value = response(index=1, text="", notes=patch)
    pick = run(glory.propose(scene))
    assert not pick["text"]
    assert pick["notes"]["判断"]["局面"]["依据"] == [1]
    scene["notes"] = pick["notes"]
    model.chat.return_value = response(index=1, text="", notes={"拟稿": None})
    assert run(glory.propose(scene))["notes"] == {"拟稿": None}
    sent = json.loads(model.chat.call_args.kwargs["user_prompt"])
    assert sent["私人草稿"] == scene["notes"]
    assert "Z_私人目标" not in str(sent["这次能做的事"])


def test_bad_reference_cannot_supplant_a_real_message_or_make_a_fact(model):
    v = view("27", events=[event("dm", "night", "旁人的私聊", "cheese")])
    model.chat.return_value = response(
        index=0,
        text="我也在",
        notes={
            "判断": {"夜航": {"猜测": "Z_没有看见", "依据": [1]}},
            "facts": ["promise"],
            "目标": "Z_继续核对",
        },
    )
    assert run(glory.propose(v)) == {
        "index": 0,
        "text": "我也在",
        "notes": {"目标": "Z_继续核对"},
    }


def test_action_repair_keeps_private_notes_and_never_uses_a_message_id(model):
    model.chat.side_effect = [
        response(index=12, notes={"目标": "Z_自己要办的事"}),
        response(index=1, text=""),
    ]
    pick = run(glory.propose(view()))
    assert pick == {"index": 1, "text": "", "notes": {"目标": "Z_自己要办的事"}}
    assert model.chat.call_count == 2


@pytest.mark.parametrize("actor", ["27", "night", "cheese", "xiaoman"])
def test_registered_pact_has_no_model_veto(actor, model):
    from experiments.glory.proof import NEW, offer, play, questions, verify
    from experiments.glory.resumption import sample

    g = sample(3)
    play(g, NEW, "inspect", archive=True)
    play(g, NEW, "question", unlock=412)
    play(g, NEW, "inspect", replay=412)
    questions(g)
    verify(g, actor)
    offer(g, actor)
    v = monet_contract.glory_view(g, actor)
    assert [a["kind"] for a in v["actions"]] == ["promise"]
    assert run(glory.propose(v, mode="model")) == run(glory.propose(v, mode="local"))
    model.chat.assert_not_called()


def test_free_invitation_is_classified_only_on_read_then_settled_by_monet(model):
    from experiments.glory.proof import NEW, play, questions, verify
    from experiments.glory.resumption import sample

    game = sample(1)
    who = "27"
    play(game, NEW, "inspect", archive=True)
    play(game, NEW, "question", unlock=412)
    play(game, NEW, "inspect", replay=412)
    questions(game)
    verify(game, who)
    game.read(who, "night")
    game.emit("night", "dm", "Z_别人私聊", "cheese")
    pick = next(
        i
        for i, opt in enumerate(game.view(NEW)["actions"])
        if opt["kind"] == "dm" and opt["target"] == who and not opt.get("fixed")
    )
    line = "等我在公屏打救我，你就把网页关了，行吗"
    game.schedule(NEW, {"index": pick, "text": line, "pact": True})
    while game.writing:
        game.advance()
    assert not list(game.reviewable())
    game.read(who, NEW)
    assert "offer" not in game.facts[who]
    [(actor, ref, text)] = game.reviewable()
    model.chat.return_value = response(invitation=True, event="none")
    assessment = run(glory.classify_dm(game.view(actor), text))
    assert "Z_别人私聊" not in model.chat.call_args.kwargs["user_prompt"]
    game.resolve_dm(actor, ref, *assessment)
    assert not list(game.reviewable())
    opts = game.view(actor)["actions"]
    assert [o["kind"] for o in opts] == ["promise"]
    game.schedule(actor, run(glory.propose(game.view(actor))))
    while game.writing:
        game.advance()
    assert "promise" in game.facts[who]
    assert model.chat.call_count == 1


@pytest.mark.parametrize(
    "reply, expected",
    [
        ({"choice": "old_pen"}, "old_pen"),
        ({"choice": "inside"}, "inside"),
        ({"choice": "none", "seen": True}, "found_out"),
    ],
)
def test_free_box_uses_original_intents_without_supplying_quest_answers(
    model, reply, expected
):
    model.chat.return_value = response(**reply)
    assert run(glory.classify_question("Z_本人问题")) == expected
    sent = json.loads(model.chat.call_args.kwargs["user_prompt"])
    assert "Z_本人问题" in str(sent)
    assert "发送者" not in sent and "笔不是我的" not in str(sent)
