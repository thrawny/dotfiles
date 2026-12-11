from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from typing import Any

from moto import backend, remote
from moto.adopting import attach
from moto.backend import live_agents
from moto.common import DRIVER_ROLE, MotoError
from moto.driverstate import driver_session, read_driver, write_driver
from moto.store import (
    find_task,
    forked,
    pane_owner,
    read_tasks,
    task_for_session,
    tasks_for_update,
)


def cmd_attach(args: argparse.Namespace) -> int:
    if args.hook:
        try:
            attach_hook(json.loads(sys.stdin.read() or "{}"))
        except Exception:  # a session start must never fail on moto
            pass
        return 0
    if not args.agent:
        raise MotoError("Name the task to attach, or pass --hook")
    pane_id = args.pane or backend.here()
    if not pane_id:
        raise MotoError("Pass --pane, or run it from inside the worker's pane")
    live = live_agents()
    if (live.get(pane_id) or {}).get("agent") != "claude":
        raise MotoError(f"No live Claude agent in pane {pane_id}")
    with tasks_for_update() as tasks:
        task = find_task(tasks, args.agent)
        if task.get("snoozed"):
            raise MotoError(f"{args.agent} is snoozed; bring it back with moto wake")
        owner = pane_owner(tasks, pane_id)
        if owner == args.agent:
            raise MotoError(f"{args.agent} is already in pane {pane_id}")
        if owner:
            raise MotoError(f"Pane {pane_id} belongs to {owner}")
        attach(tasks, args.agent, pane_id, live)
    print(f"Attached {args.agent} to pane {pane_id}")
    return 0


def driver_elsewhere(pane_id: str) -> bool:
    """Whether the recorded driver pane is another pane, still running Claude.

    A pane recorded by another backend, such as a Herdr id after the move to
    Rex, never counts: its session cannot be this one's driver.

    A session in MOTO_HOME whose tab lacks MOTO_WORKER passes for the driver
    until spawn records its task, so it must not take a live driver's pane. If
    Herdr cannot answer, the new session takes the pane, as before.
    """
    recorded = read_driver().get("pane_id")
    if (
        not recorded
        or recorded == pane_id
        or backend.kind(recorded) != backend.kind(pane_id)
    ):
        return False
    try:
        agent = live_agents().get(recorded)
    except (MotoError, subprocess.TimeoutExpired):
        return False
    return bool(agent) and agent.get("agent") == "claude"


def attach_hook(payload: dict[str, Any]) -> None:
    """Claude's SessionStart hook, for startup, resume and clear.

    A task's own pane records its Claude session id. A session resumed in a
    pane no task owns moves the task with that session id to the pane. Reads
    tasks.json without the lock first, so the usual case costs no Herdr call.
    A fork gets a session id of its own, and the hook skips it anyway. A clear
    gives the task's own pane a new session, which moto handoff waits for.
    """
    pane_id = backend.here()
    session = payload.get("session_id")
    if not pane_id or not session or forked():
        return
    if remote.forwarding():
        # The task lives with the moto on another host, which records it there.
        remote.forward(
            {"command": "attach", "pane": remote.own_terminal(), "session": session}
        )
        return
    tasks = read_tasks()
    owner = pane_owner(tasks, pane_id)
    # A session moto focus started as the driver takes the record over, even
    # from a driver still running: moto watch hands lines to the recorded
    # session alone, so a new driver left unrecorded would get none.
    started_as_driver = os.environ.get("MOTO_ROLE") == DRIVER_ROLE
    # A session a task owns is that worker, whatever its role says.
    if (
        not owner
        and not task_for_session(tasks, session, follow=False)
        and driver_session(payload.get("cwd"))
        and (started_as_driver or not driver_elsewhere(pane_id))
    ):
        # A pane no task owns that driver_session accepts is the driver. A
        # scheduled job needs this to know where to send what it finds.
        write_driver(pane_id=pane_id, session=session)
        if backend.kind(pane_id) == backend.REX:
            # moto focus finds the Rex driver by this label when its pane is unknown.
            try:
                backend.rename(pane_id, DRIVER_ROLE)
            except (MotoError, subprocess.TimeoutExpired):
                pass
    if owner:
        if tasks[owner].get("session") != session:
            with tasks_for_update() as tasks:
                if owner in tasks and tasks[owner]["pane_id"] == pane_id:
                    marker = tasks[owner].get("handoff")
                    if marker and marker.get("old") != session:
                        marker.setdefault("new", session)
                    tasks[owner]["session"] = session
        return
    if not any(
        t.get("session") == session and not t.get("snoozed") for t in tasks.values()
    ):
        return
    # Herdr lists the agent by the time Claude runs this hook.
    live = live_agents()
    if pane_id not in live:
        return
    with tasks_for_update() as tasks:
        name = next(
            (
                n
                for n, t in tasks.items()
                if t.get("session") == session and not t.get("snoozed")
            ),
            None,
        )
        if name and not pane_owner(tasks, pane_id):
            attach(tasks, name, pane_id, live)
