"""Test the router mounted by Momo, with isolated state and in-memory storage hooks."""
import os
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI

_state = TemporaryDirectory()
os.environ["MOMO_STATE"] = _state.name


def create_app(manager):
    from mogents import stage_routes
    from mogents.router import create_router

    stage_routes.set_manager(manager)
    app = FastAPI()
    app.include_router(create_router(record=Mock(), memes=Mock(**{"find.return_value": None}), on_name=Mock()))
    return app


@pytest.fixture(autouse=True)
def isolate_models(monkeypatch):
    from mogents import dialogue, stage_routes, websearch

    monkeypatch.setattr(dialogue, "client", lambda: stage_routes.get_manager().llm)
    monkeypatch.setattr(websearch, "warm", AsyncMock())
    yield
    stage_routes.set_manager(None)
