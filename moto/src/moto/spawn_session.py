"""Start a new agent session in a Herdr tab and give it a task brief.

Run inside the Herdr TUI, it opens a Herdr tab. Run inside a Rex terminal, it
starts a tab in its repo's Rex session. Run inside an hc terminal, such as one in
the Herdr desktop app, it starts an hc terminal labelled with the app space and tab
it shows in. A new worktree goes where git-worktree-go says, under Herdr
too; under Rex and hc moto makes it with git.

The brief is read from stdin. The session opens in the repo's Herdr workspace,
or in a linked worktree workspace with --worktree, and starts on the brief
right away. A resumed session may take no brief and wait for the user instead.
With --cwd the tab opens in a folder of the repo, which then need not be a git
checkout. --env sets variables the agent inherits: in the new tab, or, for a
--worktree or --pane pane, which Herdr gives no environment, as exports in the
pane's shell before the agent starts.
"""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from moto import rex_backend
from moto.common import MotoError

CODE_DIR = Path.home() / "code"
# Local files a fresh worktree needs but git does not carry, as in git-worktree-new.
LOCAL_FILES = r"^(\.(env|env\..*|envrc|envrc\..*|secrets.*)|CLAUDE\.local\.md)$"
NAME_PATTERN = re.compile(r"[a-z][a-z0-9_-]{0,31}")
ENV_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*", re.S)
SESSION_ID_PATTERN = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
# An alias such as sonnet, or a full name such as claude-opus-5-5[1m].
MODEL_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\[\]-]*")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# The bracketed-paste end marker, and how often to resend it with an Enter.
PASTE_END = "\x1b[201~"
SUBMIT_TRIES = 3
# A horizontal rule around Claude's input box; the top one may carry a title.
RULE = re.compile(r"─{10,}.*─")
# How long a new hc or Rex agent may take to start working on its brief.
HC_START_SECONDS = 90
# The "Yes" option of Claude's folder trust prompt; a linked worktree adds
# "and its repository".
TRUST_PROMPTS = (
    "Yes, I trust this folder",
    "Yes, I trust this folder and its repository",
)
# The mark on the option Claude's menus have selected.
CURSOR = "❯"
# A menu option's line: the cursor when selected, an optional number, the text.
OPTION = re.compile(rf"\s*(?:{CURSOR}\s*)?(?:\d+\.\s*)?(.*?)\s*")


class SpawnError(Exception):
    pass


def run(args: list[str], cwd: Path | None = None, timeout: int = 30) -> str:
    result = subprocess.run(
        args, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False
    )
    if result.returncode:
        raise SpawnError(
            result.stderr.strip() or result.stdout.strip() or f"{args[0]} failed"
        )
    return result.stdout


def herdr_text(*args: str, timeout: int = 30) -> str:
    binary = os.environ.get("HERDR_BIN_PATH") or shutil.which("herdr")
    if not binary:
        raise SpawnError("Required executable not found: herdr")
    return run([binary, *args], timeout=timeout)


def herdr(*args: str, timeout: int = 30) -> dict[str, Any]:
    output = herdr_text(*args, timeout=timeout)
    try:
        return json.loads(output)["result"]
    except (ValueError, KeyError, TypeError) as error:
        raise SpawnError(f"herdr {args[0]} {args[1]} returned no result") from error


def repo_folder(repo: str | None) -> Path:
    """The folder --repo names, git checkout or not."""
    if repo is None:
        start = Path.cwd()
    elif "/" in repo or repo.startswith("~"):
        start = Path(repo).expanduser()
    else:
        start = CODE_DIR / repo
    if not start.is_dir():
        raise SpawnError(f"Repository not found: {start}")
    return start


def resolve_repo(repo: str | None) -> Path:
    start = repo_folder(repo)
    try:
        root = run(["git", "rev-parse", "--show-toplevel"], cwd=start).strip()
    except SpawnError as error:
        raise SpawnError(f"Not a git repository: {start}") from error
    return Path(root).resolve()


