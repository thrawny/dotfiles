from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any

from moto import backend, remote
from moto.adopting import adopt
from moto.backend import live_agents
from moto.common import (
    ADOPT_KINDS,
    BUSY,
    CHILD_KINDS,
    HANDOFF_POLL_SECONDS,
    HANDOFF_SESSION_WAIT,
    HANDOFF_STAY,
    HANDOFF_TAKEOFF_WAIT,
    PASS_ON_RULE,
    PR_URL,
    REPORTS_KEPT,
    TURN_OVER,
    UNTRACKED,
    MotoError,
    age,
)
from moto.driverstate import questions_path
from moto.sessions import last_turn
from moto.store import (
    caller,
    find_task,
    is_driver_session,
    message_sender,
    pane_owner,
    read_tasks,
    record,
    settle_report,
    tag,
    tasks_for_update,
    user_owns,
)


def cmd_report(args: argparse.Namespace) -> int:
    text = " ".join(args.text).strip()
    until = wake_check(args)
    if remote.forwarding() and not args.agent:
        remote.forward(
            {
                "command": "report",
                "kind": args.kind,
                "text": text,
                "to_driver": bool(args.to_driver),
                "until": until,
                "session": os.environ.get("CLAUDE_CODE_SESSION_ID"),
                "pane": remote.own_terminal(),
            }
        )
        print(forwarded_reply(args.kind, bool(args.to_driver)))
        return 0
    reply = file_report(
        args.kind,
        text,
        bool(args.to_driver),
        until,
        backend.here(),
        os.environ.get("CLAUDE_CODE_SESSION_ID"),
        args.agent,
    )
    print(reply)
    return 0


def forwarded_reply(kind: str, passes_on: bool) -> str:
    """What a worker on another host hears. Its report lands in the watching
    moto's inbox, which files it as a local report on its next pass."""
    if kind in ("wrap", "snooze"):
        return report_reply(kind, None, False, False, passes_on)
    return (
        f"Sent {kind} to the moto that watches this task, on another host. It"
        + " reaches the task's owner as a local report would."
    )


def file_inbox() -> list[str]:
    """File the reports workers on other hosts copied into the inbox, and
    return a line for each one that failed."""
    lines = []
    for path, request in remote.take_inbox():
        try:
            if request.get("command") == "attach":
                attach_session(request["pane"], request["session"])
            elif request.get("command") != "report":
                raise MotoError(f"unknown request {request.get('command')!r}")
            else:
                file_report(
                    request["kind"],
                    request["text"],
                    bool(request.get("to_driver")),
                    request.get("until") or {},
                    request.get("pane"),
                    request.get("session"),
                )
        except (MotoError, KeyError, TypeError) as error:
            lines.append(f"moto: could not file {path.name} from another host: {error}")
            path.rename(path.with_suffix(".failed"))
            continue
        path.unlink()
    return lines


def attach_session(pane_id: str, session: str) -> None:
    """Record the Claude session a worker on another host started, as the
    SessionStart hook does for a local one, such as after a /clear."""
    with tasks_for_update() as tasks:
        name = pane_owner(tasks, pane_id)
        if name and tasks[name].get("session") != session:
            tasks[name]["session"] = session
            record("attach", name, session=session, pane_id=pane_id)


def file_report(
    kind: str,
    text: str,
    passes_on: bool,
    until: dict[str, Any],
    pane_id: str | None,
    session: str | None,
    agent: str | None = None,
) -> str:
    """Record a report from the worker in pane_id running session, or from
    the named task, and return what to tell the worker."""
    with tasks_for_update() as tasks:
        if agent:
            task = find_task(tasks, agent)
        else:
            task = tasks.get(caller(tasks, session, pane_id) or "")
            # A task's session resumed in a pane no task owns moves the task
            # there. adopt refuses the driver's pane, so a worker that carries
            # the driver pane's environment keeps its task where it is.
            resumed = bool(
                task
                and task.get("session") == session
                and task["pane_id"] != pane_id
                and not task.get("snoozed")
                and not pane_owner(tasks, pane_id)
            )
            # A session the user started stays the user's: moto tracks it
            # only to end it, or to carry a report on to the driver.
            if (
                (task is None or resumed)
                and not is_driver_session(session)
                and (kind in ADOPT_KINDS or passes_on)
                # A pane on another host is never adopted.
                and pane_id is not None
                and remote.SEP not in pane_id
            ):
                if adopted := adopt(tasks, pane_id):
                    task = tasks[adopted]
                    task["owner"], task["owned_since"] = "user", task["started"]
                    print(f"moto now tracks this session as {adopted}.")
            if task is None:
                # Dropped tasks keep the brief that asks for reports.
                return UNTRACKED
            # The SessionStart hook runs before spawn records the task, so a
            # new worker's session id arrives with its first report.
            if session:
                task["session"] = session
        owned = user_owns(task, None)
        task["report"] = {"kind": kind, "text": text, "at": time.time()}
        task["report"] |= until
        if passes_on:
            task["report"]["to_driver"] = True
        # report keeps the last one for moto list. The watch reads reports, so
        # several reports between two watches all reach the driver.
        task["reports"] = [*task.get("reports", []), task["report"]][-REPORTS_KEPT:]
        record(
            "report",
            task["agent"],
            kind=kind,
            text=text,
            **({"to_driver": True} if passes_on else {}),
        )
        if (match := PR_URL.search(text)) and match.group(0) != task.get("pr"):
            task["pr"] = match.group(0)
            record("pr", task["agent"], pr=task["pr"])
        parent = task.get("parent")
        host = None if owned else direct_host(tasks, parent, kind, passes_on)
        if host:
            task["report"]["direct"] = True
        name = task["agent"]
    if host:
        send_to_parent(name, host, task["report"])
    return report_reply(kind, parent, host is not None, owned, passes_on)


