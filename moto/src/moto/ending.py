from __future__ import annotations

import argparse
import json
from typing import Any

from moto.closing import cmd_close
from moto.common import MotoError, run
from moto.driverstate import wake_driver
from moto.snoozing import cmd_snooze
from moto.store import find_task, read_tasks
from moto.whenstore import WHEN_EVERY, WHEN_EXPIRES

# What the user did that ends a task, as the watch names it to moto end.
END_KINDS = ("wrap", "snooze", "pane")


def open_pr(url: str | None) -> str | None:
    """The PR's number when it is still open, or None."""
    if not url:
        return None
    try:
        pr = json.loads(run(["gh", "pr", "view", url, "--json", "state,number"]))
    except (MotoError, ValueError):
        return None
    return str(pr["number"]) if pr.get("state") == "OPEN" else None


def snooze_check(task: dict[str, Any]) -> dict[str, Any]:
    """The wake check the task's newest snooze report asked for, if any."""
    reports: list[dict[str, Any]] = task.get("reports") or []
    snoozes = [r for r in reports if r["kind"] == "snooze"]
    return snoozes[-1] if snoozes else {}


def cmd_end(args: argparse.Namespace) -> int:
    """Close or snooze a task the user ended, as the watch decided.

    The watch runs it in the background once the worker's turn has ended, so
    the driver needs no turn. A wrap closes the task, or snoozes it while its
    PR is open. A snooze report snoozes it, and a closed pane closes it. When
    close or snooze refuses, the driver gets a note with the reason.
    """
    reason = " ".join(args.text).strip()
    action = "snooze" if args.kind == "snooze" else "close"
    try:
        task = find_task(read_tasks(), args.agent)
        if args.kind == "wrap" and (number := open_pr(task.get("pr"))):
            action, reason = "snooze", f"PR #{number} in review"
        if action == "snooze":
            until = snooze_check(task) if args.kind == "snooze" else {}
            return cmd_snooze(
                argparse.Namespace(
                    agent=args.agent,
                    reason=[reason or "the user snoozed it"],
                    until_check=until.get("until_check"),
                    until_pr=until.get("until_pr"),
                    automerge=bool(until.get("automerge")),
                    every=WHEN_EVERY,
                    expires=WHEN_EXPIRES,
                )
            )
        return cmd_close(argparse.Namespace(agent=args.agent, force=False))
    except MotoError as error:
        why = {"wrap": "wrap", "snooze": "snooze report", "pane": "closed pane"}
        wake_driver(
            f"end-{args.agent}",
            f"{args.agent}: could not {action} it after its {why[args.kind]}: {error}",
            label="[watch]",
        )
        raise
