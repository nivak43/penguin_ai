"""Loads ai-services/.env (KEY=value lines) without overriding variables already set."""
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def load_env_file(file: Path | str = ROOT / ".env") -> None:
    try:
        text = Path(file).read_text(encoding="utf-8")
    except OSError:
        return
    for line in text.splitlines():
        if line.strip().startswith("#"):
            continue
        match = _LINE.match(line)
        if not match:
            continue
        value = match.group(2)
        quoted = re.fullmatch(r"([\"'])(.*)\1", value)
        if quoted:
            value = quoted.group(2)
        if value != "" and match.group(1) not in os.environ:
            os.environ[match.group(1)] = value


def log(*parts: object) -> None:
    print("[ai-services]", *parts, file=sys.stderr, flush=True)
