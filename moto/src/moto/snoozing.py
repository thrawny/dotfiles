from __future__ import annotations

import argparse
import json
import os
import re
import signal
import sys
import time
from typing import Any

from moto import backend, remote
from moto.backend import live_agents
from moto.checkouts import checkout_ok, has_ref, restore
from moto.closing import branch_checkout, close_own, owns_worktree, release_adopted
from moto.common import CLAUDE_HOME, MODEL_FLAGS, WORKER_ENV, MotoError, run
from moto.remote import isdir_at, run_at
from moto.roles import role_file
from moto.sessions import (
    find_session,
    session_cwd,
    session_dir,
    session_path,
    task_title,
    transcript,
)
from moto.spawning import spawn_session
from moto.store import (
    find_task,
    mark_seen,
    message_sender,
    read_tasks,
    record,
    tag,
    tasks_for_update,
)
from moto.whenstore import (
    add_when,
    cancel_whens,
    check_verdict,
    pr_check_command,
    tail,
)


def cmd_snooze(args: argparse.Namespace) -> int:
    """Park a task, or on one that is snoozed already, replace its wake check."""
    reason = " ".join(args.reason).strip()
    check = getattr(args, "until_check", None)
    automerge = getattr(args, "automerge", False)
    if automerge and not getattr(args, "until_pr", None):
        raise MotoError("--automerge goes with --until-pr")
    if until_pr := getattr(args, "until_pr", None):
        if check:
            raise MotoError("Pass --until-check or --until-pr, not both")
        # The counts are the ones the check compares against, so take them
        # before the task closes.
        check = pr_check_command(until_pr, automerge)
    already = bool(find_task(read_tasks(), args.agent).get("snoozed"))
    if already and not check:
        raise MotoError(
            f"{args.agent} is already snoozed; pass --until-pr or --until-check"
            + " to replace its wake check"
        )
    if not already and not reason:
        raise MotoError("Say why it waits: moto snooze TASK REASON")
    if already:
        assert check
        return replace_check(args, check, reason)
    if check:
        # Run before anything closes, so a check that errors or already
        # passes leaves the task as it was.
        verdict, output = check_verdict(check, os.getcwd())
        if verdict == "error":
            raise MotoError(f"{output}; {args.agent} was not snoozed")
        if verdict in ("pass", "settled"):
            printed = f" It printed:\n{tail(output)}" if output else ""
            raise MotoError(
                f"The check is over already, so {args.agent} was not snoozed.{printed}"
            )
    live = live_agents()
    with tasks_for_update() as tasks:
        task = find_task(tasks, args.agent)
        if task.get("snoozed"):
            raise MotoError(f"{args.agent} is already snoozed")  # raced a snooze
        agent = live.get(task["pane_id"])
        host = task.get("host")
        watches: list[int] = []
        if agent and agent.get("agent_status") == "working":
            # The babysit wait runs on the worker's host, out of reach of kill.
            watches = [] if host else babysit_watches(agent, processes())
            if not watches:
                raise MotoError(
                    f"{args.agent} is mid-turn; snooze it once the turn ends"
                )
        cwd, repo, linked = task["cwd"], task["repo"], owns_worktree(task)
        path = transcript(task, agent)
        if path or host:
            # A session the user started may have no name; its id is enough.
            title = task.get("title") or (agent or {}).get("terminal_title_stripped")
            session = path.stem if path else task["session"]
        else:
            title = task_title(task, agent)
            session = find_session(cwd, title)
        if linked:
            branch = task["branch"]
            exists = isdir_at(host, cwd)
            if (
                exists
                and run_at(host, ["git", "status", "--porcelain"], cwd=cwd).strip()
            ):
                raise MotoError(f"{args.agent}: the worktree has uncommitted changes")
            # All three keep the branch; wake checks it out again at the same path.
            if task.get("adopted"):
                release_adopted(task, tasks, True, False)
            elif exists:
                backend.remove_worktree(
                    task["pane_id"], task["tab_id"], cwd, repo, False
                )
        else:
            # The main checkout, or a worktree an adopted task shares, stays as
            # it is, on whatever branch it is on.
            try:
                branch = run_at(
                    host, ["git", "symbolic-ref", "--quiet", "--short", "HEAD"], cwd=cwd
                ).strip()
            except MotoError:
                branch = None  # detached HEAD
            close_own(task, tasks)
        stop_watches(watches)
        task["snoozed"] = {
            "session": session,
            "title": title,
            "reason": reason,
            "repo": repo,
            "cwd": cwd,
            "branch": branch,
            "worktree": linked,
            "at": time.time(),
        }
        record("snooze", args.agent, **task["snoozed"])
    print(f"Snoozed {args.agent} (session {session}); bring it back with moto wake")
    if check:
        brief = f"You were snoozed waiting on: {reason}. That wait looks over."
        name, _ = add_when(
            check, brief, args.agent, None, args.every, args.expires, time.time()
        )
        if name is None:
            print(
                "The check was over while it snoozed; moto wake brings it back,"
                + " moto close closes it."
            )
        else:
            print(
                f"Check {name} wakes it once `{check}` passes, every {args.every},"
                + f" giving up in {args.expires}."
            )
    return 0


