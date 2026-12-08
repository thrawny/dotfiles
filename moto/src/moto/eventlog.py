from __future__ import annotations

import argparse
import json
from typing import Any

from moto.common import state_dir


def read_events() -> list[dict[str, Any]]:
    try:
        lines = (state_dir() / "events.jsonl").read_text().splitlines()
    except FileNotFoundError:
        return []
    events: list[dict[str, Any]] = []
    for line in lines:
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    return events


def cmd_log(args: argparse.Namespace) -> int:
    """Print the event log, or one task's lines of it."""
    try:
        lines = (state_dir() / "events.jsonl").read_text().splitlines()
    except FileNotFoundError:
        lines = []
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if args.agent in (None, event.get("agent")):
            print(line)
    return 0
