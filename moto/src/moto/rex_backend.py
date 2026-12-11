"""The Rex backend: workers in Rex terminal blocks, driven by the rex CLI.

A terminal is a Rex block id such as block:01a2..., and its tab is the Rex
window that holds it. spawn-session starts each worker as a tab in its repo's
session, so the Rex sidebar lists one row per repo. Every rex command takes a
block id where it wants a session, so no call here looks up a block's session.

Claude Code reports its state to Rex through the Program Status Protocol, so
the agent status comes from Rex itself. moto keeps a task's name in the
block's label. The tab's label is the task's title, and a task finds its
worker by block id.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from moto import remote
from moto.common import MotoError, run
from moto.driverstate import read_driver
from moto.sessions import session_pids

AGENTS_SCRIPT = Path(__file__).with_name("rex_agents.lua")
# rex exits with this status when no server answers.
UNREACHABLE = 4
# The CLI inside the Rex app, which matches the app's own server outside a
# Rex terminal, where the app updates itself past the Nix-pinned CLI.
APP_BINARY = Path(
    "/Applications/Rex.app/Contents/Helpers/Rex Server.rex/Contents/MacOS/rex"
)
# Labels Rex gives a block that nobody named.
DEFAULT_LABELS = ("shell",)
# Rex's status words, in the words Herdr uses. A turn that ends in an error
# is over all the same.
STATUS = {"error": "done"}
# Sessions that hold the driver and the long-running services, never a repo's.
KEPT_SESSIONS = ("moto", "background")
PASTE_START, PASTE_END = "\x1b[200~", "\x1b[201~"


def installed_binary() -> str | None:
    """The rex to run: inside Rex, the one beside the server that runs the
    terminal, which Rex names in REX_BIN_DIR, so client and server match."""
    if path := os.environ.get("REX_BIN_PATH"):
        return path
    folder = os.environ.get("REX_BIN_DIR")
    if folder and os.access(Path(folder) / "rex", os.X_OK):
        return str(Path(folder) / "rex")
    if os.access(APP_BINARY, os.X_OK):
        return str(APP_BINARY)
    return shutil.which("rex")


def rex_binary() -> str:
    return installed_binary() or "rex"


def rex_installed() -> bool:
    return installed_binary() is not None


def rex(
    *args: str, timeout: int = 30, stdin: str | None = None, host: str | None = None
) -> str:
    """Run rex against this machine's server, or the server of host."""
    if host:
        return remote.rex_at(host, *args, timeout=timeout, stdin=stdin)
    # Never start a server: moto only drives the one its workers run in.
    return run([rex_binary(), "--autostart=false", *args], timeout=timeout, stdin=stdin)


def at(terminal: str) -> tuple[str, dict[str, Any]]:
    """The block id of a terminal, and the rex arguments that reach its server."""
    block, host = remote.split(terminal)
    return block, ({"host": host} if host else {})


# The label of the window that holds the driver, kept by hand and by moto focus.
DRIVER_WINDOW = "driver"


def blocks(host: str | None = None) -> list[dict[str, Any]]:
    """Every terminal block on the server, or on host's, or none when no
    server runs. Another host that does not answer raises."""
    if host:
        found = json.loads(remote.rex_at(host, "do", str(AGENTS_SCRIPT)))
        return found if isinstance(found, list) else []
    command = [rex_binary(), "--autostart=false", "do", str(AGENTS_SCRIPT)]
    # rex do targets REX_BLOCK, and a background session keeps the id of a
    # block that may have closed since. With that block gone, rex refuses to
    # pick a session. The script lists every block, so it needs no target.
    env = {k: v for k, v in os.environ.items() if k != "REX_BLOCK"}
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=30, check=False, env=env
        )
    except FileNotFoundError as error:
        raise MotoError(f"Required executable not found: {command[0]}") from error
    if result.returncode == UNREACHABLE:
        return []
    if result.returncode:
        raise MotoError(result.stderr.strip() or "rex do failed")
    try:
        found = json.loads(result.stdout)
    except ValueError as error:
        raise MotoError("rex do returned no block list") from error
    return found if isinstance(found, list) else []


