"""Workers on other hosts, reached through Rex alone.

A task spawned with --host runs on another machine's Rex server, which
`rex hosts` names by a label. Its terminal is the block id with the label
after an @, as in block:01a2...@buildbox, so every pane call goes to that
server with `rex -S`. The task record stays in this machine's moto state.

Rex runs nothing on another host without a terminal, so a command there runs
in a short-lived block whose output comes back with `rex cp`. The worker
reports by copying a file into this machine's inbox, which the watch reads.
Its other moto commands run here, in such a block on this machine.
MOTO_INBOX, which spawn sets in the worker, says where that inbox is, and
MOTO_HOST the label this machine knows the worker's host by.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import socket
import subprocess
import tempfile
import time
import uuid
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from moto.common import MotoError, run, state_dir

SEP = "@"
INBOX_ENV = "MOTO_INBOX"
HOST_ENV = "MOTO_HOST"
# Sessions a command's short-lived block may open in, best first.
EXEC_SESSIONS = ("background", "moto")
# Copies of remote transcripts, refreshed when the agent's state moves.
TRANSCRIPT_STALE = 30
# An inbox file still unreadable after this long is broken, not half-copied.
INBOX_GRACE = 60


def split(terminal: str) -> tuple[str, str | None]:
    """The block id and host label of a terminal; no label for a local one."""
    block, sep, host = terminal.partition(SEP)
    return block, (host if sep else None)


def join(block: str, host: str | None) -> str:
    return f"{block}{SEP}{host}" if host else block


def forwarding() -> bool:
    """Whether this moto runs in a worker another host's moto watches."""
    return bool(os.environ.get(INBOX_ENV))


