from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple

MOTO_HOME = Path(os.environ.get("MOTO_HOME") or Path.home() / "code/moto")
# A report lands a moment before the worker's turn ends. Holding it back this
# long lets the turn end first, so one wake covers both.
REPORT_SETTLE_SECONDS = 20
# Reports a task keeps for the watch, more than any worker sends between two.
REPORTS_KEPT = 20
# How long a turn end waits for the worker's transcript to catch up with Herdr,
# and for the next turn to start once the worker's background work finishes.
TURN_SETTLE_SECONDS = 10
# Claude wraps a pasted prompt, such as a long brief, in this tag.
PASTED = re.compile(r"^\s*(<pasted_content[^>]*>\s*)?")
# The Herdr workspace for dev servers, tunnels and other long-running tabs.
BACKGROUND_WORKSPACE = "background"
# Claude's footer counts background work Herdr does not, as in "· 1 shell ·".
BACKGROUND_WORK = re.compile(
    r"· (\d+ (?:shells?|monitors?|local agents?))(?= ·|$)", re.M
)
REPORT_KINDS = ("done", "question", "blocked", "wrap", "snooze")
# Reports that make a session the user started, which no task owns, a task:
# the user handing it to the driver to finish or park. A --to-driver report
# adopts it too, but the user keeps it.
ADOPT_KINDS = ("wrap", "snooze")
# Reports that end the task's work, so it needs no watch once the driver saw them.
FINISHED = ("done", "wrap")
# Reports from the user ending the worker on purpose, so close needs no idle pane
# and the user's earlier prompts no longer keep the driver hands-off.
ENDED_BY_USER = ("wrap", "snooze")
FLOWS = ("ship", "verify", "grill", "answer")
FLOW_PREFIX = "Flow:"
# The work config key that lists the flows whose tasks the driver owns.
DRIVER_FLOWS_KEY = "moto.driver_flows"