def checkout_folders(repo: Path) -> set[str]:
    """The repo's main checkout and its linked worktrees."""
    found = {str(repo)}
    try:
        listing = run(["git", "worktree", "list", "--porcelain"], cwd=str(repo))
    except (MotoError, OSError):
        return found
    for line in listing.splitlines():
        if line.startswith("worktree "):
            found.add(line.removeprefix("worktree "))
    return found


def repo_session(repo: Path, found: list[dict[str, Any]]) -> str | None:
    """The session that works on repo, found as init.lua's project_session
    does for Cmd+P, so the two agree: one labelled with the repo's name that
    has a terminal in the repo's checkouts, else one with most of its
    terminals there. The moto and background sessions count only for the repo
    that bears their name, which they hold whatever their terminals show."""
    folders = checkout_folders(repo)
    sessions: dict[str, list[int]] = {}
    labels: dict[str, str | None] = {}
    for block in found:
        session = block["session_id"]
        labels[session] = block.get("session_label")
        total_matched = sessions.setdefault(session, [0, 0])
        total_matched[0] += 1
        foreground, child = block.get("foreground") or {}, block.get("child") or {}
        if (foreground.get("cwd") or child.get("cwd")) in folders:
            total_matched[1] += 1
    best, best_matched = None, 0
    for session, (total, matched) in sessions.items():
        if labels[session] in KEPT_SESSIONS:
            if labels[session] == repo.name:
                return session
            continue
        if labels[session] == repo.name and matched > 0:
            return session
        if matched * 2 > total and matched > best_matched:
            best, best_matched = session, matched
    return best


def named_session(label: str) -> str | None:
    """The session labelled label, or None when there is none."""
    listing = json.loads(rex("ls", "--json")).get("sessions") or []
    return next((x["session_id"] for x in listing if x.get("label") == label), None)


def claim_session(session: str, repo: Path, found: list[dict[str, Any]]) -> None:
    """Rename a session that an older moto named after its one worker to the
    repo's name. A label the user chose is no worker's name, so it stays."""
    mine = [b for b in found if b["session_id"] == session]
    label = mine[0].get("session_label") if mine else None
    if not label or label == repo.name or label in KEPT_SESSIONS:
        return
    if label in {label_name(b.get("label")) for b in mine}:
        rex("session", "rename", session, repo.name)


def label_name(label: str | None) -> str | None:
    """The moto name in a block label, or None for a label Rex chose."""
    if not label or label in DEFAULT_LABELS or label.startswith("Block "):
        return None
    return label


def agent(block: dict[str, Any], host: str | None = None) -> dict[str, Any] | None:
    """A terminal block in the shape of a Herdr agent, or None when no
    program in it reports a status as an app, or the program has exited.
    A done record outlives its program, and --keep-open keeps the block."""
    if not block.get("child"):
        return None
    records = block.get("records")
    found = (
        [r for r in records if isinstance(r, dict)] if isinstance(records, list) else []
    )
    record = next((r for r in found if "id" not in r and r.get("app")), None)
    if record is None:
        return None
    child: dict[str, Any] = block.get("child") or {}
    foreground: dict[str, Any] = block.get("foreground") or {}
    word = record.get("state") or "unknown"
    app = record.get("effective_app") or record["app"]
    return {
        "pane_id": remote.join(block["block_id"], host),
        "agent": "claude" if app == "claude-code" else app,
        "agent_status": STATUS.get(word, word),
        # What the program says it does, as in "1 shell still running".
        "status_note": record.get("msg"),
        "agent_pid": (record.get("owner") or {}).get("pid"),
        # updated_at moves on every report, as Herdr's sequence does.
        "state_change_seq": record.get("updated_at"),
        "cwd": child.get("cwd"),
        "foreground_cwd": foreground.get("cwd"),
        "name": label_name(block.get("label")),
        "terminal_title_stripped": block.get("title"),
        "tab_id": block.get("window_id"),
        "workspace_id": block.get("session_id"),
    }