def supports_cp(binary: str) -> bool:
    try:
        result = subprocess.run(
            [binary, "--help"], capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return re.search(r"^\s+cp\s", result.stdout, re.M) is not None


@cache
def binary() -> str:
    """A rex that can copy files, which reaching another host needs. The
    Rex app's own CLI can lag behind the one on PATH."""
    from moto.rex_backend import installed_binary

    candidates = [installed_binary()]
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        candidates.append(str(Path(folder) / "rex"))
    for candidate in candidates:
        if candidate and os.access(candidate, os.X_OK) and supports_cp(candidate):
            return candidate
    raise MotoError("No rex with `rex cp` found; another host needs Rex 1.0 or newer")


def rex_at(host: str, *args: str, timeout: int = 30, stdin: str | None = None) -> str:
    return run(
        [binary(), "--autostart=false", f"--timeout={timeout}s", "-S", host, *args],
        timeout=timeout + 5,
        stdin=stdin,
    )


def copy(source: str, target: str, timeout: int = 60) -> None:
    """rex cp, where one side is LABEL:PATH."""
    run([binary(), "--autostart=false", "cp", source, target], timeout=timeout)


def home_relative(path: str) -> str:
    """A path for rex cp on another host, where ~ is that host's home."""
    return path.removeprefix("~/") if path.startswith("~/") else path


def exec_session(host: str) -> str:
    """A session on host for moto's short-lived blocks and copies. A server
    with none gets a background session, since rex cp needs one too."""
    listing = json.loads(rex_at(host, "ls", "--json")).get("sessions") or []
    if not listing:
        started = json.loads(rex_at(host, "new", EXEC_SESSIONS[0], "--json"))
        return started["session_id"]
    for label in EXEC_SESSIONS:
        for session in listing:
            if session.get("label") == label:
                return session["session_id"]
    return listing[0]["session_id"]


def exec_on(
    host: str,
    args: list[str],
    cwd: str | None = None,
    stdin: str | None = None,
    timeout: int = 120,
) -> tuple[int, str]:
    """Run a command on the host in a block that closes when it ends, and
    return its exit status and its output, stderr included.

    The block runs the login shell's environment, so PATH is the user's.
    Its files live in /tmp, and each run clears the ones older runs left.
    """
    name = f"/tmp/moto-exec-{uuid.uuid4().hex}"
    # Before any copy, which needs a session on host too.
    session = exec_session(host)
    with tempfile.TemporaryDirectory(prefix="moto-exec-") as local:
        source = "< /dev/null"
        if stdin is not None:
            Path(local, "in").write_text(stdin)
            copy(str(Path(local, "in")), f"{host}:{name}.in")
            source = f"< {name}.in"
        command = shlex.join(args)
        if cwd:
            folder = (
                '"$HOME"/' + shlex.quote(cwd[2:])
                if cwd.startswith("~/")
                else shlex.quote(cwd)
            )
            command = f"cd {folder} && {command}"
        wrapper = (
            "find /tmp -maxdepth 1 -name 'moto-exec-*' -mmin +60 -delete 2>/dev/null;"
            + f" ( {command} ) {source} > {name}.out 2>&1; echo $? > {name}.rc"
        )
        rex_at(
            host,
            "run",
            "-s",
            session,
            "--focus=false",
            "--wait",
            "--label",
            "moto",
            "--",
            "sh",
            "-c",
            wrapper,
            timeout=timeout,
        )
        copy(f"{host}:{name}.*", local + "/")
        try:
            code = int(Path(local, Path(name).name + ".rc").read_text().strip())
            output = Path(local, Path(name).name + ".out").read_text(errors="replace")
        except (OSError, ValueError) as error:
            raise MotoError(f"{args[0]} on {host} left no result") from error
    return code, output


def run_on(
    host: str,
    args: list[str],
    cwd: str | None = None,
    timeout: int = 120,
    stdin: str | None = None,
) -> str:
    code, output = exec_on(host, args, cwd, stdin, timeout)
    if code:
        raise MotoError(output.strip() or f"{args[0]} failed on {host}")
    return output


def run_at(
    host: str | None,
    args: list[str],
    cwd: str | None = None,
    timeout: int = 30,
    stdin: str | None = None,
) -> str:
    """common.run, on the host when there is one."""
    if host:
        return run_on(host, args, cwd, max(timeout, 60), stdin)
    return run(args, cwd=cwd, timeout=timeout, stdin=stdin)


def isdir_at(host: str | None, path: str) -> bool:
    if not host:
        return os.path.isdir(path)
    code, _ = exec_on(host, ["test", "-d", path])
    return code == 0


def remote_path(path: str) -> str:
    """A path on this machine as the same path under the other host's home."""
    full = Path(path).expanduser()
    if full.is_absolute() and full.is_relative_to(Path.home()):
        return "~/" + str(full.relative_to(Path.home()))
    return path


def own_names() -> set[str]:
    full = socket.gethostname().lower()
    return {full, full.split(".")[0]}


def driver_label(host: str) -> str:
    """The label the host's Rex server knows this machine by."""
    listing = json.loads(rex_at(host, "api", "call", "hosts.list")).get("hosts") or []
    names = own_names()
    for entry in listing:
        for endpoint in entry.get("endpoints") or []:
            name = (urlsplit(endpoint).hostname or "").lower()
            if name and (name in names or name.split(".")[0] in names):
                return entry["label"]
    raise MotoError(
        f"{host}'s Rex server has no host for this machine, so its workers could"
        + f" not report here; add one there with `rex hosts add LABEL ssh://{socket.gethostname()}`"
    )


def inbox() -> Path:
    return state_dir() / "inbox"


def worker_env(host: str) -> list[str]:
    """The variables a worker on host needs to report here."""
    inbox().mkdir(parents=True, exist_ok=True)
    return [f"{INBOX_ENV}={driver_label(host)}:{inbox()}", f"{HOST_ENV}={host}"]


def forward(payload: dict[str, Any]) -> None:
    """Copy a request into the inbox of the moto that watches this worker."""
    target = os.environ[INBOX_ENV].rstrip("/") + "/"
    with tempfile.TemporaryDirectory(prefix="moto-forward-") as folder:
        path = Path(folder) / f"{time.time_ns()}-{uuid.uuid4().hex[:8]}.json"
        path.write_text(json.dumps(payload))
        copy(str(path), target)


def run_at_watcher(argv: list[str], stdin: str | None) -> int:
    """Run a moto command on the machine whose moto watches this worker, as
    this worker's Claude session, and print what it printed. The session id
    is how that moto finds the calling task."""
    label = os.environ[INBOX_ENV].partition(":")[0]
    session = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    code, output = exec_on(
        label,
        ["env", f"CLAUDE_CODE_SESSION_ID={session}", "moto", *argv],
        stdin=stdin,
        timeout=900,
    )
    print(output, end="")
    return code


def own_terminal() -> str | None:
    """This worker's terminal as the watching moto names it."""
    block = os.environ.get("REX_BLOCK")
    return join(block, os.environ.get(HOST_ENV)) if block else None


def take_inbox() -> list[tuple[Path, dict[str, Any]]]:
    """The inbox's requests, oldest first. A file that is not JSON yet may
    still be copying, so it waits, unless it is old enough to be broken."""
    folder = inbox()
    if not folder.is_dir():
        return []
    found = []
    for path in sorted(folder.glob("*.json")):
        try:
            found.append((path, json.loads(path.read_text())))
        except ValueError:
            if time.time() - path.stat().st_mtime > INBOX_GRACE:
                path.rename(path.with_suffix(".broken"))
        except OSError:
            continue
    return found


def session_folder(cwd: str) -> str:
    """Where Claude keeps a folder's sessions, relative to the home directory."""
    return ".claude/projects/" + re.sub(r"[^A-Za-z0-9]", "-", cwd)


def transcript_copy(host: str, cwd: str, session: str, seq: Any = None) -> Path | None:
    """A local copy of a session's transcript on host, refreshed when the
    agent's state moved since the last copy, or when it got old. A copy
    that cannot be refreshed is still returned."""
    folder = state_dir() / "hosts" / host
    path = folder / f"{session}.jsonl"
    stamp = folder / f"{session}.seq"
    marker = json.dumps(seq)
    fresh = path.is_file() and (
        (seq is not None and stamp.is_file() and stamp.read_text() == marker)
        or (seq is None and time.time() - path.stat().st_mtime < TRANSCRIPT_STALE)
    )
    if fresh:
        return path
    folder.mkdir(parents=True, exist_ok=True)
    try:
        copy(f"{host}:{session_folder(cwd)}/{session}.jsonl", str(path))
        path.touch()
        stamp.write_text(marker)
    except (MotoError, subprocess.TimeoutExpired):
        pass
    return path if path.is_file() else None


def forget_transcripts(host: str, session: str | None) -> None:
    if session:
        folder = state_dir() / "hosts" / host
        for suffix in (".jsonl", ".seq"):
            (folder / f"{session}{suffix}").unlink(missing_ok=True)


def hosts_in_use() -> dict[str, list[str]]:
    """The terminals of each other host's live tasks, from the task table."""
    try:
        tasks = json.loads((state_dir() / "tasks.json").read_text()).get("tasks", {})
    except (OSError, ValueError):
        return {}
    found: dict[str, list[str]] = {}
    for task in tasks.values():
        if (host := task.get("host")) and not task.get("snoozed"):
            found.setdefault(host, []).append(task["pane_id"])
    return found
