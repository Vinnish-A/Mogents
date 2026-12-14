"""Configuration loader compatible with Momo's `config/secrets.toml` (`tools/_keys.py`)."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import tomllib


@dataclass(frozen=True)
class LLMConfig:
    base_url: str
    api_key: str
    model: str = "deepseek-flash"
    timeout_sec: float = 12.0


def load_llm_config(secrets_path: str | os.PathLike[str] | None = None) -> LLMConfig:
    """Load LLM configuration from env vars first, then `config/secrets.toml` (standalone or as Momo submodule)."""
    env_base = os.environ.get("MOMO_LLM_BASE_URL")
    env_key = os.environ.get("MOMO_LLM_API_KEY")
    env_model = os.environ.get("MOMO_LLM_MODEL")
    if env_base and env_key:
        return LLMConfig(
            base_url=env_base.rstrip("/"),
            api_key=env_key,
            model=env_model or "deepseek-flash",
        )

    candidates: list[Path] = []
    if secrets_path:
        candidates.append(Path(secrets_path))
    if os.environ.get("MOMO_SECRETS_PATH"):
        candidates.append(Path(os.environ["MOMO_SECRETS_PATH"]))

    repo_root = Path(__file__).resolve().parent.parent
    candidates.append(repo_root / "config" / "secrets.toml")
    # Support Mogents mounted as a submodule inside `Momo/Mogents` as well as sibling `../Momo`
    candidates.append(repo_root.parent / "config" / "secrets.toml")
    candidates.append(repo_root.parent / "Momo" / "config" / "secrets.toml")

    for path in candidates:
        if path.is_file():
            with path.open("rb") as f:
                data = tomllib.load(f)
            llm = data.get("llm", {})
            return LLMConfig(
                base_url=str(llm["base_url"]).rstrip("/"),
                api_key=str(llm["api_key"]),
                model=str(env_model or llm.get("model", "deepseek-flash")),
            )

    raise FileNotFoundError(
        "LLM credentials not found. Copy config/secrets.example.toml to config/secrets.toml "
        "or set MOMO_LLM_BASE_URL and MOMO_LLM_API_KEY."
    )