def agents() -> dict[str, dict[str, Any]]:
    """Every agent on this server, and on each other host a live task runs
    on. A host that does not answer shows its tasks' agents as unknown, so
    the watch neither closes them nor reads a turn end."""
    found = {a["pane_id"]: a for a in map(agent, blocks()) if a}
    for host, terminals in remote.hosts_in_use().items():
        try:
            listed = blocks(host)
        except (MotoError, ValueError, subprocess.TimeoutExpired):
            found |= {t: {"pane_id": t, "agent_status": "unknown"} for t in terminals}
            continue
        for block in listed:
            if live := agent(block, host):
                found[live["pane_id"]] = live
    return found


def prompt(_name: str, terminal: str, text: str) -> None:
    """Type the text and press Enter. Several lines go in as one paste, so a
    newline inside them does not submit early."""
    block, server = at(terminal)
    target = ("-s", block, "-b", block)
    if "\n" in text:
        rex("send", *target, stdin=PASTE_START + text + PASTE_END, **server)
        # Sent at once, a busy Claude can read the Enter as part of the paste.
        time.sleep(0.5)
    else:
        rex("send", *target, stdin=text, **server)
    rex("send-key", *target, "enter", **server)


def screen(terminal: str) -> str:
    block, server = at(terminal)
    return rex("capture", "-s", block, "-b", block, "--trim", **server)


def rename(terminal: str, name: str | None) -> None:
    block, server = at(terminal)
    # An empty label makes Rex name the block itself again.
    rex("block", "rename", "-s", block, block, name or "", **server)


def name_tab(terminal: str, tab: str) -> None:
    # The driver's window stays `driver`, whatever pane a task is moved to.
    if tab and terminal != read_driver().get("pane_id"):
        block, server = at(terminal)
        rex("window", "rename", "-s", block, tab, "claude", **server)


def close_tab(terminal: str, tab: str) -> None:
    """Close the worker's window, and its session when nothing else is left
    in it, so the sidebar keeps no empty row. The moto and background
    sessions stay, empty or not."""
    block, server = at(terminal)
    try:
        view = json.loads(rex("window", "ls", "-s", block, "--json", **server))
    except MotoError as error:
        if "not found" in str(error):
            return  # the block, and with it the session, is already gone
        raise
    windows = [w.get("window_id") for w in view.get("windows") or []]
    if windows in ([], [tab]) and view.get("label") not in KEPT_SESSIONS:
        rex("kill", block, **server)
    elif tab in windows:
        rex("window", "close", "-s", block, tab, **server)


def close_pane(terminal: str, _tab: str) -> None:
    block, server = at(terminal)
    try:
        rex("block", "close", "-s", block, block, **server)
    except MotoError:
        pass  # the block is already gone


def clear_held_mark(_terminal: str) -> None:
    """Rex never had a held mark."""


def others_in(tab: str, top: str, host: str | None = None) -> bool | None:
    try:
        found = blocks(host)
    except (MotoError, ValueError, subprocess.TimeoutExpired):
        return None
    for block in found:
        if block.get("window_id") == tab:
            continue
        for process in (block.get("child"), block.get("foreground")):
            folder = (process or {}).get("cwd") if isinstance(process, dict) else None
            if folder and Path(folder).is_relative_to(top):
                return True
    return False


def show(session: str, window: str | None = None) -> None:
    """Show the session, and its tab when given, in each Rex app, which only
    works while the app's Remote Control setting is on. A key bound in init.lua
    shows it without that setting, so a failure here is never an error."""
    try:
        clients = json.loads(rex("api", "call", "client.list"))["clients"]
    except (MotoError, ValueError, KeyError, subprocess.TimeoutExpired):
        return
    for client in clients:
        if (client.get("info") or {}).get("kind") != "app":
            continue
        request = {
            "client_id": client["client_id"],
            "action": "session.select",
            "args": {
                "session_id": session,
                **({"window_id": window} if window else {}),
            },
        }
        try:
            rex("api", "call", "client.perform", json.dumps(request))
        except (MotoError, subprocess.TimeoutExpired):
            pass  # Remote Control is off, or the app went away


