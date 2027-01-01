"""Ponytail, built in: every agent that the hub starts works by its rules, on whatever account, and nothing is written into an account's own settings.

The four files beside this one are those of https://github.com/DietrichGebert/ponytail 5.4.0, unchanged, under the license in LICENSE.
"""
import re
import tomllib
from pathlib import Path

HERE = Path(__file__).parent
LEVELS = ("off", "lite", "full", "ultra")
USUAL = "full"  # its own
_RULES = (HERE / "SKILL.md").read_text().split("\n---\n", 1)[1].strip()  # less what only a skill needs
_PROMPTS = {name: tomllib.loads((HERE / f"{name}.toml").read_text())["prompt"] for name in ("ponytail-review", "ponytail-audit")}
_COMMAND = re.compile(rf"/({'|'.join(_PROMPTS)}):?(?:\s+(.*))?", re.S | re.I)  # as the page's message box takes them


def rules(level, word="ACTIVE"):
    """What an agent is told at its start, in ponytail's own words. `word`: CHANGED, for one that is at work already."""
    return f"PONYTAIL MODE {word} — level: {level}\n\n{_RULES}" if level != "off" else "PONYTAIL MODE OFF" if word == "CHANGED" else ""


def spelled_out(text):
    """The human's /ponytail-review and /ponytail-audit as an agent gets them. The conversation keeps them as they were typed."""
    command = _COMMAND.fullmatch(text.strip())
    return f"{_PROMPTS[command[1].lower()]}\n\n{command[2] or ''}".strip() if command else text