# Rex's note for a Claude turn that ended while background shells still run.
SHELLS_LEFT = re.compile(r"(\d+) shells? still running")
# How Claude's Bash tool runs a command: in a shell that sources a snapshot of
# the user's shell, as eval '<command>' < /dev/null && pwd -P >| <file>.
TOOL_SHELL = re.compile(r"/shell-snapshots/.* eval '(.*)' < /dev/null && pwd -P")
# The babysit skill's wait, alone in its Bash call, perhaps after a cd.
BABYSIT_WAIT = re.compile(r"(cd [^;&|]+(;|&&) *)?prctl watch [^;&|`$()]*")


def processes() -> list[tuple[int, int, str]]:
    """Every process as (pid, parent pid, command line)."""
    found = []
    for line in run(["ps", "-ax", "-o", "pid=,ppid=,command="]).splitlines():
        pid, ppid, command = line.split(None, 2)
        found.append((int(pid), int(ppid), command))
    return found


def babysit_watches(
    agent: dict[str, Any], procs: list[tuple[int, int, str]]
) -> list[int]:
    """The background shells of a worker that only waits in the babysit skill.

    Empty unless two facts agree. Rex says the turn ended and names how many
    background shells still run. Each Bash tool shell under the worker's
    Claude runs prctl watch and nothing else. Rex's titles for those shells
    are the descriptions the model wrote, so they cannot tell the wait apart.
    """
    left = SHELLS_LEFT.fullmatch(agent.get("status_note") or "")
    pid = agent.get("agent_pid")
    if not left or not pid:
        return []
    shells = []
    for child, parent, command in procs:
        if parent != pid:
            continue
        tool = TOOL_SHELL.search(command)
        if not tool:
            continue  # an MCP server or another helper, not a Bash call
        if not BABYSIT_WAIT.fullmatch(tool.group(1).replace("'\"'\"'", "'")):
            return []
        shells.append(child)
    return shells if len(shells) == int(left.group(1)) else []


def stop_watches(shells: list[int]) -> None:
    """Stop each babysit watch with its process group, once the pane is shut,
    so the end of the watch cannot start a new turn first."""
    for shell in shells:
        try:
            os.killpg(shell, signal.SIGTERM)
        except ProcessLookupError:
            pass  # Claude stopped it on the way out