def driver_flows() -> tuple[str, ...]:
    """The flows of the tasks the driver owns when it launches them.

    work-config exits 1 when the key or the file is missing, which means every
    flow. A config it cannot read is an error, so a typo never hands the
    driver every task.
    """
    try:
        result = subprocess.run(
            ["work-config", DRIVER_FLOWS_KEY],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return FLOWS
    if result.returncode == 1:
        return FLOWS
    if result.returncode:
        raise MotoError(
            result.stderr.strip() or f"work-config {DRIVER_FLOWS_KEY} failed"
        )
    return tuple(line.strip() for line in result.stdout.splitlines() if line.strip())


def flow_line(flow: str | None, brief: str = "") -> str:
    """The line that tells a worker its flow, or "" when it has none or the
    brief already opens with a Flow: line."""
    if not flow or brief.lstrip().startswith(FLOW_PREFIX):
        return ""
    return (
        f"{FLOW_PREFIX} {flow}. The flow definitions are in the user's"
        + " instructions: follow this flow's start and stop.\n\n"
    )


# A closed pane is news only once it has stayed gone this long, because the user
# may be resuming its session in a new pane, which attach then moves the task to.
PANE_GONE_GRACE = 2 * 60
# How long moto handoff waits for the new session, then for takeoff's turn to end.
HANDOFF_SESSION_WAIT = 5 * 60
HANDOFF_TAKEOFF_WAIT = 15 * 60
HANDOFF_POLL_SECONDS = 2
# A handoff marker older than this is a crashed handoff, so the watch stops absorbing.
HANDOFF_MARKER_LIFE = 30 * 60
# The handoff mod's flag that keeps the session, which moto handoff cannot wait on.
HANDOFF_STAY = "--stay"
# Herdr states of an agent that is mid-turn or waiting at a prompt.
BUSY = ("working", "blocked")
# The defaults for MOTO_HOME/settings.toml.
SETTINGS = {
    # A turn that ends above this, without a report, gets /compact.
    "compact_tokens": 500_000,
}
# Settings moto no longer reads, which settings.toml may still hold.
RETIRED_SETTINGS = ("user_window_minutes", "handoff_tokens")
# Character limits for the docs moto's rules live in, tentative. A [doc_limits]
# table in MOTO_HOME/settings.toml adds files under MOTO_HOME, as in
# "roles/driver.md" = 15000.
DOC_LIMITS = {
    "MODEL.md": 6000,
    "skills/moto/SKILL.md": 6000,
    "skills/moto-t3/SKILL.md": 6000,
    "skills/moto-t3-driver/SKILL.md": 6000,
}
# The context must grow this much after one /compact before the next.
COMPACT_GROWTH = 200_000
# The parts of a reply's usage that together are the context Claude sent.
CONTEXT_USAGE = (
    "input_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "output_tokens",
)
# moto list asks GitHub when a task's PR last changed, and gives up after this.
PR_TIMEOUT = 3
PR_URL = re.compile(r"https://github\.com/[^/\s]+/[^/\s]+/pull/\d+")
CLAUDE_HOME = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
# This package's own folder, and the moto folder in dotfiles that holds it.
PACKAGE = Path(__file__).resolve().parent
MOTO_DIR = PACKAGE.parents[1]
# The command that runs this moto again, for processes it starts.
SELF = [sys.executable, "-m", "moto"]
# The generic moto skills, next to this package in dotfiles.
CORE_SKILLS = MOTO_DIR / "skills"
# The Claude Code mod that watches workers from inside the driver session.
WATCH_MOD = MOTO_DIR / "claude/mods/moto-watch"

# Marks every prompt the driver sends, so a worker can tell it from the user's own typing.
# A worker's prompts to the workers it started carry its own name instead.
DRIVER_TAG = "[driver]"
# How hc's notes start, such as the one it types into a parent whose child
# blocked or ended. They are never the user's typing.
HC_NOTE = "<hc "
# Reports the watch carries from a child to its parent, and the tag each starts
# with there, as in "[abc-2 done] PR ready".
CHILD_KINDS = ("done", "question", "blocked")
CHILD_REPORT = re.compile(rf"\[\S+ (?:{'|'.join(CHILD_KINDS)})\] ")
# Slash commands moto itself submits to a worker's pane as typed, so they are not the user's.
MOTO_COMMANDS = ("/handoff", "/takeoff", "/compact")
# What Claude queues for itself in a transcript, such as a background task's
# notification, so a queued message that starts this way is not the user's.
QUEUED_BY_CLAUDE = ("<task-notification",)
# The watch looks for the user's latest prompt in this much of a transcript's end.
USER_PROMPT_TAIL = 2 * 1024 * 1024
# Herdr states of a parent that can take a child's report: its turn has ended.
TURN_OVER = ("idle", "done")
# The model every rule in moto follows: who decides, who owns a task, and what
# a report means. Briefs point to it, so each fact lives in one place.
MODEL_FILE = MOTO_DIR / "MODEL.md"
REPORT_RULES = f"""\
When the task changes state and its owner must act, make your last action \
`moto report done|question|blocked "<one line>"`: done once per deliverable, \
with the PR URL if there is one. Never merge a PR unless the user tells you \
to. The rules behind this are in {MODEL_FILE}."""
SPAWN_RULES = """\
To hand work off as a separate task, run `moto spawn --to-driver`. To start \
a helper you supervise, run plain `moto spawn`: its reports arrive in your \
pane after your turn, as in `[helper done]`, and `moto tell` answers it."""
# Taught wherever a worker learns the driver is not watching it.
PASS_ON_RULE = """\
When the user asks you to pass something to the driver, run \
`moto report --to-driver done|question|blocked "<one line>"`."""
# Taught in every brief, next to the rule that an untagged message is the user's.
TAKEOVER_RULE = f"""\
A message without a tag is from the user, typing in this pane, and gives the \
task to the user until the user gives it back. While the user owns it, answer \
and ask in this pane only, and report only wrap, snooze or with --to-driver. \
If a flow your brief names still runs, it pauses: add one line to your first \
reply, Flow paused. Name the flow to resume. Answering a question you asked \
in this pane, such as a grill question, does not take the task, pause the flow \
or need that line. When the user names a flow or \
says "back to the driver", run `moto handback "<flow>"`, then run that flow \
from where the work stands. If no flow runs, never mention a flow or a \
pause. {PASS_ON_RULE}"""
BRIEF_FOOTER = f"""\
A driver session started you and tracks this task for the user. {REPORT_RULES}

Messages from the driver start with {DRIVER_TAG}, as this one does. \
{TAKEOVER_RULE}

{SPAWN_RULES}"""
CHILD_FOOTER = f"""\
Another worker, {{parent}}, started you and takes your reports. A driver \
session tracks {{parent}} for the user. {REPORT_RULES}

Messages from {{parent}} start with [{{parent}}], as this one does, and \
messages from the driver with {DRIVER_TAG}. {TAKEOVER_RULE}

{SPAWN_RULES}"""
# For a task the user owns from the start, such as a review session.
USER_FOOTER = f"""\
The user owns this task from the start, and a driver session tracks it. \
Answer and ask the user in this pane. The driver hears only a wrap, a snooze, \
a report with --to-driver and a closed pane. When the user says the work is \
over, run the moto-wrap skill. The rules behind this are in {MODEL_FILE}. \
{PASS_ON_RULE}

{SPAWN_RULES}"""


UNTRACKED = (
    "No driver session is tracking this one, so there is nothing to report to. "
    + "Tell the user directly."
)
# What a fork may run: commands that only read, and hooks that skip forks.
FORK_SAFE = ("list", "log", "focus", "pin", "link", "role", "doc-sizes", "restore")
ROLE_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}")
# The role moto focus starts the driver in; spawn refuses it to workers.
DRIVER_ROLE = "driver"


