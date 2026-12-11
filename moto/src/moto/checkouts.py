"""Bring back a task's linked worktree after something removed its folder.

code-sync removes a merged worktree, whether or not a process works in it, and a user
may delete one by hand. A task still points at that folder, so the commands
that work in it recreate it first.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

from moto.common import MotoError, run
from moto.store import read_tasks


def checkout_ok(cwd: str) -> bool:
    """Whether cwd is still the top of a git checkout."""
    if not os.path.exists(os.path.join(cwd, ".git")):
        return False
    try:
        top = run(["git", "rev-parse", "--show-toplevel"], cwd=cwd).strip()
    except MotoError:
        return False
    return os.path.realpath(top) == os.path.realpath(cwd)


def needs_restore(task: dict[str, Any]) -> bool:
    """Whether the task works in a linked worktree whose folder is gone.

    A snoozed task gave its worktree up on purpose, and wake brings it back.
    A task in its repo's main checkout never had a worktree of its own.
    """
    # A worktree on another host is that host's; wake rebuilds none there.
    if task.get("snoozed") or not task.get("branch") or task.get("host"):
        return False
    cwd, repo = task.get("cwd"), task.get("repo")
    if not cwd or not repo or os.path.realpath(cwd) == os.path.realpath(repo):
        return False
    return os.path.isdir(repo) and not checkout_ok(cwd)


def has_ref(repo: str, ref: str) -> bool:
    try:
        run(["git", "rev-parse", "--verify", "--quiet", ref], cwd=repo)
    except MotoError:
        return False
    return True


def merged_commit(repo: str, branch: str) -> tuple[str, str] | None:
    """The merge commit and number of the branch's merged PR, fetched if needed."""
    try:
        prs = json.loads(
            run(
                ["gh", "pr", "list", "--head", branch, "--state", "merged"]
                + ["--limit", "1", "--json", "number,mergeCommit"],
                cwd=repo,
            )
        )
    except (MotoError, ValueError):
        return None
    oid = ((prs[0].get("mergeCommit") or {}).get("oid")) if prs else None
    if not oid:
        return None
    if not has_ref(repo, f"{oid}^{{commit}}"):
        try:
            run(["git", "fetch", "--quiet", "origin", oid], cwd=repo, timeout=60)
        except MotoError:
            return None
    return oid, str(prs[0]["number"])


def default_ref(repo: str) -> str:
    try:
        return run(
            ["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], cwd=repo
        ).strip()
    except MotoError:
        return "HEAD"


def checkout_args(repo: str, branch: str) -> tuple[list[str], str]:
    """The `git worktree add` arguments after the path, and what they check out.

    The branch if it still exists, here or on origin. Else the commit its
    merged PR made, else the default branch, both detached.
    """
    if has_ref(repo, f"refs/heads/{branch}"):
        return [branch], f"branch {branch}"
    if has_ref(repo, f"refs/remotes/origin/{branch}"):
        return ["-b", branch, "--track", f"origin/{branch}"], f"branch {branch}"
    if found := merged_commit(repo, branch):
        oid, number = found
        return ["--detach", oid], f"PR #{number}'s merge commit, detached"
    ref = default_ref(repo)
    return ["--detach", ref], f"{ref}, detached"


def restore(repo: str, cwd: str, branch: str) -> tuple[str, bool]:
    """Recreate the linked worktree at cwd. Return what it checked out, and
    whether that is the branch itself rather than a detached commit.

    A folder that is still there keeps its files: Claude may have written
    into it after the worktree went. Git checks the worktree out into a
    temporary folder, moves its .git file across, and fills in only the
    files the folder lacks.
    """
    # Git still lists a worktree whose folder vanished, with its branch.
    run(["git", "worktree", "prune"], cwd=repo)
    args, what = checkout_args(repo, branch)
    target = Path(cwd)
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        run(
            ["git", "worktree", "add", "--quiet", str(target), *args],
            cwd=repo,
            timeout=120,
        )
    else:
        staging = Path(tempfile.mkdtemp(prefix=f".{target.name}-", dir=target.parent))
        try:
            run(
                ["git", "worktree", "add", "--quiet", "--no-checkout", str(staging)]
                + args,
                cwd=repo,
                timeout=120,
            )
            (staging / ".git").replace(target / ".git")
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        run(["git", "worktree", "repair"], cwd=target)
        run(["git", "reset", "--quiet"], cwd=target)
        run(["git", "checkout-index", "--all", "--quiet"], cwd=target)
    # Imported here: spawn_session pulls in the backends, which a hook does not need.
    from moto.spawn_session import allow_direnv, copy_local_files

    copy_local_files(Path(repo), target)
    allow_direnv(target)
    return what, args[0] != "--detach"


def ensure_checkout(task: dict[str, Any]) -> None:
    """Recreate the task's worktree folder when it is gone, and say so on stderr."""
    if not needs_restore(task):
        return
    what, _ = restore(task["repo"], task["cwd"], task["branch"])
    print(
        f"moto: recreated {task['agent']}'s worktree {task['cwd']} on {what}",
        file=sys.stderr,
    )


def cmd_restore(args: argparse.Namespace) -> int:
    """Recreate a task's worktree: by name, by folder, or for a Claude hook."""
    if args.hook:
        try:
            payload = json.loads(sys.stdin.read() or "{}")
            folder = payload.get("cwd") or ""
            for task in read_tasks().values():
                if task.get("cwd") == folder:
                    ensure_checkout(task)
        except Exception:  # a tool call must never fail on moto
            pass
        return 0
    tasks = read_tasks()
    if args.agent:
        if args.agent not in tasks:
            raise MotoError(f"No task named {args.agent}")
        chosen = [tasks[args.agent]]
    else:
        folder = os.path.abspath(args.cwd or os.getcwd())
        chosen = [t for t in tasks.values() if t.get("cwd") == folder]
        if not chosen:
            raise MotoError(f"No task works in {folder}")
    for task in chosen:
        if needs_restore(task):
            ensure_checkout(task)
        else:
            print(f"{task['agent']}'s folder needs no restore")
    return 0