def replace_check(args: argparse.Namespace, check: str, reason: str) -> int:
    """Swap a snoozed task's wake check, leaving the task as it is.

    Nothing wakes, opens or is sent: the session, its worktree state and the
    snooze record stay, apart from the reason when a new one is given. The new
    check goes in first, so one that errors or already passes leaves the old
    check running. Every check that would wake the task then goes, the one the
    old snooze added included.
    """
    snooze = find_task(read_tasks(), args.agent)["snoozed"]
    reason = reason or snooze["reason"]
    brief = f"You were snoozed waiting on: {reason}. That wait looks over."
    name, output = add_when(
        check, brief, args.agent, None, args.every, args.expires, time.time()
    )
    if name is None:
        printed = f" It printed:\n{tail(output)}" if output else ""
        raise MotoError(
            f"The check is over already, so {args.agent}'s check was not"
            + f" replaced.{printed}"
        )
    old = cancel_whens(args.agent, keep=name)
    with tasks_for_update() as tasks:
        snoozed = find_task(tasks, args.agent).get("snoozed")
        if not snoozed:
            cancel_whens(args.agent)
            raise MotoError(f"{args.agent} was woken meanwhile; snooze it again")
        snoozed["reason"] = reason
        record("recheck", args.agent, reason=reason, check=check, replaced=old)
    gone = f", replacing {', '.join(old)}" if old else ""
    print(
        f"Check {name} wakes {args.agent} once `{check}` passes, every {args.every},"
        + f" giving up in {args.expires}{gone}. {args.agent} stays snoozed."
    )
    return 0


def cmd_wake(args: argparse.Namespace) -> int:
    text = " ".join(args.text).strip()
    sender = message_sender(read_tasks(), args.agent, text)
    session = wake_task(args.agent, text, sender)
    print(f"Woke {args.agent} on session {session}: moto watch covers it again")
    return 0


def check_branch(
    name: str, repo: str, branch: str | None, host: str | None = None
) -> None:
    """Refuse a wake that cannot bring the task's own worktree back.

    The branch must still exist, and no checkout but a linked worktree may
    have it, because a wake into the main checkout would work beside the
    sessions already there.
    """
    if branch:
        try:
            run_at(
                host,
                ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
                cwd=repo,
            )
        except MotoError:
            branch = None
    if not branch:
        raise MotoError(
            f"{name}: its branch is gone from {repo}, so wake cannot bring its"
            + " worktree back; moto close or moto drop ends the task"
        )
    found = branch_checkout(repo, branch, host)
    if found and not found[1]:
        raise MotoError(
            f"{name}: {found[0]} has {branch} checked out, and it is not the"
            + f" task's own worktree; switch {found[0]} to another branch, then wake"
        )


def wake_task(name: str, text: str, sender: str | None) -> str:
    """Bring a snoozed task back with text as its prompt, and return its session."""
    task = find_task(read_tasks(), name)
    snooze: dict[str, Any] | None = task.get("snoozed")
    if not snooze:
        raise MotoError(f"{name} is not snoozed")
    session = snooze["session"]
    repo = snooze.get("repo") or task["repo"]
    cwd = snooze.get("cwd") or task["cwd"]
    linked = snooze.get("worktree", bool(task.get("branch")))
    branch = snooze.get("branch") or task.get("branch")
    host = task.get("host")
    if host:
        return wake_remote(name, task, text, sender, host)
    path = session_path(cwd, session)
    if not path:
        raise MotoError(f"Session {session} is not in {CLAUDE_HOME / 'projects'}")
    if (
        linked
        and branch
        and not has_ref(repo, f"refs/heads/{branch}")
        and not checkout_ok(cwd)
    ):
        # code-sync deleted the merged branch; the session resumes on what it merged.
        what, linked = restore(repo, cwd, branch)
        print(f"moto: recreated {name}'s worktree {cwd} on {what}", file=sys.stderr)
    if linked:
        check_branch(name, repo, branch)
    # claude --resume finds a session only from the folder it ran in, which
    # can be another checkout than the task's.
    if path.parent != session_dir(cwd):
        if linked:
            # Resuming there would leave the task's worktree behind.
            raise MotoError(f"Session {session} ran outside the worktree {cwd}: {path}")
        folder = session_cwd(path)
        if not folder or not os.path.isdir(folder):
            raise MotoError(f"Session {session} ran in a folder that is gone: {path}")
        cwd = folder
    role = task.get("role")
    # A checkout that stayed may be a worktree an adopted task shared, not the
    # repo. A role's folder is in MOTO_HOME, which spawn-session takes as is.
    checkout = repo if linked or role else cwd
    command = ["spawn-session", "--json", "--repo", checkout, "--name", task["agent"]]
    if role:
        role_file(role)
        command += ["--cwd", cwd, "--env", f"MOTO_ROLE={role}"]
    if linked:
        command += ["--worktree", str(branch), "--path", cwd]
    elif not os.path.isdir(cwd):
        raise MotoError(f"The checkout {cwd} is gone")
    else:
        command += ["--env", f"{WORKER_ENV}=1"]
    if title := snooze.get("title") or task.get("title"):
        command += ["--title", title]
    command += ["--resume", session]
    if task.get("parent"):
        command.append("--child")
    # claude --resume starts on the default model, not the one the session used.
    for flag in MODEL_FLAGS:
        if value := task.get(flag):
            command += [f"--{flag}", value]
    stdin = f"{tag(sender)} {text}\n" if text else ""
    output = run(command, timeout=600, stdin=stdin)
    try:
        info: dict[str, Any] = json.loads(output)
    except ValueError as error:
        raise MotoError(f"spawn-session printed no JSON: {output.strip()}") from error
    return woken(name, info, cwd, title, session, text, sender, linked, branch)