def default_base(repo: Path) -> str | None:
    """The remote default branch, fetched, so a worktree never starts from a stale or feature HEAD."""
    try:
        ref = run(
            ["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], cwd=repo
        ).strip()
    except SpawnError:
        return None
    try:
        run(
            ["git", "fetch", "--quiet", "origin", ref.removeprefix("origin/")],
            cwd=repo,
            timeout=60,
        )
    except (SpawnError, subprocess.TimeoutExpired):
        pass
    return ref


def copy_local_files(source: Path, target: Path) -> None:
    fd = shutil.which("fd")
    found = (
        run([fd, "-H", "-I", "-0", "-t", "f", "-E", ".git", LOCAL_FILES, str(source)])
        if fd
        else ""
    )
    files = [Path(p) for p in found.split("\0") if p]
    files.append(source / ".claude/settings.local.json")
    for file in files:
        if file.is_file():
            destination = target / file.relative_to(source)
            if not destination.exists():
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(file, destination)


def allow_direnv(worktree: Path) -> bool:
    """Allow a new worktree's .envrc; the checkout it comes from is already allowed."""
    envrc = worktree / ".envrc"
    direnv = shutil.which("direnv")
    if not direnv or not envrc.is_file():
        return False
    run([direnv, "allow", str(envrc)])
    return True


def existing_pane(pane_id: str) -> dict[str, Any]:
    """A pane Herdr already has, for a caller that opened its own.

    pr-review builds a PR's worktree workspace itself, with Neovim beside the
    agent, and hands the agent's pane here rather than having a second one
    opened for it.
    """
    pane = herdr("pane", "get", pane_id)["pane"]
    if pane.get("agent"):
        raise SpawnError(f"Pane {pane_id} already runs {pane['agent']}")
    return {key: pane[key] for key in ("pane_id", "tab_id", "workspace_id", "cwd")}


def env_args(pairs: list[str] | None) -> list[str]:
    """The Herdr arguments that set each KEY=VALUE in a new tab."""
    args: list[str] = []
    for pair in pairs or []:
        if not ENV_PATTERN.fullmatch(pair):
            raise SpawnError(f"Not a KEY=VALUE pair: {pair}")
        args += ["--env", pair]
    return args


def open_tab(workspace: str, cwd: Path, env: list[str] | None = None) -> dict[str, Any]:
    return herdr(
        "tab",
        "create",
        "--workspace",
        workspace,
        "--cwd",
        str(cwd),
        *(env or []),
        "--no-focus",
    )["root_pane"]


def repo_pane(
    repo: Path, cwd: Path | None = None, env: list[str] | None = None
) -> dict[str, Any]:
    """A new tab in the repo's main-checkout workspace, creating the workspace if needed.

    The tab opens at cwd, a folder in the repo, or at the repo itself.
    """
    cwd = cwd or repo
    caller = os.environ.get("HERDR_WORKSPACE_ID")
    if caller and Path.cwd().resolve().is_relative_to(repo):
        return open_tab(caller, cwd, env)
    for workspace in herdr("workspace", "list")["workspaces"]:
        worktree: dict[str, Any] = workspace.get("worktree") or {}
        checkout: str | None = worktree.get("checkout_path")
        if checkout and Path(checkout).resolve() == repo:
            return open_tab(workspace["workspace_id"], cwd, env)
    return herdr(
        "workspace",
        "create",
        "--cwd",
        str(cwd),
        "--label",
        repo.name,
        *(env or []),
        "--no-focus",
    )["root_pane"]


def main_checkout_error(checkout: str, branch: str) -> str:
    return (
        f"{checkout} has {branch} checked out, and it is not a linked worktree;"
        + f" switch {checkout} to another branch first"
    )


def worktree_pane(
    repo: Path, branch: str, base: str | None, path: str | None
) -> dict[str, Any]:
    """A pane in the branch's linked worktree workspace, creating the worktree if needed."""
    listing = herdr("worktree", "list", "--cwd", str(repo))["worktrees"]
    existing = next((w for w in listing if w.get("branch") == branch), None)
    if existing and not existing.get("is_linked_worktree"):
        raise SpawnError(main_checkout_error(existing["path"], branch))
    if existing and existing.get("open_workspace_id"):
        pane = open_tab(existing["open_workspace_id"], Path(existing["path"]))
    elif existing:
        pane = herdr(
            "worktree", "open", "--cwd", str(repo), "--branch", branch, "--no-focus"
        )["root_pane"]
    else:
        args = [
            "worktree",
            "create",
            "--cwd",
            str(repo),
            "--branch",
            branch,
            "--no-focus",
        ]
        args += ["--path", path or worktree_path(repo, branch)]
        base = base or default_base(repo)
        if base:
            args += ["--base", base]
        pane = herdr(*args, timeout=120)["root_pane"]
        copy_local_files(repo, Path(pane["cwd"]))
    if allow_direnv(Path(pane["cwd"])):
        # The shell may already be at a prompt that ran the hook while .envrc was blocked.
        herdr_text("pane", "send-keys", pane["pane_id"], "enter")
    return pane


def start_agent(
    name: str, kind: str, pane: str, agent_args: list[str] | None = None
) -> None:
    """Start the agent, accepting Claude's folder trust prompt for a new worktree path."""
    deadline = time.monotonic() + 60
    extra = ["--", *agent_args] if agent_args else []
    while True:
        try:
            herdr(
                "agent",
                "start",
                name,
                "--kind",
                kind,
                "--pane",
                pane,
                "--timeout",
                "60000",
                *extra,
                timeout=90,
            )
            return
        except SpawnError as error:
            # A new pane's shell can still be loading direnv or the prompt.
            if "agent_pane_busy" in str(error) and time.monotonic() < deadline:
                time.sleep(1)
                continue
            if "agent_not_ready" not in str(error):
                raise
            break
    keys = trust_keys(herdr_text("agent", "read", name, "--source", "visible"))
    if not keys:
        raise SpawnError(f"Agent {name} is blocked during startup")
    herdr_text("agent", "send-keys", name, *keys)
    herdr("agent", "wait", name, "--until", "idle", "--timeout", "60000", timeout=90)


def trust_option(lines: list[str]) -> int | None:
    """The line of the newest "Yes, I trust this folder" option, which stands
    alone on its line, unlike the same words in an echoed brief. Rex captures
    scrollback too, so the newest frame is the last one."""
    found = [
        i for i, line in enumerate(lines) if OPTION.fullmatch(line)[1] in TRUST_PROMPTS
    ]
    return found[-1] if found else None


def trust_shown(screen: str) -> bool:
    return trust_option(screen.splitlines()) is not None


def trust_keys(screen: str) -> list[str] | None:
    """The keys that move Claude's folder trust prompt to "Yes, I trust this
    folder" and confirm it, or None while the screen shows no such prompt with
    a selected option.

    The options sit on adjacent lines, the selected one marked with the
    cursor, so the keys work whichever option the prompt starts on.
    """
    lines = screen.splitlines()
    target = trust_option(lines)
    if target is None:
        return None
    first = last = target
    while first > 0 and lines[first - 1].strip():
        first -= 1
    while last + 1 < len(lines) and lines[last + 1].strip():
        last += 1
    selected = [
        i for i in range(first, last + 1) if lines[i].strip().startswith(CURSOR)
    ]
    if len(selected) != 1:
        return None
    moves = target - selected[0]
    return ["down"] * moves + ["up"] * -moves + ["enter"]


def prompt_box(screen: str) -> str | None:
    """The text in Claude's input box, or None when the screen shows no box.

    The box is the last stretch of screen between two horizontal rules; the top
    rule may carry the session name.
    """
    lines = screen.splitlines()
    rules = [i for i, line in enumerate(lines) if RULE.fullmatch(line.strip())]
    if len(rules) < 2:
        return None
    body = "\n".join(line.strip() for line in lines[rules[-2] + 1 : rules[-1]])
    return body.strip().removeprefix("❯").strip()


def submit_brief(name: str, pane: str, brief: str) -> None:
    """Paste the brief and press Enter, closing a paste Claude left open.

    On a busy machine Claude can read a long paste in pieces, show the first
    piece as [Pasted text #1], and lose the marker that ends the paste. It then
    takes every Enter as a newline inside the paste, so Herdr's Enter never
    submits and the prompt stalls. Sending the end marker again closes the
    paste, and the next Enter submits the whole brief. With no paste open, the
    marker changes nothing.

    Claude can also stall so that it swallows Enter instead. Nothing found so
    far frees that one, so it ends in an error that says the brief is unsent.
    """
    try:
        herdr(
            "agent",
            "prompt",
            name,
            brief,
            "--wait",
            "--until",
            "working",
            "--timeout",
            "30000",
            timeout=60,
        )
        return
    except SpawnError as error:
        if "agent_prompt_stalled" not in str(error):
            raise
    for _ in range(SUBMIT_TRIES):
        box = prompt_box(herdr_text("pane", "read", pane, "--source", "visible"))
        if box is None:
            raise SpawnError(
                f"Agent {name} stalled with no input box on screen; it may show a dialog"
            )
        if not box:
            raise SpawnError(
                f"Agent {name} is idle with an empty input box; the brief never arrived"
            )
        herdr_text("pane", "send-text", pane, PASTE_END)
        # Sent together, a busy Claude can read both in one piece; the manual fix waited.
        time.sleep(0.5)
        herdr_text("pane", "send-keys", pane, "enter")
        try:
            herdr(
                "agent",
                "wait",
                name,
                "--until",
                "working",
                "--until",
                "blocked",
                "--timeout",
                "5000",
                timeout=30,
            )
            return
        except SpawnError as error:
            if '"timeout"' not in str(error):
                raise
    raise SpawnError(
        f"The brief sits unsent in agent {name}'s input box after {SUBMIT_TRIES} more"
        + " Enter presses; send or clear it by hand"
    )


def name_tab(tab_id: str, name: str) -> None:
    """Label the tab with the agent name, the one name the task shows."""
    herdr("tab", "rename", tab_id, name)


def hc(*args: str, timeout: int = 30, stdin: str | None = None) -> str:
    binary = os.environ.get("HC_BIN_PATH") or shutil.which("hc")
    if not binary:
        raise SpawnError("Required executable not found: hc")
    result = subprocess.run(
        [binary, *args],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if result.returncode:
        raise SpawnError(
            result.stderr.strip() or result.stdout.strip() or f"hc {args[0]} failed"
        )
    return result.stdout


def hc_terminals() -> list[dict[str, Any]]:
    """Every live hc terminal with its labels, which `hc ls` leaves out."""
    request = {"jsonrpc": "2.0", "id": 1, "method": "terminal.list", "params": {}}
    for line in hc("connect", stdin=json.dumps(request) + "\n").splitlines():
        try:
            reply = json.loads(line)
        except ValueError:
            continue
        if reply.get("id") == 1 and "result" in reply:
            return reply["result"]["terminals"]
    raise SpawnError("hc terminal.list returned no result")


def hc_app(command: str, **params: Any) -> None:
    run(["herdr-app", "do", command, json.dumps(params)])


def worktree_path(repo: Path, branch: str) -> str:
    """Where the branch's worktree goes: bin/git-worktree-go owns the rule."""
    return run(["git", "worktree-go", branch], cwd=repo).strip()


def git_worktree(repo: Path, branch: str, base: str | None, path: str | None) -> Path:
    """The branch's linked worktree, made with git when it has none.

    A new one goes where git-worktree-go says.
    """
    listing = run(["git", "worktree", "list", "--porcelain"], cwd=repo)
    entries = [e.splitlines() for e in listing.split("\n\n") if e.strip()]
    for index, lines in enumerate(entries):
        if f"branch refs/heads/{branch}" in lines:
            current = lines[0].removeprefix("worktree ")
            # Git lists the main checkout first.
            if index == 0:
                raise SpawnError(main_checkout_error(current, branch))
            return Path(current)
    target = Path(path or worktree_path(repo, branch)).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        run(
            ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
            cwd=repo,
        )
        exists = True
    except SpawnError:
        exists = False
    if exists:
        args = ["git", "worktree", "add", str(target), branch]
    else:
        base = base or default_base(repo)
        args = [
            "git",
            "worktree",
            "add",
            "-b",
            branch,
            str(target),
            *([base] if base else []),
        ]
    run(args, cwd=repo, timeout=120)
    copy_local_files(repo, target)
    allow_direnv(target)
    return target


def hc_space(checkout: Path, terminals: list[dict[str, Any]]) -> str:
    """The app space for a checkout: the caller's own when it works in that
    checkout, else one whose terminals do, else a new one.

    An id the app does not know becomes a new space, called after the folder
    of its first terminal.
    """

    def space_of(terminal: dict[str, Any]) -> str | None:
        return (terminal.get("labels") or {}).get("herdr.space")

    me = os.environ.get("HC_TERMINAL_ID")
    mine = next((t for t in terminals if t["address"] == me), None)
    if mine and space_of(mine) and Path.cwd().resolve().is_relative_to(checkout):
        return space_of(mine) or ""
    for terminal in terminals:
        folder = terminal.get("cwd")
        if space_of(terminal) and folder and Path(folder).resolve() == checkout:
            return space_of(terminal) or ""
    return f"sp{uuid.uuid4().hex}"


def hc_name(
    requested: str | None, fallback: str, terminals: list[dict[str, Any]]
) -> str:
    taken = {(t.get("labels") or {}).get("moto.name") for t in terminals}
    if requested:
        return agent_name(requested, fallback, taken)
    return agent_name(None, fallback, taken)


def login_command(
    cwd: Path,
    env: list[str],
    agent_args: list[str],
    brief: str,
    interactive: bool = False,
) -> list[str]:
    """The login shell command that starts Claude with its brief as the first
    prompt, in the folder's direnv environment, with env set. An interactive
    shell also reads ~/.zshrc, which loads Claude's token from ~/.secrets."""
    words = ["claude", *agent_args, *([brief] if brief else [])]
    if shutil.which("direnv") and any(
        (folder / ".envrc").is_file() for folder in (cwd, *cwd.parents)
    ):
        words = ["direnv", "exec", str(cwd), *words]
    if env:
        words = ["env", *env, *words]
    shell = os.environ.get("SHELL") or "/bin/zsh"
    return [shell, "-ilc" if interactive else "-lc", "exec " + shlex.join(words)]


def await_start(
    where: str,
    status: Callable[[], str | None],
    read: Callable[[], str],
    press: Callable[[list[str]], object],
    brief: str,
) -> None:
    """Wait until the new agent works on its brief, or idles without one,
    accepting Claude's folder trust prompt for a new worktree path.

    status gives the agent's status word and raises SpawnError once the
    terminal ended. read gives its screen, and press sends it keys.

    Claude ignores keys for a moment after the prompt opens, so the first
    key waits for a second poll that still shows the prompt. The menu wraps
    from its last option to its first, so the moves go once, and Enter goes
    once the screen shows the cursor on "Yes, I trust this folder". A second
    Enter could answer whatever Claude shows next, so Enter goes once too.
    """
    deadline = time.monotonic() + HC_START_SECONDS
    seen = moved = confirmed = False
    shown = ""
    while time.monotonic() < deadline:
        word = status()
        if word == "working" or (word == "idle" and not brief):
            return
        if confirmed and word != "blocked":
            time.sleep(1)
            continue
        shown = read()
        keys = None if confirmed else trust_keys(shown)
        if keys and not seen:
            seen = True
        elif keys == ["enter"]:
            press(keys)
            confirmed = True
        elif keys and not moved:
            press(keys[:-1])
            moved = True
        elif word == "blocked" and not trust_shown(shown):
            # A trust prompt still drawing, or taking its answer, is no block.
            raise SpawnError(f"Agent in {where} is blocked during startup")
        time.sleep(1)
    waiting = " at Claude's folder trust prompt" if trust_shown(shown) else ""
    raise SpawnError(
        f"Agent in {where} did not start within {HC_START_SECONDS}s{waiting}"
    )


def hc_start(address: str, brief: str) -> None:
    def status() -> str | None:
        facts = json.loads(hc("get", address, "--json"))
        if facts.get("state") != "live":
            raise SpawnError(
                f"Terminal {address} ended: {facts.get('reason') or 'exited'}"
            )
        return (facts.get("status") or {}).get("state")

    await_start(
        address,
        status,
        lambda: hc("read", address),
        lambda keys: hc("keys", address, *keys),
        brief,
    )


def new_checkout(args: argparse.Namespace, where: str) -> tuple[Path, Path, list[str]]:
    """The repo, the folder the agent starts in, and the --env pairs, for a
    backend that starts Claude itself in a new terminal. A worktree comes
    from git."""
    if args.pane:
        raise SpawnError(f"--pane is for Herdr panes, and {where} has none")
    if args.kind != "claude":
        raise SpawnError(f"Under {where}, only --kind claude starts, not {args.kind}")
    env = [pair for pair in (args.env or []) if ENV_PATTERN.fullmatch(pair)]
    if len(env) != len(args.env or []):
        raise SpawnError("Every --env must be a KEY=VALUE pair")
    if args.cwd:
        repo = repo_folder(args.repo).resolve()
        cwd = Path(args.cwd).expanduser().resolve()
        if not cwd.is_dir() or not cwd.is_relative_to(repo):
            raise SpawnError(f"Not a folder in {repo}: {cwd}")
    else:
        repo = resolve_repo(args.repo)
        cwd = repo
    if args.worktree:
        cwd = git_worktree(repo, args.worktree, args.base, args.path)
    return repo, cwd, env


def hc_spawn(
    args: argparse.Namespace, brief: str, agent_args: list[str]
) -> dict[str, Any]:
    """Start the agent in a new hc terminal, in a new tab of its checkout's
    app space. A worker another worker starts is that worker's child, which
    hc tells when it blocks or ends. Any other has no parent, so a driver or
    job loop gets no notes. Either outlives whoever started it."""
    repo, cwd, env = new_checkout(args, "hc")
    terminals = hc_terminals()
    name = hc_name(args.name, args.worktree or repo.name, terminals)
    agent_args = agent_args + session_name_args(name, args)
    space = hc_space(cwd if args.worktree else repo, terminals)
    tab = f"tb{uuid.uuid4().hex}"
    family = [] if args.child else ["--no-parent"]
    started = json.loads(
        hc(
            "run",
            "--json",
            "--bg",
            "--keep",
            "--outlive-parent",
            *family,
            "--cwd",
            str(cwd),
            "--label",
            f"herdr.space={space}",
            "--label",
            f"herdr.tab={tab}",
            "--label",
            f"moto.name={name}",
            "--",
            *login_command(cwd, env, agent_args, brief),
            timeout=60,
        )
    )
    address = started["address"]
    try:
        hc_start(address, brief)
    except (SpawnError, subprocess.TimeoutExpired) as error:
        raise SpawnError(
            f"Launch in hc terminal {address} at {cwd} was not confirmed; inspect it"
            + f" before retrying: {error}"
        ) from error
    try:
        hc_app("tab.rename", id=tab, name=name)
        if args.focus:
            hc_app("agent.focus", terminal=address)
    except SpawnError:
        pass  # the window is closed, or the app has not shown the tab yet
    return {
        "agent": name,
        "kind": args.kind,
        "repo": str(repo),
        "branch": args.worktree,
        "cwd": str(cwd),
        "pane_id": address,
        "tab_id": tab,
        "workspace_id": space,
    }


def rex_start(block: str, brief: str) -> None:
    def status() -> str | None:
        found = {b["block_id"]: b for b in rex_backend.blocks()}
        # --keep-open keeps the block after Claude exits, without a child.
        if not (found.get(block) or {}).get("child"):
            raise SpawnError(f"Agent in Rex block {block} ended")
        agent = rex_backend.agent(found[block])
        return agent and agent["agent_status"]

    def press(keys: list[str]) -> None:
        rex_backend.rex("send-key", "-s", block, "-b", block, *keys)

    await_start(block, status, lambda: rex_backend.screen(block), press, brief)


def rex_spawn(
    args: argparse.Namespace, brief: str, agent_args: list[str]
) -> dict[str, Any]:
    """Start the agent as a tab in the Rex session of its repo, which is the
    main checkout's name also for a worktree. The tab and the block's label
    both show the agent name. The task finds its worker by block id. A repo
    without a session gets one named after it. With --group the tab goes to
    the session of that name instead, which is created when missing. Rex has
    no parent terminals, so --child changes nothing and the watch carries
    child reports, as under Herdr."""
    repo, cwd, env = new_checkout(args, "Rex")
    found = rex_backend.blocks()
    taken = {rex_backend.label_name(b.get("label")) for b in found}
    name = agent_name(args.name, args.worktree or repo.name, taken)
    agent_args = agent_args + session_name_args(name, args)
    # A failed start stays on screen to inspect, as hc's --keep does. The Rex
    # app's server starts without the user's shell variables.
    command = ["--keep-open", "--json", "--"]
    command += login_command(cwd, env, agent_args, brief, interactive=True)
    if args.group:
        if args.group in rex_backend.KEPT_SESSIONS:
            raise SpawnError(f"--group {args.group} is a session no worker joins")
        session = rex_backend.named_session(args.group)
    else:
        session = rex_backend.repo_session(repo, found)
        if session:
            rex_backend.claim_session(session, repo, found)
    if session:
        started = json.loads(
            rex_backend.rex(
                "window",
                "new",
                name,
                "-s",
                session,
                "--cwd",
                str(cwd),
                f"--focus={'true' if args.focus else 'false'}",
                *command,
                timeout=60,
            )
        )
        window, block = started["window_id"], started["block_ids"][0]
    else:
        started = json.loads(
            rex_backend.rex(
                "new",
                args.group or repo.name,
                "--cwd",
                str(cwd),
                "--window",
                name,
                *command,
                timeout=60,
            )
        )
        session = started["session_id"]
        window = started["initial_windows"][0]["window_id"]
        block = started["initial_windows"][0]["block_ids"][0]
    try:
        rex_backend.rename(block, name)
        rex_start(block, brief)
    except (SpawnError, MotoError, subprocess.TimeoutExpired) as error:
        raise SpawnError(
            f"Launch in Rex block {block} at {cwd} was not confirmed; inspect it"
            + f" before retrying: {error}"
        ) from error
    if args.focus:
        rex_backend.show(session, window)
    return {
        "agent": name,
        "kind": args.kind,
        "repo": str(repo),
        "branch": args.worktree,
        "cwd": str(cwd),
        "pane_id": block,
        "tab_id": window,
        "workspace_id": session,
    }


def herdr_names() -> set[str | None]:
    return {a.get("name") for a in herdr("agent", "list")["agents"]}


def agent_name(
    requested: str | None, fallback: str, taken: set[str | None] | None = None
) -> str:
    if requested:
        if not NAME_PATTERN.fullmatch(requested):
            raise SpawnError(
                f"Agent name must match {NAME_PATTERN.pattern}: {requested}"
            )
        return requested
    base = re.sub(r"[^a-z0-9_-]+", "-", fallback.lower()).strip("-_")
    if not base or not base[0].isalpha():
        base = f"agent-{base}".rstrip("-")
    base = base[:28]
    if taken is None:
        taken = herdr_names()
    name, suffix = base, 2
    while name in taken:
        name, suffix = f"{base}-{suffix}", suffix + 1
    return name


def session_name_args(name: str, args: argparse.Namespace) -> list[str]:
    """The agent arguments that make the agent name the Claude session name.

    A resumed session keeps the name it has: an older task's title, or a name
    the user chose by hand, which moto finds its transcript by.
    """
    if args.kind != "claude" or args.resume:
        return []
    return ["--name", name]


def check_branch_name(args: argparse.Namespace) -> None:
    """Refuse a new worktree branch that differs from the agent name.

    The branch may differ only when it exists already, such as a PR's branch.
    """
    branch, name = args.worktree, args.name
    if not branch or not name or branch == name or args.pane or args.resume:
        return
    repo = resolve_repo(args.repo)
    for ref in (f"refs/heads/{branch}", f"refs/remotes/origin/{branch}"):
        try:
            run(["git", "rev-parse", "--verify", "--quiet", ref], cwd=repo)
            return
        except SpawnError:
            continue
    raise SpawnError(
        f"A new branch takes the agent name {name}, not {branch}; pass"
        + " --worktree alone, or an existing branch"
    )


def resume_args(session_id: str | None, kind: str) -> list[str]:
    """The agent arguments that resume an earlier Claude session in the new pane."""
    if session_id is None:
        return []
    if kind != "claude":
        raise SpawnError(f"--resume only works with --kind claude, not {kind}")
    if not SESSION_ID_PATTERN.fullmatch(session_id):
        raise SpawnError(f"Not a Claude session id: {session_id}")
    return ["--resume", session_id]


def session_args(session_id: str | None, resume: str | None, kind: str) -> list[str]:
    """The agent arguments that give a new Claude session a chosen id."""
    if session_id is None:
        return []
    if kind != "claude" or resume:
        raise SpawnError(
            "--session-id starts a new Claude session, so not with --resume"
        )
    if not SESSION_ID_PATTERN.fullmatch(session_id):
        raise SpawnError(f"Not a Claude session id: {session_id}")
    return ["--session-id", session_id]


def model_args(model: str | None, effort: str | None, kind: str) -> list[str]:
    """The agent arguments that pick Claude's model and effort level."""
    if model is None and effort is None:
        return []
    if kind != "claude":
        raise SpawnError(
            f"--model and --effort only work with --kind claude, not {kind}"
        )
    args: list[str] = []
    if model is not None:
        if not MODEL_PATTERN.fullmatch(model):
            raise SpawnError(f"Not a Claude model alias or name: {model}")
        args += ["--model", model]
    if effort is not None:
        if effort not in EFFORTS:
            raise SpawnError(f"Effort must be one of {', '.join(EFFORTS)}: {effort}")
        args += ["--effort", effort]
    return args


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo", help=f"Repo name under {CODE_DIR} or a path; default: current repo"
    )
    parser.add_argument(
        "--worktree", metavar="BRANCH", help="Work in a linked worktree"
    )
    parser.add_argument(
        "--base", help="Base ref for a new worktree; default: origin/HEAD"
    )
    parser.add_argument(
        "--path", help="Folder for a new worktree; default: where git-worktree-go says"
    )
    parser.add_argument(
        "--cwd",
        metavar="FOLDER",
        help="Open the tab in this folder of --repo, which then need not be a git"
        + " checkout; not with --worktree or --pane",
    )
    parser.add_argument(
        "--env",
        action="append",
        metavar="KEY=VALUE",
        help="Set a variable the agent inherits; repeatable",
    )
    parser.add_argument(
        "--pane",
        metavar="PANE_ID",
        help="Start in this existing pane instead of opening one;"
        + " --worktree then only names the branch for the caller's records",
    )
    parser.add_argument(
        "--group",
        metavar="SESSION",
        help="Under Rex, open the tab in the Rex session of this name, created"
        + " when missing, instead of the repo's session; Herdr and hc ignore it",
    )
    parser.add_argument(
        "--name",
        help="Agent name, also the Claude session name and the tab's label;"
        + " default: from branch or repo. A new --worktree branch must match it",
    )
    parser.add_argument("--kind", default="claude", help="Herdr agent kind")
    parser.add_argument(
        "--resume",
        metavar="SESSION_ID",
        help="Resume this Claude session; it must belong to the repo or worktree folder",
    )
    parser.add_argument(
        "--session-id",
        metavar="UUID",
        help="Start a new Claude session with this id, so the caller knows where"
        + " its transcript goes; not with --resume",
    )
    parser.add_argument(
        "--model", help="Claude model: an alias such as sonnet, or a full model name"
    )
    parser.add_argument("--effort", choices=EFFORTS, help="Claude effort level")
    parser.add_argument(
        "--focus", action="store_true", help="Switch to the new session"
    )
    parser.add_argument(
        "--json", action="store_true", help="Print the new session's details as JSON"
    )
    parser.add_argument(
        "--child",
        action="store_true",
        help="Under hc, make the caller the new terminal's parent, which hc tells"
        + " when it blocks or ends",
    )
    args = parser.parse_args()
    try:
        if os.environ.get("SANDBOX") == "1":
            raise SpawnError(
                "Unavailable inside the container sandbox; run from the host"
            )
        # The innermost terminal wins, as in moto's backend.here().
        under_rex = os.environ.get("HERDR_ENV") != "1" and bool(
            os.environ.get("REX_BLOCK")
        )
        under_hc = os.environ.get("HERDR_ENV") != "1" and not under_rex
        if under_hc and not os.environ.get("HC_TERMINAL_ID"):
            raise SpawnError("Not running inside Herdr, Rex or an hc terminal")
        if args.group and not under_rex:
            print(
                "spawn-session: --group only applies under Rex; ignored",
                file=sys.stderr,
            )
        brief = sys.stdin.read().strip()
        if not brief and not args.resume:
            raise SpawnError("Pass the task brief on stdin")
        agent_args = (
            session_args(args.session_id, args.resume, args.kind)
            + resume_args(args.resume, args.kind)
            + model_args(args.model, args.effort, args.kind)
        )
        check_branch_name(args)
        if under_rex or under_hc:
            spawn, where = (
                (rex_spawn, "Rex block") if under_rex else (hc_spawn, "hc terminal")
            )
            details = spawn(args, brief, agent_args)
            if args.json:
                print(json.dumps(details))
            else:
                print(
                    f"Started {args.kind} agent {details['agent']} in {where}"
                    + f" {details['pane_id']} at {details['cwd']}"
                )
            return 0
        env = env_args(args.env)
        if args.cwd and (args.worktree or args.pane):
            raise SpawnError(
                "--cwd opens a new tab, so it takes no --worktree or --pane"
            )
        if args.cwd:
            repo = repo_folder(args.repo).resolve()
            cwd = Path(args.cwd).expanduser().resolve()
            if not cwd.is_dir() or not cwd.is_relative_to(repo):
                raise SpawnError(f"Not a folder in {repo}: {cwd}")
        else:
            repo = resolve_repo(args.repo)
            cwd = repo
        if args.pane:
            pane = existing_pane(args.pane)
        elif args.worktree:
            pane = worktree_pane(repo, args.worktree, args.base, args.path)
        else:
            pane = repo_pane(repo, cwd, env)
        if env and (args.pane or args.worktree):
            # Herdr starts the agent from the pane's shell, which passes these on.
            exports = " ".join(shlex.quote(pair) for pair in args.env)
            herdr_text("pane", "run", pane["pane_id"], f"export {exports}")
        name = agent_name(args.name, args.worktree or repo.name)
        location = f"{pane['workspace_id']} tab {pane['tab_id']} at {pane['cwd']}"
        try:
            start_agent(
                name,
                args.kind,
                pane["pane_id"],
                agent_args + session_name_args(name, args),
            )
            if args.kind == "claude":
                name_tab(pane["tab_id"], name)
            if brief:
                submit_brief(name, pane["pane_id"], brief)
        except (SpawnError, subprocess.TimeoutExpired) as error:
            raise SpawnError(
                f"Launch in {location} was not confirmed; inspect it before retrying: {error}"
            ) from error
        if args.focus:
            herdr("agent", "focus", name)
        if args.json:
            details = {
                "agent": name,
                "kind": args.kind,
                "repo": str(repo),
                "branch": args.worktree,
                "cwd": pane["cwd"],
                "pane_id": pane["pane_id"],
                "tab_id": pane["tab_id"],
                "workspace_id": pane["workspace_id"],
            }
            print(json.dumps(details))
        else:
            print(f"Started {args.kind} agent {name} in {location}")
        return 0
    except subprocess.TimeoutExpired:
        print(
            "spawn-session: Herdr, Rex or hc timed out; inspect it before retrying.",
            file=sys.stderr,
        )
    except (SpawnError, MotoError, OSError) as error:
        print(f"spawn-session: {error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
