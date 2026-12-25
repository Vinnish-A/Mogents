"""Shared settings for Momo and Mogents."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import tomllib


KIMI_FLASH = "kimi-k3.2-flash"


@dataclass(frozen=True)
class LLMConfig:
    base_url: str
    api_key: str
    model: str = KIMI_FLASH
    timeout_sec: float = 20.0


def load_secrets(secrets_path: str | os.PathLike[str] | None = None) -> dict:
    path = Path(secrets_path or os.environ.get("MOMO_SECRETS_PATH") or
                Path(__file__).resolve().parents[2] / "config" / "secrets.toml")
    with path.open("rb") as file:
        return tomllib.load(file)


def load_llm_config(secrets_path: str | os.PathLike[str] | None = None) -> LLMConfig:
    base = os.environ.get("MOMO_LLM_BASE_URL")
    key = os.environ.get("MOMO_LLM_API_KEY")
    model = os.environ.get("MOMO_LLM_MODEL")
    if base and key:
        return LLMConfig(base.rstrip("/"), key, model or KIMI_FLASH)
    llm = load_secrets(secrets_path)["llm"]
    return LLMConfig(llm["base_url"].rstrip("/"), llm["api_key"], model or llm["model"])