def wake_remote(
    name: str, task: dict[str, Any], text: str, sender: str | None, host: str
) -> str:
    """Wake a task on another host in its own worktree there, or in the
    checkout it worked in. A branch that is gone ends it: a remote
    worktree is never rebuilt from what a merge left."""
    snooze: dict[str, Any] = task["snoozed"]
    session = snooze["session"]
    repo = snooze.get("repo") or task["repo"]
    cwd = snooze.get("cwd") or task["cwd"]
    linked = snooze.get("worktree", bool(task.get("branch")))
    branch = snooze.get("branch") or task.get("branch")
    if linked:
        check_branch(name, repo, branch, host)
    elif not isdir_at(host, cwd):
        raise MotoError(f"The checkout {cwd} is gone from {host}")
    command = ["--repo", repo if linked else cwd, "--name", task["agent"]]
    if linked:
        command += ["--worktree", str(branch), "--path", cwd]
    else:
        command += ["--env", f"{WORKER_ENV}=1"]
    if title := snooze.get("title") or task.get("title"):
        command += ["--title", title]
    command += ["--resume", session]
    if task.get("parent"):
        command.append("--child")
    for flag in MODEL_FLAGS:
        if value := task.get(flag):
            command += [f"--{flag}", value]
    stdin = f"{tag(sender)} {text}\n" if text else ""
    info = spawn_session(command, stdin, host)
    remote.forget_transcripts(host, session)
    return woken(name, info, cwd, title, session, text, sender, linked, branch)


def woken(
    name: str,
    info: dict[str, Any],
    cwd: str,
    title: str | None,
    session: str,
    text: str,
    sender: str | None,
    linked: bool,
    branch: str | None,
) -> str:
    """Record the pane a woken task came back in."""
    if info["cwd"] != cwd:
        print(
            f"moto: the worktree came back at {info['cwd']}, not {cwd}", file=sys.stderr
        )
    live = live_agents()
    with tasks_for_update() as tasks:
        task = find_task(tasks, name)
        for key in ("pane_id", "workspace_id", "tab_id", "cwd"):
            task[key] = info[key]
        task["title"] = title or task.get("title")
        task["session"] = session
        task.pop("closed_at", None)
        del task["snoozed"]
        mark_seen(task, live)
        if text:
            task["told"] = time.time()
        record(
            "wake",
            name,
            session=session,
            message=text or None,
            cwd=info["cwd"],
            branch=branch if linked else None,
            worktree=linked,
            **{"from": sender or "driver"},
            pane_id=info["pane_id"],
        )
    return session
