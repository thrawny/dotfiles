from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from moto import remote
from moto.common import (
    BRIEF_FOOTER,
    CHILD_FOOTER,
    DRIVER_ROLE,
    MODEL_FLAGS,
    MOTO_HOME,
    SPAWN_DEFAULTS,
    USER_FOOTER,
    WORKER_ENV,
    MotoError,
    driver_flows,
    flow_line,
    run,
)
from moto.roles import role_file, role_folder
from moto.store import caller, read_tasks, record, tag, tasks_for_update


def start_worker(
    spec: dict[str, Any],
    prompt: str,
    parent: str | None,
    requested_by: str | None = None,
    user: bool = False,
) -> dict[str, Any]:
    """Open a worker's pane on this prompt and record its task.

    spec holds the spawn flags; prompt is the whole first message, its tag and
    footer included, because a scheduled job tags and footers its workers
    differently from the driver.
    """
    host = spec.get("host")
    repo = remote.remote_path(str(spec["repo"])) if host else str(spec["repo"])
    command = ["--repo", repo]
    for flag in (
        "cwd",
        "worktree",
        "base",
        "name",
        "resume",
        "pane",
        "group",
        *MODEL_FLAGS,
    ):
        if value := spec.get(flag):
            command += [f"--{flag}", str(value)]
    if role := spec.get("role"):
        command += ["--env", f"MOTO_ROLE={role}"]
    if not spec.get("worktree") and not spec.get("pane"):
        command += ["--env", f"{WORKER_ENV}=1"]
    if parent:
        command.append("--child")
    session = None
    if host and not spec.get("resume"):
        session = str(uuid.uuid4())
        command += ["--session-id", session]
    info = spawn_session(command, prompt, host)
    now = time.time()
    with tasks_for_update() as tasks:
        tasks[info["agent"]] = {
            "agent": info["agent"],
            "repo": info["repo"],
            "branch": info.get("branch"),
            "pane_id": info["pane_id"],
            "workspace_id": info["workspace_id"],
            "tab_id": info["tab_id"],
            "cwd": info["cwd"],
            "started": now,
            "told": now,
            "report": None,
            "pr": None,
            "seen": {"status": "working"},
        } | ({"parent": parent} if parent else {})
        if host:
            tasks[info["agent"]] |= {"host": host, "session": session}
        if user:
            tasks[info["agent"]] |= {"owner": "user", "owned_since": now}
        if requested_by:
            tasks[info["agent"]]["requested_by"] = requested_by
        if role:
            tasks[info["agent"]]["role"] = role
        if flow := spec.get("flow"):
            tasks[info["agent"]]["flow"] = flow
        # Kept so wake resumes the session on the model it started with.
        for flag in MODEL_FLAGS:
            if value := spec.get(flag):
                tasks[info["agent"]][flag] = value
        record(
            "spawn",
            info["agent"],
            repo=info["repo"],
            branch=info.get("branch"),
            worktree=info["cwd"] if info.get("branch") else None,
            session=spec.get("resume"),
            parent=parent,
            requested_by=requested_by,
            model=spec.get("model"),
            effort=spec.get("effort"),
            role=role,
            flow=spec.get("flow"),
            **({"owner": "user"} if user else {}),
            **({"host": host} if host else {}),
        )
    return info


def spawn_session(
    args: list[str], stdin: str, host: str | None = None
) -> dict[str, Any]:
    """Run spawn-session with these arguments, here or on host, and return
    what it printed. On host it opens the worker in that machine's Rex, with
    the variables the worker needs to report here, and the terminal it
    returns names the host."""
    command = ["spawn-session", "--json", *args]
    if host:
        for pair in remote.worker_env(host):
            command += ["--env", pair]
        output = remote.run_on(host, command, stdin=stdin, timeout=600)
    else:
        # Worktree creation, agent startup and the first prompt each wait on Herdr.
        output = run(command, timeout=600, stdin=stdin)
    try:
        info: dict[str, Any] = json.loads(output.strip().splitlines()[-1])
    except (ValueError, IndexError) as error:
        raise MotoError(f"spawn-session printed no JSON: {output.strip()}") from error
    if host:
        info["pane_id"] = remote.join(info["pane_id"], host)
    return info


def cmd_spawn(args: argparse.Namespace) -> int:
    brief = sys.stdin.read().strip()
    if not brief:
        raise MotoError("Pass the task brief on stdin")
    # A worker that starts its own worker watches it itself, unless it hands the
    # task to the driver, which then treats it as one it started.
    worker = caller(read_tasks())
    requested_by = worker if getattr(args, "to_driver", False) else None
    parent = None if requested_by else worker
    # The driver owns only the tasks it launches with a flow it is configured
    # to own. A worker owns the helpers it starts, whatever their flow.
    user = bool(getattr(args, "user", False)) or (
        parent is None and getattr(args, "flow", None) not in driver_flows()
    )
    if user:
        footer = USER_FOOTER
    elif parent:
        footer = CHILD_FOOTER.format(parent=parent)
    else:
        footer = BRIEF_FOOTER
    spec = {
        flag: getattr(args, flag, None)
        for flag in (
            "repo",
            "worktree",
            "base",
            "name",
            "resume",
            "pane",
            "group",
            "flow",
            "host",
            *MODEL_FLAGS,
        )
    }
    # A helper runs beside the worker that starts it, unless told otherwise.
    if parent and not spec["host"]:
        spec["host"] = read_tasks()[parent].get("host")
    if spec["host"] and (spec["pane"] or getattr(args, "role", None)):
        raise MotoError("--host opens a new tab on that host, so no --pane or --role")
    # A bare --worktree names the branch after the agent.
    if spec["worktree"] is True:
        spec["worktree"] = spec["name"]
    for flag, default in SPAWN_DEFAULTS.items():
        spec[flag] = spec[flag] or default
    if role := getattr(args, "role", None):
        if role == DRIVER_ROLE:
            raise MotoError("The driver role is the driver's; moto focus starts it")
        if spec["worktree"] or spec["pane"]:
            raise MotoError(
                "--role sessions work in MOTO_HOME's own folder, so they take no"
                + " --worktree or --pane"
            )
        role_file(role)
        spec |= {
            "repo": MOTO_HOME.resolve(),
            "cwd": role_folder(spec["repo"]),
            "role": role,
        }
    elif not spec["repo"]:
        raise MotoError("Pass --repo, or --role for a session in MOTO_HOME")
    opening = flow_line(spec["flow"], brief)
    info = start_worker(
        spec,
        f"{tag(parent)} {opening}{brief}\n\n{footer}\n",
        parent,
        requested_by,
        user,
    )
    if getattr(args, "json", False):
        print(json.dumps(info))
        return 0
    where = f"{Path(info['repo']).name} {info.get('branch') or '(main checkout)'}"
    print(f"Started {info['agent']} on {where}")
    if user:
        print(
            f"The user owns {info['agent']}; the driver hears only its --to-driver"
            + " reports."
        )
    elif parent:
        print(
            f"{info['agent']}'s done, question and blocked reports arrive in this"
            + f" pane once your turn ends, tagged as in [{info['agent']} done]."
            + " Answer it with moto tell."
        )
    elif requested_by:
        print(
            f"The driver watches {info['agent']}, so you cannot moto tell it."
            + " To pass anything on, moto report to the driver."
        )
    return 0