def wake_check(args: argparse.Namespace) -> dict[str, Any]:
    """The check a snooze report asks moto to snooze the task with, if any."""
    until = {
        key: value
        for key in ("until_pr", "until_check", "automerge")
        if (value := getattr(args, key, None))
    }
    if until and args.kind != "snooze":
        raise MotoError("--until-pr, --until-check and --automerge go with snooze")
    if "until_pr" in until and "until_check" in until:
        raise MotoError("Pass --until-check or --until-pr, not both")
    if "automerge" in until and "until_pr" not in until:
        raise MotoError("--automerge goes with --until-pr")
    return until


def report_reply(
    kind: str,
    parent: str | None,
    direct: bool,
    owned: bool,
    passes_on: bool,
) -> str:
    """What moto tells the worker about where its report went."""
    owner = parent or "the driver"
    if kind == "wrap":
        return (
            "Recorded. Once your turn ends, moto closes this task, or snoozes it"
            + " while its PR is open."
        )
    if kind == "snooze":
        return "Recorded. Once your turn ends, moto snoozes this task."
    if passes_on:
        return f"Reported {kind} to the driver."
    if owned:
        return (
            f"Recorded. The user owns this task, so {owner} does not hear it."
            + " Ask or answer the user in this pane; moto marks the sidebar row"
            + f" when your turn ends. {PASS_ON_RULE}"
        )
    if parent and direct:
        return f"Sent to {parent}, which started you. {PASS_ON_RULE}"
    if parent:
        return (
            f"Recorded. {parent} started you, not the driver, so moto delivers it to"
            + f" {parent}'s pane once its turn ends. {PASS_ON_RULE}"
        )
    return f"Reported {kind} to the driver."


def direct_host(
    tasks: dict[str, dict[str, Any]], parent: str | None, kind: str, passes_on: bool
) -> dict[str, Any] | None:
    """The parent task a child's report goes straight to, or None.

    Under hc, a child's done, question and blocked reports go to its parent's
    terminal at once, as hc's own reports do, even mid-turn. In Herdr the
    watch holds them until the parent's turn ends.
    """
    host = tasks.get(parent) if parent else None
    if (
        not host
        or kind not in CHILD_KINDS
        or passes_on
        or host.get("snoozed")
        or host.get("closed_at")
        or backend.kind(host["pane_id"]) != backend.HC
    ):
        return None
    return host


def send_to_parent(name: str, host: dict[str, Any], report: dict[str, Any]) -> None:
    """Type a child's report into its parent. If that fails, the report goes
    back to the watch, which delivers it as it does in Herdr."""
    text = f"[{name} {report['kind']}] {report['text']}"
    try:
        backend.prompt(host["agent"], host["pane_id"], text)
    except (MotoError, subprocess.TimeoutExpired):
        with tasks_for_update() as tasks:
            for kept in tasks.get(name, {}).get("reports", []):
                if kept["at"] == report["at"]:
                    kept.pop("direct", None)
        return
    with tasks_for_update() as tasks:
        if host["agent"] in tasks:
            tasks[host["agent"]]["told"] = time.time()
        record("deliver", name, to=host["agent"], kind=report["kind"], at=report["at"])


def cmd_settle(args: argparse.Namespace) -> int:
    """Replace a settled question with a done report the watch has already seen.

    A plain `report --agent` from the driver comes back to it as worker news.
    """
    text = " ".join(args.text).strip()
    with tasks_for_update() as tasks:
        task = find_task(tasks, args.agent)
        settle_report(task, text, time.time())
        record("settle", task["agent"], text=text)
    print(f"Settled {task['agent']}; the watch skips it.")
    return 0


def cmd_tell(args: argparse.Namespace) -> int:
    """Send a worker a prompt tagged with its sender: the driver or its parent."""
    text = " ".join(args.text).strip() or sys.stdin.read().strip()
    if not text:
        raise MotoError("Pass the message as arguments or on stdin")
    sender = message_sender(read_tasks(), args.agent, text)
    print(f"Sent to {tell_task(args.agent, text, sender)}.")
    return 0


