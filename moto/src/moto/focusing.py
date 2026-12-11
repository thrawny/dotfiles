from __future__ import annotations

import argparse
import json
import sys

from moto import backend, herdr_backend, rex_backend
from moto.common import DRIVER_ROLE, MOTO_HOME, WATCH_MOD, MotoError
from moto.driverstate import read_driver
from moto.roles import roles_dir
from moto.spawn_session import login_command
from moto.store import read_tasks


def task_panes() -> set[str]:
    return {task["pane_id"] for task in read_tasks().values()}


def under_rex(args: argparse.Namespace) -> bool:
    """Whether to act in Rex: asked with --rex, as a key in init.lua does,
    or run from a Rex terminal."""
    return args.rex or backend.here_kind() == backend.REX


def cmd_pin(args: argparse.Namespace) -> int:
    """Move the driver's workspace to the top of the sidebar, if it is open."""
    if under_rex(args):
        rex_backend.pin(MOTO_HOME.resolve(), task_panes(), read_driver().get("session"))
    else:
        herdr_backend.pin(MOTO_HOME.resolve())
    return 0


def cmd_focus(args: argparse.Namespace) -> int:
    """Focus the driver session, starting it in its home folder if none is open.

    In Rex a running driver keeps its place in the sidebar."""
    home = MOTO_HOME.resolve()
    if not home.is_dir():
        raise MotoError(f"moto home not found: {home}")
    recorded = read_driver()
    driver_pane, session = recorded.get("pane_id"), recorded.get("session")
    if not under_rex(args):
        herdr_backend.focus_driver(home, driver_env(), WATCH_MOD, driver_pane, session)
        return 0
    env = [f"{k}={v}" for k, v in driver_env().items()]
    command = login_command(
        home, env, ["--plugin-dir", str(WATCH_MOD)], "", interactive=True
    )
    found = rex_backend.focus_driver(home, command, driver_pane, task_panes(), session)
    # A key in init.lua reads this line and shows the session and tab in its app.
    print(json.dumps(found))
    if not args.rex:
        rex_backend.show(found["session_id"], found["window_id"])
    return 0


def driver_env() -> dict[str, str]:
    """The environment that starts the driver in its role.

    Until MOTO_HOME has a roles folder, the driver runs on MOTO_HOME's
    CLAUDE.md, and focus says so on each start. Once it has one, a missing
    driver role is a mistake, and focus refuses rather than start a driver
    without instructions.
    """
    path = roles_dir() / f"{DRIVER_ROLE}.md"
    if path.is_file():
        return {"MOTO_ROLE": DRIVER_ROLE}
    if roles_dir().is_dir():
        raise MotoError(f"role file missing: {path}, so the driver has no role")
    notice = f"moto: no {path}, so the driver starts without a role"
    print(notice, file=sys.stderr)
    backend.notify(notice)
    return {}
