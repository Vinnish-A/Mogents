"""The public nickname form and leaderboard must use the same review."""

import asyncio
from unittest.mock import Mock

import pytest

from mogents import dialogue, stage_routes, storage
from mogents.llm_client import CallMetrics
from mogents.monet_contract import rooms
from mogents.nickname import check_local_name


@pytest.mark.parametrize(
    "name, expected",
    [
        ("小林", False),
        ("寞寞", False),
        ("阿柚", False),
        ("在吗", False),
        ("Dashabi", False),
        ("我叫周杰伦", False),
        ("空白\u200b名", False),
        ("12345678", False),
        ("QQ1234567", False),
        ("add@site.cn", False),
        ("望子成龙", True),
        ("半杯热牛奶", True),
        ("李娜", True),
        ("草木皆兵", True),
    ],
)
def test_local_checks_match_form_and_board(room, name, expected):
    client, manager = room
    local, _ = check_local_name(name)
    assert local is expected
    stored = asyncio.run(stage_routes.review_nickname(name))
    assert len(rooms) == 0
    public = client.post("/api/name", json={"sid": "test-user", "name": name}).json()
    assert public == stored
    assert public["accepted"] is expected
    storage.note_verdict.assert_called_once_with(name, public)


def test_board_rechecks_never_escalate_live_name_rejections(room):
    client, mgr = room
    mgr.chat_structured.side_effect = lambda schema, **kw: (
        schema(verdict="reject", category="joke", confidence=0.95),
        CallMetrics(1),
    )
    for _ in range(4):
        assert asyncio.run(stage_routes.review_nickname("酱味大鸡"))["ui_tier"] == 1
    assert len(rooms) == 0
    for tier in (1, 2, 3):
        name = {"sid": "test-user", "name": "酱味大鸡"}
        assert client.post("/api/name", json=name).json()["ui_tier"] == tier


def test_budget_is_not_an_acceptance(room, monkeypatch):
    client, mgr = room
    monkeypatch.setenv("MOMO_PER_MIN", "0")
    assert (
        client.post("/api/name", json={"sid": "test-user", "name": "小林"}).status_code
        == 429
    )
    storage.note_verdict.assert_not_called()


@pytest.mark.parametrize("confidence,accepted", [(0.69, True), (0.70, False)])
def test_single_model_verdict_and_threshold(room, monkeypatch, confidence, accepted):
    client, mgr = room

    def verdict(schema, **kw):
        assert "live_search_suggestions" in kw["user_prompt"]
        return schema(
            verdict="reject", confidence=confidence, category="joke"
        ), CallMetrics(latency_ms=1)

    classify = Mock(side_effect=verdict)
    monkeypatch.setattr(mgr, "chat_structured", classify)
    response = client.post(
        "/api/name", json={"sid": "test-user", "name": "半杯热牛奶"}
    ).json()
    assert response["confidence"] == confidence and response["accepted"] is accepted
    classify.assert_called_once()


def test_bad_model_output_does_not_pass(room, monkeypatch):
    client, mgr = room
    monkeypatch.setattr(
        mgr, "chat_structured", lambda schema, **kw: schema(verdict="unknown")
    )
    assert (
        client.post(
            "/api/name", json={"sid": "test-user", "name": "半杯热牛奶"}
        ).status_code
        == 503
    )
    storage.note_verdict.assert_not_called()


def test_one_packaged_profanity_dictionary():
    assert dialogue.profane_hit("妓院")
    assert not check_local_name("妓院")[0]
    assert not dialogue.profane_hit("草木皆兵")
    assert check_local_name("草木皆兵")[0]