def tell_task(name: str, text: str, sender: str | None) -> str:
    """Prompt a live task, tagged with its sender, and return its agent name."""
    task = find_task(read_tasks(), name)
    if task.get("snoozed"):
        raise MotoError(f"{name} is snoozed; pass the message to moto wake")
    agent = task["agent"]
    backend.prompt(agent, task["pane_id"], f"{tag(sender)} {text}")
    with tasks_for_update() as tasks:
        if agent in tasks:
            tasks[agent]["told"] = time.time()
        record("tell", agent, text=text, **{"from": sender or "driver"})
    return agent


def cmd_handoff(args: argparse.Namespace) -> int:
    """Hand a worker off to a fresh session in its pane, with an optional brief.

    The worker's /handoff command writes the handoff file, then clears the
    session and runs /takeoff on it. The brief on stdin goes to the new session
    once takeoff's turn has ended. A takeoff turn still running at
    HANDOFF_TAKEOFF_WAIT counts as handed off: the new session reads the handoff
    and starts the work, which can take longer than any wait. The marker stays
    then, so the watch absorbs that turn's end.
    """
    goal = " ".join(args.goal).strip()
    if HANDOFF_STAY in goal.split():
        raise MotoError(f"{HANDOFF_STAY} keeps the session, so there is no handoff")
    brief = "" if sys.stdin.isatty() else sys.stdin.read().strip()
    name = args.agent
    sender = message_sender(read_tasks(), name, brief)
    live = live_agents()
    with tasks_for_update() as tasks:
        task = find_task(tasks, name)
        if task.get("snoozed"):
            raise MotoError(f"{name} is snoozed; wake it first")
        if task.get("host"):
            raise MotoError(
                f"{name} runs on {task['host']}, where handoff does not reach"
            )
        agent = live.get(task["pane_id"])
        status = agent.get("agent_status") if agent else "gone"
        if status == "gone":
            raise MotoError(f"{name}'s pane is gone")
        if status in BUSY:
            raise MotoError(f"{name} is {status}; wait for it to finish its turn")
        old = task.get("session")
        task["handoff"] = {"at": time.time(), "old": old}
    running = False
    try:
        backend.prompt(task["agent"], task["pane_id"], f"/handoff {goal}".strip())
        new = wait_for(
            lambda: (read_tasks().get(name, {}).get("handoff") or {}).get("new"),
            HANDOFF_SESSION_WAIT,
            f"{name} started no new session within {age(HANDOFF_SESSION_WAIT)}: the"
            + " handoff may have failed, and the session may be unchanged",
        )
        with tasks_for_update():
            record("handoff", name, old=old, new=new, goal=goal)
        try:
            wait_for(
                lambda: took_off(name),
                HANDOFF_TAKEOFF_WAIT,
                f"{name}'s takeoff turn did not end within {age(HANDOFF_TAKEOFF_WAIT)}",
            )
        except MotoError:
            if not takeoff_running(name):
                raise
            running = True
    except BaseException:
        with tasks_for_update() as tasks:
            if name in tasks:
                tasks[name].pop("handoff", None)
        raise
    if running:
        print(f"Handed {name} off to session {new}; its takeoff turn is still running.")
    else:
        with tasks_for_update() as tasks:
            if name in tasks:
                settled(tasks[name], live_agents().get(task["pane_id"]))
        print(f"Handed {name} off to session {new}.")
    if brief:
        print(f"Sent to {tell_task(name, brief, sender)}.")
    return 0


def wait_for(ready: Callable[[], Any], timeout: float, failure: str) -> Any:
    """Poll until ready returns something truthy, which wait_for returns."""
    deadline = time.time() + timeout
    while not (found := ready()):
        if time.time() >= deadline:
            raise MotoError(failure)
        time.sleep(HANDOFF_POLL_SECONDS)
    return found


def took_off(name: str) -> bool:
    """Whether the worker's new session has answered and its turn has ended.

    /clear leaves the pane idle before /takeoff starts, so an idle pane is not
    enough: the new session's transcript must hold a reply too.
    """
    task = read_tasks().get(name)
    if task is None:
        raise MotoError(f"{name} was closed during the handoff")
    agent = live_agents().get(task["pane_id"])
    if not agent or agent.get("agent_status") not in TURN_OVER:
        return False
    turn, _ = last_turn(task, agent)
    return turn is not None


def takeoff_running(name: str) -> bool:
    """Whether the worker's new session is in a turn, so takeoff has begun.

    An idle pane after the new session started means takeoff never began.
    """
    task = read_tasks().get(name)
    if task is None:
        return False
    agent = live_agents().get(task["pane_id"])
    return bool(agent and agent.get("agent_status") in BUSY)


def settled(task: dict[str, Any], agent: dict[str, Any] | None) -> None:
    """End the handoff marker, treating takeoff's turn as seen by the watch."""
    seen = task.setdefault("seen", {})
    seen.pop("pending", None)
    seen["turn"], _ = last_turn(task, agent)
    if agent:
        seen["status"] = agent.get("agent_status")
        seen["seq"] = agent.get("state_change_seq")
    task.pop("handoff", None)


def cmd_ask(args: argparse.Namespace) -> int:
    """Gone: a driver still told to run it learns what replaced it."""
    raise MotoError(f"moto ask is gone: keep {questions_path()} instead")
