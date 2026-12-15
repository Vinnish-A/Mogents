"""Speech instructions. Only project static card text here, never player input or replies."""

from pathlib import Path

VOICE = (
    Path(__file__).with_name("data").joinpath("voice.md").read_bytes().decode("utf-8")
)


def speech_prompt(task: str) -> str:
    return VOICE + "\n\n" + task