# Scheduled jobs. The gate's exit codes are shepherd's, deliberately: a broken
# gate runs the job anyway, because a schedule that dies quietly is worse.
GATE_TIMEOUT = 120
GATE_SKIP = 75
JOB_TICK_SECONDS = 60
# A tick takes seconds; a loop silent for longer than this has stopped.
JOB_BEAT_STALE_SECONDS = 180
WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
JOB_FIELDS = {
    "name",
    "at",
    "days",
    "gate",
    "deliver",
    "brief",
    "enabled",
    "stale_after",
    "repo",
    "worktree",
    "base",
    "agent",
    "title",
}
# Marks a scheduled job's prompt, so the driver and a worker can tell it from
# the driver's own messages and from the user's typing. It outranks neither.
JOB_TAG = "[job]"
JOB_FOOTER = f"""\
A scheduled moto job started you, and a driver session tracks this task for the \
user. {REPORT_RULES}

Messages from the driver start with {DRIVER_TAG}. A job is a trigger, not an \
authority: start only what the job names, and propose anything else you find. \
{TAKEOVER_RULE}"""

EVENTS_VERSION = 1


class MotoError(Exception):
    pass


class Step(NamedTuple):
    """What the watch does to a worker after its update."""

    agent: str
    action: str
    text: str


class Delivery(NamedTuple):
    """A child's reports on their way into its parent's pane."""

    child: str
    parent: str
    text: str


# Events recorded during the current tasks_for_update, appended when it commits.
pending_events: list[dict[str, Any]] = []


def state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return Path(base) / "moto"


def run(
    args: list[str],
    cwd: str | Path | None = None,
    timeout: int = 30,
    stdin: str | None = None,
    env: dict[str, str] | None = None,
) -> str:
    try:
        result = subprocess.run(
            args,
            cwd=cwd,
            input=stdin,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as error:
        raise MotoError(f"Required executable not found: {args[0]}") from error
    if result.returncode:
        raise MotoError(
            result.stderr.strip() or result.stdout.strip() or f"{args[0]} failed"
        )
    return result.stdout


def age(seconds: float) -> str:
    seconds = max(0, int(seconds))
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            return f"{seconds // size}{unit}"
    return f"{seconds}s"


def timestamp(text: Any) -> float | None:
    try:
        return datetime.fromisoformat(text).timestamp()
    except (TypeError, ValueError):
        return None


# The worker's Claude model and effort, which spawn-session passes to claude.
MODEL_FLAGS = ("model", "effort")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# What moto spawn starts a worker on when its flags leave one out.
SPAWN_DEFAULTS = {"model": "opus", "effort": "medium"}
# Set in a worker's tab, so a worker in MOTO_HOME never passes for the driver.
WORKER_ENV = "MOTO_WORKER"


def exit_on_signal(number: int, _frame: object) -> None:
    sys.exit(128 + number)


def clock(ts: float) -> str:
    return time.strftime("%H:%M", time.localtime(ts))
