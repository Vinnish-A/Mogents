"""Load a fresh copy of the ASGI application against throwaway state."""

from contextlib import contextmanager
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
from secrets import token_hex
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch


@contextmanager
def isolated_host():
    """Never import a resident server instance or keep global config changes."""
    filename = Path(__file__).resolve().parents[3] / "server" / "glory.py"
    with TemporaryDirectory(prefix="glory_api_") as tmp:
        spec = spec_from_file_location("_glory_api_experiment", filename)
        host = module_from_spec(spec)
        with (
            patch.dict(os.environ, MOMO_STATE=tmp, GLORY_MODE="local"),
            patch.object(sys, "path", sys.path.copy()),
        ):
            spec.loader.exec_module(host)
        assert host.MODE == "local" and host.STATE == Path(tmp) / "glory"
        yield host


def seed_room(host, seed):
    # Scope the seed change to the disposable app. Keep session IDs unique.
    source = SimpleNamespace(randbits=lambda _: seed, token_hex=token_hex)
    return patch.object(host, "secrets", source)