def driver_block(
    home: Path,
    driver_pane: str | None,
    owned: set[str],
    session: str | None = None,
) -> dict[str, Any] | None:
    """The block the driver runs in.

    With the driver's recorded session, that is the block whose Claude process
    runs the session, in any folder, or None when none does. Without one, it
    is an agent started in home that no task owns, preferring the pane the
    driver last recorded, then one labelled driver. A worker spawned in home
    is never the driver.
    """
    if session:
        pids = session_pids(session)
        for block in blocks():
            if block["block_id"] in owned:
                continue
            for process in (block.get("child"), block.get("foreground")):
                if isinstance(process, dict) and process.get("pid") in pids:
                    return block
        return None
    found = []
    for block in blocks():
        if block["block_id"] in owned:
            continue
        live = agent(block) or {}
        # A terminal the app opened runs login, which reports no cwd.
        folder = live.get("cwd") or live.get("foreground_cwd")
        if folder and Path(folder).resolve() == home:
            found.append(block)
    found.sort(key=lambda b: (b["block_id"] != driver_pane, b.get("label") != "driver"))
    return found[0] if found else None


def first_move(sessions: list[dict], session: str) -> dict[str, str] | None:
    """The session.move arguments that put session at the top of the sidebar,
    right after `background` when that session is first. None when it is there."""
    ids = [s["session_id"] for s in sessions]
    behind_background = (
        bool(sessions)
        and sessions[0].get("label") == "background"
        and sessions[0]["session_id"] != session
    )
    slot = 1 if behind_background else 0
    if slot >= len(ids) or ids[slot] == session:
        return None
    return {"session_id": session, "before_session_id": ids[slot]}


def put_first(session: str) -> None:
    """Make this session the top of the sidebar, below `background` when that
    session exists, so its agent is number 1 after the background's."""
    listing = json.loads(rex("api", "call", "session.list"))["sessions"]
    if request := first_move(listing, session):
        rex("api", "call", "session.move", json.dumps(request))


def focus_driver(
    home: Path,
    command: list[str],
    driver_pane: str | None,
    owned: set[str],
    session: str | None = None,
) -> dict[str, str]:
    """Find the driver, starting command in a session named moto in home when
    none runs. A running driver keeps its place in the sidebar; a session
    this starts goes first. Returns the session, block and tab, for the caller
    to show: a key in init.lua shows them in the app that pressed it, and show
    tries every app. The tab matters because the session may hold others."""
    block = driver_block(home, driver_pane, owned, session)
    if block is None and session and (pids := session_pids(session)):
        raise MotoError(
            f"The driver's Claude session {session} runs as pid"
            + f" {', '.join(map(str, sorted(pids)))}, but no Rex block shows it."
            + " Focus starts no second driver. Close that process to start a new one."
        )
    if block:
        found = {
            "session_id": block["session_id"],
            "block_id": block["block_id"],
            "window_id": block["window_id"],
        }
    else:
        started = json.loads(
            rex(
                "new",
                "moto",
                "--cwd",
                str(home),
                "--window",
                DRIVER_WINDOW,
                "--keep-open",
                "--json",
                "--",
                *command,
                timeout=60,
            )
        )
        found = {
            "session_id": started["session_id"],
            "block_id": started["initial_windows"][0]["block_ids"][0],
            "window_id": started["initial_windows"][0]["window_id"],
        }
        rename(found["block_id"], "driver")
        put_first(found["session_id"])
    # A driver started by hand or by an older moto may carry another label.
    rex("window", "rename", "-s", found["block_id"], found["window_id"], DRIVER_WINDOW)
    rex("focus", "-s", found["block_id"], found["block_id"])
    return found


def pin(home: Path, owned: set[str], session: str | None = None) -> None:
    if block := driver_block(home, None, owned, session):
        put_first(block["session_id"])


def remove_worktree(terminal: str, tab: str, path: str, repo: str, force: bool) -> None:
    """Close the worker's tab, then remove its worktree with git, on the
    worker's host."""
    close_tab(terminal, tab)
    host = remote.split(terminal)[1]
    if remote.isdir_at(host, path):
        flags = ["--force"] if force else []
        remote.run_at(
            host, ["git", "worktree", "remove", *flags, path], cwd=repo, timeout=120
        )
