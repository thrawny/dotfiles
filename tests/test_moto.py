"""Task records, wake rules, reports and cleanup checks. No live Herdr or GitHub."""

import argparse
import importlib
import io
import json
import os
import pkgutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

ROOT = Path(__file__).resolve().parents[1]


class Moto:
    """The moto package's modules as one namespace.

    Setting a name sets it in every module that holds it, so a test can swap
    a function once, whichever modules import it.
    """

    __slots__ = ("_modules",)

    def __init__(self, modules: list[ModuleType]) -> None:
        object.__setattr__(self, "_modules", modules)

    @property
    def __dict__(self) -> dict[str, Any]:  # type: ignore[override]
        """Every module's names, for unittest.mock.patch.object to read."""
        merged: dict[str, Any] = {}
        for module in reversed(self._modules):
            merged.update(vars(module))
        return merged

    def __getattr__(self, name: str) -> Any:
        for module in self._modules:
            if name in vars(module):
                return vars(module)[name]
        raise AttributeError(name)

    def __setattr__(self, name: str, value: Any) -> None:
        holders = [m for m in self._modules if name in vars(m)]
        if not holders:
            raise AttributeError(name)
        for module in holders:
            setattr(module, name, value)


def load_moto() -> Any:
    """A fresh copy of the moto package, so one test's swaps never reach another."""
    for name in [n for n in sys.modules if n == "moto" or n.startswith("moto.")]:
        del sys.modules[name]
    package = importlib.import_module("moto")
    names = [info.name for info in pkgutil.iter_modules(package.__path__)]
    moto = Moto(
        [importlib.import_module(f"moto.{n}") for n in names if n != "__main__"]
    )
    # Herdr answers through the herdr function the tests swap, and no test
    # reaches a real hc.
    moto.herdr_up = lambda: True
    moto.hc_installed = lambda: False
    return moto


@pytest.fixture
def moto() -> ModuleType:
    module = load_moto()
    # Unit tests never read a real pane or transcript.
    footer_says(module, None)
    turn_in(module, None, None)
    user_typed(module, None)
    context_holds(module, None)
    setattr(module, "pr_updated", no_pr_update)
    # No unit test reaches a real pane: a metadata call goes nowhere unless a
    # test swaps in marks_to().
    marks_to(module, [])
    return module


def marks_to(moto: ModuleType, calls: list[tuple[str, ...]]) -> None:
    """Record the Herdr pane metadata commands instead of running them."""

    def herdr_silent(*args: str, **_: Any) -> None:
        calls.append(args)

    setattr(moto, "herdr_silent", herdr_silent)


def no_pr_update(_url: str) -> None:
    return None


def footer_says(moto: ModuleType, work: str | None) -> None:
    def background_work(_pane_id: str) -> str | None:
        return work

    setattr(moto, "background_work", background_work)


def turn_in(moto: ModuleType, turn: str | None, prompt: str | None) -> None:
    def last_turn(_task: Any, _agent: Any) -> tuple[str | None, str | None]:
        return turn, prompt

    setattr(moto, "last_turn", last_turn)


def user_typed(moto: ModuleType, at: float | None) -> None:
    """Make the user's last prompt in every pane one typed at this time."""

    def user_prompt_at(_task: Any, _agent: Any) -> float | None:
        return at

    setattr(moto, "user_prompt_at", user_prompt_at)


@pytest.fixture(autouse=True)
def state_home(tmp_path: Path):
    with patch.dict(
        "os.environ",
        {
            "PATH": os.environ["PATH"],
            "XDG_STATE_HOME": str(tmp_path / "state"),
            "WORK_CONFIG": str(tmp_path / "no-work-config.toml"),
        },
        clear=True,
    ):
        yield tmp_path / "state"


def task(pane_id: str = "w1:p1", **fields: Any) -> dict[str, Any]:
    return {
        "agent": "abc-1",
        "repo": "/code/widgets",
        "branch": "ABC-1-fix",
        "pane_id": pane_id,
        "tab_id": "w1:t1",
        "workspace_id": "w1",
        "cwd": "/code/widgets-ABC-1-fix",
        "report": None,
        "pr": None,
        "seen": {"status": "working"},
        "started": 0,
        **fields,
    }


def live(status: str, seq: int, pane_id: str = "w1:p1") -> dict[str, dict[str, Any]]:
    return {
        pane_id: {"pane_id": pane_id, "agent_status": status, "state_change_seq": seq}
    }


def test_turn_end_wakes_once(moto: ModuleType):
    tasks = {"abc-1": task()}
    assert moto.check(tasks, live("working", 1), 0) == []
    assert moto.check(tasks, live("done", 2), 0) == [
        "abc-1: stalled, its turn ended without a report"
    ]
    assert moto.check(tasks, live("done", 2), 0) == []


def test_looking_at_a_done_worker_is_not_news(moto: ModuleType):
    tasks = {"abc-1": task(seen={"status": "done", "seq": 2})}
    assert moto.check(tasks, live("idle", 3), 0) == []


def test_watched_turn_that_ends_idle_wakes(moto: ModuleType):
    tasks = {"abc-1": task()}
    assert moto.check(tasks, live("idle", 2), 0) == [
        "abc-1: stalled, its turn ended without a report"
    ]


def test_turn_that_ended_while_nobody_watched_wakes(moto: ModuleType):
    # Answered in its tab, then finished, all between two watches.
    tasks = {"abc-1": task(seen={"status": "done", "seq": 2})}
    assert moto.check(tasks, live("done", 4), 0) == [
        "abc-1: stalled, its turn ended without a report"
    ]


def test_report_waits_for_the_turn_to_end(moto: ModuleType):
    report = {"kind": "question", "text": "Which base?", "at": 100.0}
    tasks = {"abc-1": task(report=report)}
    assert moto.check(tasks, live("working", 1), 105) == []
    assert moto.check(tasks, live("done", 2), 106) == ["abc-1 question: Which base?"]
    assert moto.check(tasks, live("done", 2), 107) == []


def test_report_from_a_turn_that_runs_on_wakes_after_settling(moto: ModuleType):
    report = {"kind": "blocked", "text": "no creds", "at": 100.0}
    tasks = {"abc-1": task(report=report)}
    settled = 100 + moto.REPORT_SETTLE_SECONDS
    assert moto.check(tasks, live("working", 1), settled) == ["abc-1 blocked: no creds"]


def ends(
    moto: ModuleType,
    tasks: dict[str, Any],
    panes: dict[str, dict[str, Any]],
    now: float,
) -> tuple[list[str], list[tuple[str, str, str]]]:
    """One check with steps: the driver's lines, and the steps the watch runs."""
    steps: list[Any] = []
    lines = moto.check(tasks, panes, now, [], steps)
    return lines, [tuple(step) for step in steps]


def test_prompt_wakes_and_a_closed_pane_ends_the_task(moto: ModuleType):
    tasks = {"abc-1": task()}
    assert moto.check(tasks, live("blocked", 2), 0) == [
        "abc-1: stalled at an approval or question prompt"
    ]
    grace = moto.PANE_GONE_GRACE
    assert ends(moto, tasks, {}, 10) == ([], [])
    assert ends(moto, tasks, {}, 10 + grace) == ([], [("abc-1", "pane", "")])
    assert ends(moto, tasks, {}, 20 + grace) == ([], [])
    assert tasks["abc-1"]["closed_at"] == 10


def test_closed_pane_of_a_task_the_user_owns_ends_it_once_and_nothing_else(
    moto: ModuleType,
):
    report = {"kind": "question", "text": "Which base?", "at": 100.0}
    grace = moto.PANE_GONE_GRACE
    user_typed(moto, 150.0)
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(report=report, owner="user", owned_since=150.0)
        assert moto.check(tasks, live("done", 2), 200) == []
        assert ends(moto, tasks, {}, 300) == ([], [])
        assert ends(moto, tasks, {}, 300 + grace) == ([], [("abc-1", "pane", "")])
        assert ends(moto, tasks, {}, 400 + grace) == ([], [])
    assert moto.read_tasks()["abc-1"]["closed_at"] == 300
    assert events(moto)[-1] | {"ts": 0} == {
        "v": 1,
        "ts": 0,
        "event": "pane_closed",
        "agent": "abc-1",
        "pane_id": "w1:p1",
        "at": 300,
    }


def test_pane_back_within_the_grace_period_is_not_news(moto: ModuleType):
    user_typed(moto, 1.0)
    tasks = {
        "abc-1": task(owner="user", owned_since=1.0),
        "abc-2": task(pane_id="w2:p1", owner="user", owned_since=1.0),
    }
    grace = moto.PANE_GONE_GRACE
    assert moto.check(tasks, {}, 0) == []
    both = live("done", 2) | live("working", 1, "w2:p1")
    assert moto.check(tasks, both, grace - 1) == []
    assert moto.check(tasks, {}, grace) == []
    assert "closed_at" not in tasks["abc-1"]


def test_closed_mark_clears_when_the_pane_comes_back(moto: ModuleType):
    tasks = {"abc-1": task()}
    grace = moto.PANE_GONE_GRACE
    closed = ([], [("abc-1", "pane", "")])
    moto.check(tasks, {}, 0)
    assert ends(moto, tasks, {}, grace) == closed
    assert moto.check(tasks, live("idle", 2), grace + 1) == []
    assert "closed_at" not in tasks["abc-1"]
    moto.check(tasks, {}, grace + 2)
    assert ends(moto, tasks, {}, 2 * grace + 2) == closed


def test_closed_pane_of_a_snooze_is_not_news(moto: ModuleType):
    tasks = {"abc-2": task(pane_id="w2:p1", snoozed=SNOOZE)}
    moto.check(tasks, {}, 0)
    assert moto.check(tasks, {}, moto.PANE_GONE_GRACE) == []


def test_end_snoozes_a_wrap_with_an_open_pr_and_tells_the_driver_of_a_refusal(
    moto: ModuleType,
):
    pr = "https://github.com/o/r/pull/7"
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(pr=pr)
    done: list[tuple[Any, ...]] = []
    setattr(
        moto, "cmd_snooze", lambda a: done.append(("snooze", a.reason, a.until_pr)) or 0
    )
    setattr(moto, "cmd_close", lambda a: done.append(("close", a.agent)) or 0)

    def end(kind: str, state: str, *text: str) -> int:
        gh = json.dumps({"state": state, "number": 7})
        with patch.object(moto, "run", return_value=gh):
            args = argparse.Namespace(agent="abc-1", kind=kind, text=list(text))
            return moto.cmd_end(args)

    end("wrap", "OPEN", "All", "set")
    end("wrap", "MERGED")
    end("snooze", "OPEN", "CI", "is", "red")
    end("pane", "OPEN")
    # A snooze report's check goes to moto snooze.
    with moto.tasks_for_update() as tasks:
        report = {"kind": "snooze", "text": "review", "at": 1.0, "until_pr": pr}
        tasks["abc-1"]["reports"] = [report]
    end("snooze", "OPEN", "review")
    assert done == [
        ("snooze", ["PR #7 in review"], None),
        ("close", "abc-1"),
        ("snooze", ["CI is red"], None),
        ("close", "abc-1"),
        ("snooze", ["review"], pr),
    ]

    def refuse(_args: Any) -> int:
        raise moto.MotoError("abc-1 is working")

    setattr(moto, "cmd_close", refuse)
    with pytest.raises(moto.MotoError):
        end("pane", "MERGED")
    assert "abc-1: could not close it after its closed pane" in (
        moto.take_notes() or ""
    )


def test_closed_pane_of_a_child_task_ends_it_once(moto: ModuleType):
    tasks = {"abc-1": task(parent="abc-9")}
    grace = moto.PANE_GONE_GRACE
    assert ends(moto, tasks, {}, 100) == ([], [])
    assert ends(moto, tasks, {}, 100 + grace) == ([], [("abc-1", "pane", "")])
    assert ends(moto, tasks, {}, 200 + grace) == ([], [])


@pytest.mark.parametrize("kind", ["wrap", "snooze"])
@pytest.mark.parametrize(
    "fields",
    [{}, {"owner": "user", "owned_since": 1.0}, {"parent": "abc-1"}],
    ids=["driver", "user", "child"],
)
def test_wrap_and_snooze_end_the_task_once_its_turn_is_over(
    moto: ModuleType, kind: str, fields: dict[str, Any]
):
    with moto.tasks_for_update() as tasks:
        tasks["abc-2"] = task(pane_id="w2:p1", agent="abc-2", **fields)
    args = argparse.Namespace(
        kind=kind, text=["All", "set"], agent=None, to_driver=False
    )
    with patch.dict("os.environ", {"HERDR_PANE_ID": "w2:p1"}):
        assert moto.cmd_report(args) == 0
    tasks = moto.read_tasks()
    now = moto.time.time()
    assert ends(moto, tasks, live("working", 2, "w2:p1"), now) == ([], [])
    ended = ([], [("abc-2", kind, "All set")])
    assert ends(moto, tasks, live("done", 3, "w2:p1"), now) == ended
    assert ends(moto, tasks, live("done", 3, "w2:p1"), now) == ([], [])


@pytest.mark.parametrize("kind", ["done", "question", "blocked"])
def test_child_done_question_and_blocked_reach_the_parent_once_its_turn_ends(
    moto: ModuleType, kind: str
):
    # The user talks to both, which changes nothing for the child's reports.
    typed = moto.time.time()
    user_typed(moto, typed)
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(owner="user", owned_since=typed)
        tasks["abc-2"] = task(
            pane_id="w2:p1", agent="abc-2", parent="abc-1", started=typed
        )
    args = argparse.Namespace(kind=kind, text=["x"], agent=None, to_driver=False)
    with patch.dict("os.environ", {"HERDR_PANE_ID": "w2:p1"}):
        assert moto.cmd_report(args) == 0
    tasks = moto.read_tasks()
    now = moto.time.time()
    outbox: list[Any] = []
    panes = live("working", 2) | live("done", 2, "w2:p1")
    assert moto.check(tasks, panes, now, outbox) == []
    assert outbox == []
    panes = live("idle", 3) | live("done", 2, "w2:p1")
    assert moto.check(tasks, panes, now, outbox) == []
    assert outbox == [("abc-2", "abc-1", f"[abc-2 {kind}] x")]
    assert moto.check(tasks, panes, now, outbox) == []
    assert len(outbox) == 1


@pytest.mark.parametrize("why", ["gone", "snoozed"])
def test_child_report_goes_to_the_driver_when_the_parent_cannot_take_it(
    moto: ModuleType, why: str
):
    tasks = {
        "abc-2": task(
            pane_id="w2:p1",
            agent="abc-2",
            parent="abc-1",
            report={"kind": "done", "text": "PR ready", "at": 1.0},
        )
    }
    if why == "snoozed":
        tasks["abc-1"] = task(snoozed=SNOOZE)
    outbox: list[Any] = []
    news = [f"abc-2 done (child of abc-1, which is {why}): PR ready"]
    assert moto.check(tasks, live("done", 2, "w2:p1"), 0, outbox) == news
    assert moto.check(tasks, live("done", 2, "w2:p1"), 0, outbox) == []
    assert outbox == []


def test_unknown_state_is_skipped(moto: ModuleType):
    tasks = {"abc-1": task()}
    assert moto.check(tasks, live("unknown", 2), 0) == []
    assert tasks["abc-1"]["seen"] == {"status": "working"}


def test_report_finds_its_task_by_pane_and_keeps_the_pr(moto: ModuleType):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task()
    args = argparse.Namespace(
        kind="done",
        text=["PR", "https://github.com/o/r/pull/7", "ready"],
        agent=None,
        to_driver=False,
    )
    with patch.dict("os.environ", {"HERDR_PANE_ID": "w1:p1"}):
        assert moto.cmd_report(args) == 0
    saved = moto.read_tasks()["abc-1"]
    assert saved["report"]["kind"] == "done"
    assert saved["pr"] == "https://github.com/o/r/pull/7"


def passed_on_report(moto: ModuleType, env: dict[str, str]) -> None:
    args = argparse.Namespace(kind="done", text=["Done."], agent=None, to_driver=True)
    with patch.dict("os.environ", env):
        assert moto.cmd_report(args) == 0


def test_report_finds_its_task_by_session_when_the_environment_names_the_driver(
    moto: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
):
    monkeypatch.setattr(moto, "CLAUDE_HOME", tmp_path / "claude")
    moto.write_driver(pane_id="w9:p9", session="d1")
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(session="s1")
    # A worker moved to the background carries the driver pane's environment.
    env = {"HERDR_PANE_ID": "w9:p9", "MOTO_ROLE": "driver"}
    passed_on_report(moto, env | {"CLAUDE_CODE_SESSION_ID": "s1"})
    assert moto.read_tasks()["abc-1"]["report"]["to_driver"] is True
    # The continuation of the worker's session is the worker too, and the task
    # records the new session id.
    directory = moto.session_dir(str(moto.MOTO_HOME))
    directory.mkdir(parents=True)
    moved = {"type": "continued-in", "continuedInSessionId": "s2"}
    (directory / "s1.jsonl").write_text(json.dumps(moved) + "\n")
    capsys.readouterr()
    passed_on_report(moto, env | {"CLAUDE_CODE_SESSION_ID": "s2"})
    assert moto.UNTRACKED not in capsys.readouterr().out
    assert moto.read_tasks()["abc-1"]["session"] == "s2"


def test_the_driver_session_is_untracked_even_in_a_worker_pane(
    moto: ModuleType, capsys: Any
):
    moto.write_driver(pane_id="w9:p9", session="d1")
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(session="s1")
    passed_on_report(moto, {"HERDR_PANE_ID": "w1:p1", "CLAUDE_CODE_SESSION_ID": "d1"})
    assert moto.UNTRACKED in capsys.readouterr().out
    assert not moto.read_tasks()["abc-1"]["report"]


def test_reports_while_the_user_owns_the_task_reach_the_driver_only_when_passed_on(
    moto: ModuleType, capsys: pytest.CaptureFixture[str]
):
    user_typed(moto, moto.time.time())
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task()
        assert moto.check(tasks, live("working", 1), moto.time.time()) == []
    sent = (
        ("question", False, []),
        ("blocked", False, []),
        ("question", True, ["abc-1 question (passed on): question"]),
        # A done is a revision in conversation with the user, not news.
        ("done", False, []),
    )
    with patch.dict("os.environ", {"HERDR_PANE_ID": "w1:p1"}):
        for kind, to_driver, news in sent:
            args = argparse.Namespace(
                kind=kind, text=[kind], agent=None, to_driver=to_driver
            )
            assert moto.cmd_report(args) == 0
            tasks = moto.read_tasks()
            now = moto.time.time()
            assert moto.check(tasks, live("done", 2), now) == news
            assert moto.check(tasks, live("done", 3), now) == []
            with moto.tasks_for_update() as saved:
                saved.update(tasks)


def test_reports_sent_between_two_watches_all_reach_the_driver_in_order(
    moto: ModuleType,
):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task()
    with patch.dict("os.environ", {"HERDR_PANE_ID": "w1:p1"}):
        for text in ("one", "two", "three"):
            args = argparse.Namespace(
                kind="question", text=[text], agent=None, to_driver=False
            )
            assert moto.cmd_report(args) == 0
    tasks = moto.read_tasks()
    assert moto.check(tasks, live("done", 2), moto.time.time()) == [
        f"abc-1 question: {text}" for text in ("one", "two", "three")
    ]
    assert moto.check(tasks, live("done", 2), moto.time.time()) == []
    assert tasks["abc-1"]["report"]["text"] == "three"


def test_failed_update_writes_nothing(moto: ModuleType, state_home: Path):
    with pytest.raises(moto.MotoError):
        with moto.tasks_for_update() as tasks:
            tasks["abc-1"] = task()
            raise moto.MotoError("boom")
    assert not (state_home / "moto/tasks.json").exists()


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


@pytest.fixture
def pushed_clone(tmp_path: Path) -> Path:
    remote, clone = tmp_path / "remote.git", tmp_path / "clone"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    subprocess.run(
        ["git", "clone", "-q", str(remote), str(clone)], check=True, capture_output=True
    )
    git(
        clone,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "one",
    )
    git(clone, "push", "-q", "origin", "HEAD")
    return clone


def test_pushed_clean_checkout_is_safe_to_remove(moto: ModuleType, pushed_clone: Path):
    assert moto.unsaved_work(str(pushed_clone)) is None


def test_uncommitted_changes_block_removal(moto: ModuleType, pushed_clone: Path):
    (pushed_clone / "new.txt").write_text("x")
    assert (
        moto.unsaved_work(str(pushed_clone)) == "the worktree has uncommitted changes"
    )


def test_unpushed_commits_block_removal_unless_merged(
    moto: ModuleType, pushed_clone: Path
):
    git(
        pushed_clone,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "two",
    )
    head = subprocess.run(
        ["git", "-C", str(pushed_clone), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    real_run = moto.run

    def fake_gh(pr: dict[str, str]):
        def run(args: list[str], **kwargs: Any) -> str:
            return json.dumps(pr) if args[0] == "gh" else real_run(args, **kwargs)

        return run

    with patch.object(moto, "run", fake_gh({"state": "OPEN", "headRefOid": head})):
        assert (
            moto.unsaved_work(str(pushed_clone))
            == "1 commit is on no remote and in no merged PR"
        )
    with patch.object(moto, "run", fake_gh({"state": "MERGED", "headRefOid": head})):
        assert moto.unsaved_work(str(pushed_clone)) is None


def close(
    moto: ModuleType,
    status: str,
    turns: list[float],
    force: bool = False,
    **fields: Any,
) -> tuple[MagicMock, MagicMock]:
    """Run moto close on a main-checkout task, which skips the unsaved-work check."""
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(**({"branch": None, "started": 500.0} | fields))
    with (
        patch.object(moto, "live_agents", return_value=live(status, 1)),
        patch.object(moto.time, "time", return_value=1015.0),
        patch.object(moto, "user_turns", return_value=turns) as user_turns,
        patch.object(moto, "herdr") as herdr,
    ):
        moto.cmd_close(argparse.Namespace(agent="abc-1", force=force))
    return herdr, user_turns


DONE = {"kind": "done", "text": "Fixed.", "at": 900.0}


@pytest.mark.parametrize("status", ["working", "blocked"])
def test_close_refuses_a_busy_worker(moto: ModuleType, status: str):
    with pytest.raises(moto.MotoError, match=f"^abc-1 is {status}; wait for it"):
        close(moto, status, [], report=DONE)
    assert "abc-1" in moto.read_tasks()


def test_close_refuses_a_worker_the_user_typed_to_since_its_report(
    moto: ModuleType,
):
    with pytest.raises(moto.MotoError) as error:
        close(moto, "idle", [950.0, 1000.0], report=DONE)
    assert str(error.value).startswith(
        "the user typed in abc-1's pane 2 times since its last report, last 15s ago;"
    )
    assert "abc-1" in moto.read_tasks()


def test_close_without_a_report_counts_the_user_s_prompts_since_the_start(
    moto: ModuleType,
):
    with pytest.raises(moto.MotoError, match="1 time since it started"):
        close(moto, "done", [1000.0])
    herdr, user_turns = close(moto, "done", [])
    user_turns.assert_called_once()
    assert user_turns.call_args.args[2] == 500.0
    herdr.assert_called_once_with("tab", "close", "w1:t1")


@pytest.mark.parametrize("kind", ["wrap", "snooze"])
def test_close_lets_a_worker_the_user_ended_finish_its_turn(
    moto: ModuleType, kind: str
):
    wrap = {**DONE, "kind": kind}
    herdr, _ = close(moto, "working", [], report=wrap)
    herdr.assert_called_once_with("tab", "close", "w1:t1")
    assert "abc-1" not in moto.read_tasks()
    # A prompt after the report still means the user changed their mind.
    with pytest.raises(moto.MotoError, match="since its last report"):
        close(moto, "working", [1000.0], report=wrap)


def test_close_counts_a_pane_closed_after_the_last_prompt_as_done(
    moto: ModuleType,
):
    herdr, _ = close(moto, "gone", [950.0, 1000.0], report=DONE, closed_at=1005.0)
    herdr.assert_called_once_with("tab", "close", "w1:t1")
    assert "abc-1" not in moto.read_tasks()
    # A prompt after the pane closed came from a session resumed elsewhere.
    with pytest.raises(moto.MotoError, match="2 times since its last report"):
        close(moto, "gone", [950.0, 1010.0], report=DONE, closed_at=1005.0)


def test_close_ignores_the_pane_of_a_snoozed_task(moto: ModuleType):
    herdr, _ = close(moto, "working", [], report=DONE, snoozed=SNOOZE)
    # Snooze closed its tab, and Herdr may have given that id to another one.
    herdr.assert_not_called()


def test_forced_close_skips_the_busy_checks(moto: ModuleType):
    herdr, user_turns = close(moto, "working", [1000.0], force=True, report=DONE)
    user_turns.assert_not_called()
    herdr.assert_called_once_with("tab", "close", "w1:t1")


@pytest.fixture
def worktree(pushed_clone: Path) -> Path:
    """A pushed linked worktree of pushed_clone, on ABC-7-fix."""
    path = pushed_clone.parent / "clone-ABC-7-fix"
    git(pushed_clone, "worktree", "add", "-q", "-b", "ABC-7-fix", str(path))
    git(path, "push", "-q", "-u", "origin", "ABC-7-fix")
    return path


@pytest.fixture
def claude_home(moto: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(moto, "CLAUDE_HOME", tmp_path / "claude")


def report_from(
    moto: ModuleType,
    kind: str,
    cwd: Path,
    pane_id: str = "w4:p2",
    session: str | None = "s7",
    to_driver: bool = False,
    **fields: Any,
) -> MagicMock:
    """Run moto report in a Claude session the user started in cwd."""
    agent = claude_in(
        pane_id,
        "working",
        cwd=str(cwd),
        terminal_title_stripped="Widgets research notes",
        **fields,
    )
    env = {"HERDR_PANE_ID": pane_id} | (
        {"CLAUDE_CODE_SESSION_ID": session} if session else {}
    )
    args = argparse.Namespace(
        kind=kind, text=["All", "done."], agent=None, to_driver=to_driver
    )
    with (
        patch.dict("os.environ", env),
        patch.object(moto, "live_agents", return_value={pane_id: agent}),
        patch.object(moto, "herdr") as herdr,
    ):
        assert moto.cmd_report(args) == 0
    return herdr


def panes_in(*panes: tuple[str, Path]) -> Any:
    """A herdr stand-in whose pane list holds these (tab, cwd) panes."""
    listing = {"panes": [{"tab_id": tab, "cwd": str(cwd)} for tab, cwd in panes]}

    def herdr(*args: str, **_: Any) -> dict[str, Any]:
        return listing if args == ("pane", "list") else {}

    return MagicMock(side_effect=herdr)


def close_adopted(moto: ModuleType, name: str, herdr: MagicMock) -> None:
    with (
        patch.object(moto, "live_agents", return_value=live("idle", 1, "w4:p2")),
        patch.object(moto, "user_turns", return_value=[]),
        patch.object(moto, "herdr", herdr),
    ):
        moto.cmd_close(argparse.Namespace(agent=name, force=False))


def branch_exists(repo: Path, branch: str) -> bool:
    found = subprocess.run(
        ["git", "-C", str(repo), "show-ref", "--quiet", f"refs/heads/{branch}"]
    )
    return found.returncode == 0


@pytest.mark.usefixtures("claude_home")
def test_wrap_from_a_session_the_user_started_adopts_it(
    moto: ModuleType,
    pushed_clone: Path,
    worktree: Path,
):
    herdr = report_from(moto, "wrap", worktree)
    herdr.assert_any_call("agent", "rename", "w4:p2", "abc-7")
    saved = moto.read_tasks()["abc-7"]
    assert (saved["repo"], saved["branch"], saved["cwd"]) == (
        str(pushed_clone),
        "ABC-7-fix",
        str(worktree),
    )
    assert (saved["tab_id"], saved["session"], saved["adopted"]) == (
        "w4:t1",
        "s7",
        True,
    )
    assert [e["event"] for e in events(moto)] == ["adopt", "report"]
    # The watch ends it like any worker's.
    now = moto.time.time()
    ended = ([], [("abc-7", "wrap", "All done.")])
    assert ends(moto, moto.read_tasks(), live("done", 10, "w4:p2"), now) == ended


@pytest.mark.usefixtures("claude_home")
def test_a_report_passed_on_from_a_session_the_user_started_reaches_the_driver(
    moto: ModuleType, worktree: Path
):
    # Such as a PR review the user opened in its own worktree by hand.
    report_from(moto, "question", worktree, to_driver=True)
    saved = moto.read_tasks()["abc-7"]
    assert (saved["adopted"], saved["owner"]) == (True, "user")
    now, tasks = moto.time.time(), moto.read_tasks()
    assert moto.check(tasks, live("done", 10, "w4:p2"), now) == [
        "abc-7 question (passed on): All done."
    ]
    # The user keeps it, so a later turn without a report is no stall.
    assert moto.check(tasks, live("done", 11, "w4:p2"), now + 60) == []


@pytest.mark.usefixtures("claude_home")
def test_only_a_user_s_own_session_ending_its_work_is_adopted(
    moto: ModuleType,
    pushed_clone: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
):
    untracked = [
        report_from(moto, "done", pushed_clone),
        report_from(moto, "question", pushed_clone),
        report_from(moto, "wrap", pushed_clone, session=None),
        report_from(moto, "wrap", pushed_clone, agent="codex"),
    ]
    moto.write_driver(pane_id="w4:p2")
    untracked.append(report_from(moto, "wrap", pushed_clone))
    moto.driver_path().unlink()
    monkeypatch.setattr(moto, "MOTO_HOME", pushed_clone)
    untracked.append(report_from(moto, "snooze", pushed_clone, pane_id="w4:p3"))
    for herdr in untracked:
        herdr.assert_not_called()
    assert capsys.readouterr().out.count("Tell the user directly") == len(untracked)
    assert moto.read_tasks() == {}


@pytest.mark.usefixtures("claude_home")
def test_a_session_a_task_owns_moves_its_task_instead_of_a_second_one(
    moto: ModuleType, pushed_clone: Path
):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(session="s7")
    report_from(moto, "wrap", pushed_clone)
    saved = moto.read_tasks()
    assert list(saved) == ["abc-1"]
    assert saved["abc-1"]["pane_id"] == "w4:p2"
    assert "adopted" not in saved["abc-1"]


def test_adopted_name_prefers_a_jira_key_and_stays_unique(moto: ModuleType):
    tasks: dict[str, Any] = {"abc-242": {}}
    agents = {"w1:p1": {"name": "widgets-and-gadgets"}}
    assert moto.adopted_name(tasks, agents, [None, "ABC-242-retry"]) == "abc-242-2"
    assert (
        moto.adopted_name(tasks, agents, [None, "Widgets and gadgets research"])
        == "widgets-and-gadgets-2"
    )
    assert moto.adopted_name({}, {}, ["", "42 things"]) == "session-42-things"


@pytest.mark.usefixtures("claude_home")
def test_closing_an_adopted_main_checkout_session_closes_only_its_tab(
    moto: ModuleType, pushed_clone: Path
):
    report_from(moto, "wrap", pushed_clone)
    assert moto.read_tasks()["widgets-research-notes"]["branch"] is None
    herdr = MagicMock()
    close_adopted(moto, "widgets-research-notes", herdr)
    herdr.assert_called_once_with("tab", "close", "w4:t1")
    assert pushed_clone.is_dir()
    assert moto.read_tasks() == {}


@pytest.mark.usefixtures("claude_home")
def test_closing_an_adopted_session_removes_a_worktree_of_its_own(
    moto: ModuleType, pushed_clone: Path, worktree: Path
):
    report_from(moto, "wrap", worktree)
    # Neovim beside it in its tab, and another session in the main checkout.
    herdr = panes_in(("w4:t1", worktree), ("w4:t1", worktree), ("w2:t1", pushed_clone))
    close_adopted(moto, "abc-7", herdr)
    herdr.assert_any_call("tab", "close", "w4:t1")
    assert not worktree.exists()
    assert not branch_exists(pushed_clone, "ABC-7-fix")


@pytest.mark.usefixtures("claude_home")
def test_closing_an_adopted_session_keeps_a_worktree_another_tab_uses(
    moto: ModuleType, pushed_clone: Path, worktree: Path
):
    report_from(moto, "wrap", worktree)
    (worktree / "web").mkdir()
    herdr = panes_in(("w4:t1", worktree), ("w4:t2", worktree / "web"))
    close_adopted(moto, "abc-7", herdr)
    assert [c.args for c in herdr.call_args_list] == [
        ("pane", "list"),
        ("tab", "close", "w4:t1"),
    ]
    assert worktree.is_dir()
    assert branch_exists(pushed_clone, "ABC-7-fix")


@pytest.mark.parametrize("shared", [True, False])
@pytest.mark.usefixtures("claude_home")
def test_snoozing_an_adopted_session_removes_only_a_worktree_of_its_own(
    moto: ModuleType, pushed_clone: Path, worktree: Path, shared: bool
):
    report_from(moto, "snooze", worktree)
    session_file(moto.session_dir(str(worktree)), "s7", mtime=100)
    others = [("w4:t2", worktree)] if shared else []
    herdr = panes_in(("w4:t1", worktree), *others)
    with (
        patch.object(moto, "live_agents", return_value=live("idle", 1, "w4:p2")),
        patch.object(moto, "herdr", herdr),
    ):
        moto.cmd_snooze(argparse.Namespace(agent="abc-7", reason=["review"]))
    herdr.assert_any_call("tab", "close", "w4:t1")
    snooze = moto.read_tasks()["abc-7"]["snoozed"]
    assert (snooze["worktree"], snooze["branch"]) == (not shared, "ABC-7-fix")
    assert worktree.is_dir() == shared
    assert branch_exists(pushed_clone, "ABC-7-fix")
    if not shared:
        return
    # Wake reopens the worktree it shared, not the main checkout.
    details = {
        "cwd": str(worktree),
        "pane_id": "w5:p1",
        "tab_id": "w5:t1",
        "workspace_id": "w5",
    }
    with (
        patch.object(moto, "run", return_value=json.dumps(details)) as run,
        patch.object(moto, "live_agents", return_value=live("idle", 3, "w5:p1")),
    ):
        moto.cmd_wake(argparse.Namespace(agent="abc-7", text=[]))
    assert run.call_args.args[0][:6] == [
        "spawn-session",
        "--json",
        "--repo",
        str(worktree),
        "--name",
        "abc-7",
    ]
    assert "--worktree" not in run.call_args.args[0]


def test_worker_tells_only_its_own_children_under_its_name(moto: ModuleType):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task()
        tasks["abc-2"] = task(pane_id="w2:p1", agent="abc-2", parent="abc-1")
        tasks["abc-3"] = task(pane_id="w3:p1", agent="abc-3")
    with (
        patch.dict("os.environ", {"HERDR_PANE_ID": "w1:p1"}),
        patch.object(moto, "herdr", return_value={}) as herdr,
    ):
        assert moto.cmd_tell(argparse.Namespace(agent="abc-2", text=["Retry."])) == 0
        for agent in ("abc-3", "abc-1"):
            with pytest.raises(moto.MotoError, match="only the tasks it started"):
                moto.cmd_tell(argparse.Namespace(agent=agent, text=["x"]))
        with pytest.raises(moto.MotoError, match="To reach the driver"):
            moto.cmd_tell(argparse.Namespace(agent="driver", text=["x"]))
        with pytest.raises(moto.MotoError, match=r"tags yours \[abc-1\]"):
            moto.cmd_tell(argparse.Namespace(agent="abc-2", text=["[driver]", "x"]))
    with (
        patch.dict("os.environ", {"HERDR_PANE_ID": "w2:p1"}),
        pytest.raises(moto.MotoError, match="moto report reaches it"),
    ):
        moto.cmd_tell(argparse.Namespace(agent="abc-1", text=["x"]))
    herdr.assert_called_once_with("agent", "prompt", "abc-2", "[abc-1] Retry.")
    tell = events(moto)[-1]
    assert (tell["event"], tell["agent"], tell["from"]) == ("tell", "abc-2", "abc-1")


def session_file(
    directory: Path, session: str, *titles: str, mtime: float, cwd: str | None = None
) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{session}.jsonl"
    lines = [json.dumps({"type": "user", "message": "hi", "cwd": cwd})]
    lines += [json.dumps({"type": "custom-title", "customTitle": t}) for t in titles]
    path.write_text("\n".join(lines) + "\n")
    os.utime(path, (mtime, mtime))


def test_session_is_the_newest_whose_last_title_matches(
    moto: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(moto, "CLAUDE_HOME", tmp_path / "claude")
    directory = moto.session_dir("/code/widgets.x/ABC-1")
    assert directory == tmp_path / "claude/projects/-code-widgets-x-ABC-1"
    session_file(directory, "old", "ABC-1 fix", mtime=100)
    session_file(directory, "new", "ABC-1 fix", mtime=200)
    session_file(directory, "renamed", "ABC-1 fix", "other", mtime=300)
    assert moto.find_session("/code/widgets.x/ABC-1", "ABC-1 fix") == "new"
    with pytest.raises(moto.MotoError, match="is named 'nope'"):
        moto.find_session("/code/widgets.x/ABC-1", "nope")
    with pytest.raises(moto.MotoError, match="No Claude sessions recorded"):
        moto.find_session("/code/elsewhere", "ABC-1 fix")


SNOOZE = {"session": "s1", "reason": "waiting on infra", "at": 100.0}


def test_snoozed_task_never_wakes(moto: ModuleType):
    tasks = {"abc-1": task(snoozed=SNOOZE)}
    assert moto.check(tasks, {}, 200) == []


def test_wake_resumes_the_session_at_the_same_worktree_path(
    moto: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(moto, "CLAUDE_HOME", tmp_path / "claude")
    cwd = "/code/widgets-ABC-1-fix"
    session_file(moto.session_dir(cwd), "s1", "ABC-1 fix", mtime=100)
    snooze = {**SNOOZE, "title": "ABC-1 fix", "cwd": cwd, "worktree": True}
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(snoozed=snooze, owner="user", owned_since=50.0)
    details = {"cwd": cwd, "pane_id": "w5:p1", "tab_id": "w5:t1", "workspace_id": "w5"}
    args = argparse.Namespace(agent="abc-1", text=["Infra", "is", "done."])
    with (
        patch.object(moto, "run", return_value=json.dumps(details)) as run,
        patch.object(moto, "live_agents", return_value=live("working", 3, "w5:p1")),
    ):
        assert moto.cmd_wake(args) == 0
    assert run.call_args.args[0] == [
        "spawn-session",
        "--json",
        "--repo",
        "/code/widgets",
        "--name",
        "abc-1",
        "--worktree",
        "ABC-1-fix",
        "--path",
        cwd,
        "--title",
        "ABC-1 fix",
        "--resume",
        "s1",
    ]
    assert run.call_args.kwargs["stdin"] == "[driver] Infra is done.\n"
    saved = moto.read_tasks()["abc-1"]
    assert "snoozed" not in saved
    assert (saved["pane_id"], saved["seen"]["status"]) == ("w5:p1", "working")


def test_wake_resumes_a_session_filed_under_another_checkout(
    moto: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(moto, "CLAUDE_HOME", tmp_path / "claude")
    # The worker opened a worktree and its session ran there, not in the task's cwd.
    worktree = tmp_path / "widgets-sketch"
    (worktree / "docs").mkdir(parents=True)
    directory = moto.session_dir(str(worktree))
    session_file(directory, "s1", mtime=100, cwd=str(worktree / "docs"))
    with (directory / "s1.jsonl").open("a") as transcript:
        transcript.write(json.dumps({"type": "user", "cwd": str(worktree)}) + "\n")
    worker = task(branch=None, cwd="/code/widgets", session="s1")
    assert moto.transcript(worker, None) == directory / "s1.jsonl"
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = worker | {"snoozed": {**SNOOZE, "cwd": "/code/widgets"}}
    details = {
        "cwd": str(worktree),
        "pane_id": "w5:p1",
        "tab_id": "w5:t1",
        "workspace_id": "w5",
    }
    with (
        patch.object(moto, "run", return_value=json.dumps(details)) as run,
        patch.object(moto, "live_agents", return_value=live("idle", 3, "w5:p1")),
    ):
        assert moto.cmd_wake(argparse.Namespace(agent="abc-1", text=[])) == 0
    command = run.call_args.args[0]
    assert command[2:4] == ["--repo", str(worktree)]
    assert command[-2:] == ["--resume", "s1"]
    assert moto.read_tasks()["abc-1"]["cwd"] == str(worktree)


def no_workspaces(*args: str, **_: Any) -> dict[str, Any]:
    """A herdr stand-in with no workspace or pane open on any checkout."""
    return {"workspaces": [], "panes": []}


def spawn_session_restoring(moto: ModuleType) -> MagicMock:
    """A run stand-in whose spawn-session puts the worktree back with git, as
    spawn-session under hc does, and runs every other command for real."""
    real_run = sys.modules["moto.common"].run

    def fake(command: list[str], **kwargs: Any) -> str:
        if command[0] != "spawn-session":
            return real_run(command, **kwargs)
        repo = Path(command[command.index("--repo") + 1])
        branch = command[command.index("--worktree") + 1]
        path = command[command.index("--path") + 1]
        cwd = moto.git_worktree(repo, branch, None, path)
        return json.dumps(
            {
                "cwd": str(cwd),
                "pane_id": "w5:p1",
                "tab_id": "w5:t1",
                "workspace_id": "w5",
            }
        )

    return MagicMock(side_effect=fake)


def snoozed_worker(moto: ModuleType, repo: Path, worktree: Path, **fields: Any) -> None:
    """Snooze a worker spawned in worktree, which removes the worktree."""
    session_file(moto.session_dir(str(worktree)), "s7", mtime=100)
    with moto.tasks_for_update() as tasks:
        tasks["abc-7"] = task(
            agent="abc-7",
            pane_id="w4:p2",
            tab_id="w4:t1",
            workspace_id="w4",
            repo=str(repo),
            branch="ABC-7-fix",
            cwd=str(worktree),
            session="s7",
            **fields,
        )
    with (
        patch.object(moto, "live_agents", return_value=live("idle", 1, "w4:p2")),
        patch.object(moto, "herdr", MagicMock(side_effect=no_workspaces)),
    ):
        moto.cmd_snooze(argparse.Namespace(agent="abc-7", reason=["review"]))


def tool_shell(command: str) -> str:
    """The command line of a shell Claude's Bash tool runs command in."""
    return (
        "/bin/zsh -c source /h/.claude/shell-snapshots/snapshot-zsh-1.sh"
        + f" 2>/dev/null || true && eval '{command}' < /dev/null && pwd -P >| /t/cwd"
    )


@pytest.mark.parametrize(
    ("note", "commands", "found"),
    [
        ("1 shell still running", ["prctl watch 7 --timeout 60m"], [60]),
        (
            "1 shell still running",
            ["cd /w; prctl watch 7 --since '\"'\"'2026-12-07T16:08:03Z'\"'\"'"],
            [60],
        ),
        ("Running make test", ["prctl watch 7"], []),
        ("2 shells still running", ["prctl watch 7", "make dev"], []),
        ("1 shell still running", ["prctl watch 7 && make deploy"], []),
        ("2 shells still running", ["prctl watch 7"], []),
    ],
)
def test_only_a_babysit_wait_lets_a_working_worker_snooze(
    moto: ModuleType, note: str, commands: list[str], found: list[int]
):
    agent = {"agent_status": "working", "status_note": note, "agent_pid": 50}
    procs = [(40, 50, "mcp-server --stdio"), (90, 1, tool_shell("prctl watch 8"))]
    procs += [(60 + i, 50, tool_shell(c)) for i, c in enumerate(commands)]
    assert moto.babysit_watches(agent, procs) == found


@pytest.mark.parametrize("babysitting", [True, False])
@pytest.mark.usefixtures("claude_home")
def test_snooze_stops_a_babysit_wait_and_refuses_real_work(
    moto: ModuleType, pushed_clone: Path, worktree: Path, babysitting: bool
):
    session_file(moto.session_dir(str(worktree)), "s7", mtime=100)
    with moto.tasks_for_update() as tasks:
        tasks["abc-7"] = task(
            agent="abc-7",
            pane_id="w4:p2",
            tab_id="w4:t1",
            repo=str(pushed_clone),
            branch="ABC-7-fix",
            cwd=str(worktree),
            session="s7",
        )
    agents = live("working", 1, "w4:p2")
    note = "1 shell still running" if babysitting else "Running make test"
    agents["w4:p2"] |= {"status_note": note, "agent_pid": 50}
    snoozing = sys.modules["moto.snoozing"]
    with (
        patch.object(moto, "live_agents", return_value=agents),
        patch.object(moto, "herdr", MagicMock(side_effect=no_workspaces)),
        patch.object(
            moto, "processes", return_value=[(60, 50, tool_shell("prctl watch 7"))]
        ),
        patch.object(snoozing.os, "killpg") as killpg,
    ):
        args = argparse.Namespace(agent="abc-7", reason=["review"])
        if babysitting:
            moto.cmd_snooze(args)
        else:
            with pytest.raises(moto.MotoError, match="mid-turn"):
                moto.cmd_snooze(args)
    assert ("snoozed" in moto.read_tasks()["abc-7"]) == babysitting
    assert worktree.exists() != babysitting
    assert killpg.call_count == babysitting


@pytest.mark.usefixtures("claude_home")
def test_wake_after_a_snooze_restores_the_worktree_and_its_branch(
    moto: ModuleType, pushed_clone: Path, worktree: Path
):
    snoozed_worker(moto, pushed_clone, worktree)
    assert not worktree.exists()
    snoozing = sys.modules["moto.snoozing"]
    wake = argparse.Namespace(agent="abc-7", text=["Go", "on."])
    # While the main checkout has the branch, a wake would land there: refuse.
    git(pushed_clone, "switch", "-q", "ABC-7-fix")
    with (
        patch.object(snoozing, "run", spawn_session_restoring(moto)) as run,
        pytest.raises(moto.MotoError, match="not the task's own worktree"),
    ):
        moto.cmd_wake(wake)
    assert not any(c.args[0][0] == "spawn-session" for c in run.call_args_list)
    assert "snoozed" in moto.read_tasks()["abc-7"]
    git(pushed_clone, "switch", "-q", "-")
    with (
        patch.object(snoozing, "run", spawn_session_restoring(moto)),
        patch.object(moto, "live_agents", return_value=live("working", 3, "w5:p1")),
    ):
        assert moto.cmd_wake(wake) == 0
    head = subprocess.run(
        ["git", "-C", str(worktree), "branch", "--show-current"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert head == "ABC-7-fix"
    saved = moto.read_tasks()["abc-7"]
    assert (saved["cwd"], saved["branch"]) == (str(worktree), "ABC-7-fix")
    woke = events(moto)[-1]
    assert (woke["event"], woke["branch"], woke["worktree"]) == (
        "wake",
        "ABC-7-fix",
        True,
    )


@pytest.mark.usefixtures("claude_home")
def test_wake_recreates_a_worktree_whose_branch_is_gone_detached(
    moto: ModuleType, pushed_clone: Path, worktree: Path
):
    snoozed_worker(moto, pushed_clone, worktree)
    git(pushed_clone, "branch", "-q", "-D", "ABC-7-fix")
    git(pushed_clone, "push", "-q", "origin", "--delete", "ABC-7-fix")
    # Claude wrote into the folder after the worktree went.
    (worktree / ".claude").mkdir(parents=True)
    (worktree / ".claude/settings.local.json").write_text("{}\n")
    real_run = sys.modules["moto.common"].run

    def fake(command: list[str], **kwargs: Any) -> str:
        if command[0] != "spawn-session":
            return real_run(command, **kwargs)
        cwd = command[command.index("--repo") + 1]
        return json.dumps(
            {"cwd": cwd, "pane_id": "w5:p1", "tab_id": "w5:t1", "workspace_id": "w5"}
        )

    snoozing = sys.modules["moto.snoozing"]
    with (
        patch.object(snoozing, "run", MagicMock(side_effect=fake)) as run,
        patch.object(moto, "live_agents", return_value=live("working", 3, "w5:p1")),
    ):
        moto.cmd_wake(argparse.Namespace(agent="abc-7", text=[]))
    spawned = next(
        c.args[0] for c in run.call_args_list if c.args[0][0] == "spawn-session"
    )
    assert "--worktree" not in spawned
    assert spawned[spawned.index("--repo") + 1] == str(worktree)
    assert real_run(["git", "branch", "--show-current"], cwd=worktree) == ""
    assert real_run(["git", "rev-parse", "HEAD"], cwd=worktree) == real_run(
        ["git", "rev-parse", "HEAD"], cwd=pushed_clone
    )
    assert (worktree / ".claude/settings.local.json").read_text() == "{}\n"
    assert "snoozed" not in moto.read_tasks()["abc-7"]


@pytest.mark.parametrize("same_tab", [True, False])
def test_closing_a_task_in_a_shared_main_checkout_closes_only_its_own_pane(
    moto: ModuleType, pushed_clone: Path, same_tab: bool
):
    # A task with a branch that ended up in the main checkout, beside another task.
    git(pushed_clone, "switch", "-q", "-c", "ABC-7-fix")
    git(pushed_clone, "push", "-q", "-u", "origin", "ABC-7-fix")
    here = {"repo": str(pushed_clone), "cwd": str(pushed_clone), "workspace_id": "w4"}
    with moto.tasks_for_update() as tasks:
        tasks["abc-7"] = task(
            agent="abc-7", pane_id="w4:p2", tab_id="w4:t2", branch="ABC-7-fix", **here
        )
        tasks["other"] = task(
            agent="other",
            pane_id="w4:p1",
            tab_id="w4:t2" if same_tab else "w4:t1",
            branch="main",
            **here,
        )
    with (
        patch.object(moto, "live_agents", return_value=live("idle", 1, "w4:p2")),
        patch.object(moto, "user_turns", return_value=[]),
        patch.object(moto, "herdr") as herdr,
    ):
        moto.cmd_close(argparse.Namespace(agent="abc-7", force=False))
    expected = ("pane", "close", "w4:p2") if same_tab else ("tab", "close", "w4:t2")
    assert [c.args for c in herdr.call_args_list] == [expected]
    assert pushed_clone.is_dir()
    assert branch_exists(pushed_clone, "ABC-7-fix")
    assert list(moto.read_tasks()) == ["other"]


def herdr_backend(_moto: ModuleType) -> ModuleType:
    return importlib.import_module("moto.herdr_backend")


def closing_with(moto: ModuleType, refusals: dict[tuple[str, ...], list[str]]):
    """A herdr stand-in that fails each command with its queued codes, then works."""
    calls: list[tuple[str, ...]] = []

    def herdr(*args: str, **_: Any) -> dict[str, Any]:
        calls.append(args)
        if refusals.get(args):
            raise moto.MotoError(
                json.dumps({"error": {"code": refusals[args].pop(0), "message": "x"}})
            )
        if args[:2] == ("tab", "get"):
            return {"tab": {"tab_id": args[2], "workspace_id": args[2].split(":")[0]}}
        return {}

    return calls, herdr


@pytest.mark.parametrize(
    ("close", "close_it"),
    [
        (
            ("tab", "close", "w1:t1"),
            lambda moto: herdr_backend(moto).close_tab("w1:p1", "w1:t1"),
        ),
        (
            ("pane", "close", "w1:p1"),
            lambda moto: herdr_backend(moto).close_pane("w1:p1", "w1:t1"),
        ),
    ],
)
def test_a_close_that_would_end_a_worktree_group_leaves_a_shell_tab_behind(
    moto: ModuleType, close: tuple[str, ...], close_it: Any
):
    calls, herdr = closing_with(moto, {close: ["confirmation_required"]})
    with patch.object(moto, "herdr", herdr):
        close_it(moto)
    assert calls == [
        close,
        ("tab", "get", "w1:t1"),
        ("tab", "create", "--workspace", "w1", "--no-focus"),
        close,
    ]


@pytest.mark.parametrize(
    ("close", "gone", "close_it"),
    [
        (
            ("tab", "close", "w1:t1"),
            "tab_not_found",
            lambda moto: herdr_backend(moto).close_tab("w1:p1", "w1:t1"),
        ),
        (
            ("pane", "close", "w1:p1"),
            "pane_not_found",
            lambda moto: herdr_backend(moto).close_pane("w1:p1", "w1:t1"),
        ),
    ],
)
def test_a_close_of_something_already_gone_is_not_an_error(
    moto: ModuleType, close: tuple[str, ...], gone: str, close_it: Any
):
    calls, herdr = closing_with(moto, {close: [gone]})
    with patch.object(moto, "herdr", herdr):
        close_it(moto)
    assert calls == [close]


def test_any_other_refused_close_raises_and_opens_no_tab(moto: ModuleType):
    close = ("tab", "close", "w1:t1")
    calls, herdr = closing_with(moto, {close: ["internal_error"]})
    with patch.object(moto, "herdr", herdr), pytest.raises(moto.MotoError):
        herdr_backend(moto).close_tab("w1:p1", "w1:t1")
    assert calls == [close]


def test_wake_refuses_a_session_missing_from_its_folder(
    moto: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(moto, "CLAUDE_HOME", tmp_path / "claude")
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(snoozed=SNOOZE)
    with pytest.raises(moto.MotoError, match="Session s1 is not in"):
        moto.cmd_wake(argparse.Namespace(agent="abc-1", text=[]))


def claude_in(pane_id: str, status: str = "idle", **fields: Any) -> dict[str, Any]:
    workspace = pane_id.split(":")[0]
    return {
        "pane_id": pane_id,
        "agent": "claude",
        "agent_status": status,
        "state_change_seq": 9,
        "workspace_id": workspace,
        "tab_id": f"{workspace}:t1",
        **fields,
    }


def test_attach_moves_a_task_to_its_resumed_pane(moto: ModuleType):
    report = {"kind": "done", "text": "PR ready", "at": 100.0}
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(report=report, seen={"status": "gone"}, closed_at=50.0)
    # The closed pane's process lingers in Herdr under the task's name.
    live = {
        "w1:p1": claude_in("w1:p1", name="abc-1"),
        "w1:p7": claude_in("w1:p7", "done"),
    }
    turn_in(moto, "t9", "what next?")
    with (
        patch.object(moto, "live_agents", return_value=live),
        patch.object(moto, "herdr") as herdr,
    ):
        assert (
            moto.cmd_attach(argparse.Namespace(agent="abc-1", pane="w1:p7", hook=False))
            == 0
        )
    assert [c.args for c in herdr.call_args_list] == [
        ("agent", "rename", "w1:p1", "--clear"),
        ("agent", "rename", "w1:p7", "abc-1"),
        ("tab", "rename", "w1:t1", "claude"),
    ]
    saved = moto.read_tasks()["abc-1"]
    assert (saved["pane_id"], saved["tab_id"]) == ("w1:p7", "w1:t1")
    assert saved["seen"] == {
        "status": "done",
        "seq": 9,
        "report_at": 100.0,
        "turn": "t9",
    }
    assert "closed_at" not in saved
    assert events(moto)[-1] | {"ts": 0} == {
        "v": 1,
        "ts": 0,
        "event": "attach",
        "agent": "abc-1",
        "pane_id": "w1:p7",
        "previous": "w1:p1",
    }
    # Once resumed, the old turn and the done status are not news to the watch.
    assert moto.check({"abc-1": saved}, {"w1:p7": live["w1:p7"]}, 1000) == []


def test_attach_refuses_a_pane_without_claude_or_owned_by_another_task(
    moto: ModuleType,
):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task()
        tasks["abc-2"] = task(pane_id="w2:p1")
    live = {"w2:p1": claude_in("w2:p1"), "w3:p1": claude_in("w3:p1", agent="codex")}
    with (
        patch.object(moto, "live_agents", return_value=live),
        patch.object(moto, "herdr", side_effect=AssertionError("no rename")),
    ):
        for pane, error in (
            ("w2:p1", "belongs to abc-2"),
            ("w3:p1", "No live Claude agent"),
            ("w4:p1", "No live Claude agent"),
        ):
            args = argparse.Namespace(agent="abc-1", pane=pane, hook=False)
            with pytest.raises(moto.MotoError, match=error):
                moto.cmd_attach(args)
    assert moto.read_tasks()["abc-1"]["pane_id"] == "w1:p1"


def attach_hook(moto: ModuleType, pane_id: str | None, session: str) -> int:
    env = {"HERDR_PANE_ID": pane_id} if pane_id else {}
    stdin = json.dumps({"session_id": session, "source": "resume"})
    with (
        patch.dict("os.environ", env),
        patch("sys.stdin.read", return_value=stdin),
    ):
        return moto.cmd_attach(argparse.Namespace(agent=None, pane=None, hook=True))


def test_session_start_hook_records_the_session_and_follows_it_to_a_new_pane(
    moto: ModuleType, capsys: pytest.CaptureFixture[str]
):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task()
    with patch.object(moto, "live_agents", side_effect=AssertionError("no poll")):
        assert attach_hook(moto, "w1:p1", "s1") == 0
    assert moto.read_tasks()["abc-1"]["session"] == "s1"
    with (
        patch.object(moto, "live_agents", return_value={"w1:p7": claude_in("w1:p7")}),
        patch.object(moto, "herdr") as herdr,
    ):
        assert attach_hook(moto, "w1:p7", "s1") == 0
    herdr.assert_any_call("agent", "rename", "w1:p7", "abc-1")
    assert moto.read_tasks()["abc-1"]["pane_id"] == "w1:p7"
    assert capsys.readouterr().out == ""


def test_session_start_hook_ignores_other_sessions_and_never_fails(
    moto: ModuleType, capsys: pytest.CaptureFixture[str]
):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(session="s1")
        tasks["abc-2"] = task(pane_id="w2:p1", session="s2", snoozed=SNOOZE)
    before = moto.read_tasks()
    with patch.object(moto, "live_agents", side_effect=AssertionError("no poll")):
        assert attach_hook(moto, "w9:p1", "s3") == 0  # the driver, say
        assert attach_hook(moto, None, "s1") == 0  # outside Herdr
        assert attach_hook(moto, "w9:p1", "s2") == 0  # wake handles a snoozed task
    with patch.object(moto, "live_agents", side_effect=moto.MotoError("no Herdr")):
        assert attach_hook(moto, "w9:p1", "s1") == 0
    assert moto.read_tasks() == before
    assert capsys.readouterr().out == ""


def moto_main(moto: ModuleType, *argv: str) -> int:
    with patch("sys.argv", ["moto", *argv]):
        return moto.main()


def test_a_fork_runs_no_task_commands(
    moto: ModuleType, capsys: pytest.CaptureFixture[str]
):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(session="s1")
    before = moto.read_tasks()
    # A fork of abc-1, in a pane of its own.
    env = {"MOTO_FORK": "1", "HERDR_PANE_ID": "w1:p7", "CLAUDE_CODE_SESSION_ID": "s9"}
    with (
        patch.dict("os.environ", env),
        patch.object(moto, "herdr", side_effect=AssertionError("no Herdr")),
    ):
        for argv in (
            ["report", "done", "PR ready"],
            ["report", "done", "PR ready", "--agent", "abc-1"],
            ["report", "wrap", "all done"],
            ["tell", "abc-1", "go on"],
            ["watch"],
            ["attach", "abc-1"],
            ["drop", "abc-1"],
        ):
            assert moto_main(moto, *argv) == 1
            assert f"cannot run moto {argv[0]}" in capsys.readouterr().err
        with patch.object(moto, "live_agents", return_value={}):
            assert moto_main(moto, "list") == 0
    assert "abc-1" in capsys.readouterr().out
    assert moto.read_tasks() == before
    assert moto.read_events() == []
    assert not (moto.state_dir() / "driver.json").exists()
    assert not (moto.state_dir() / "watch.lock").exists()


def test_session_start_hook_skips_a_fork(moto: ModuleType):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(session="s1")
    before = moto.read_tasks()
    with (
        patch.dict("os.environ", {"MOTO_FORK": "1"}),
        patch.object(moto, "live_agents", side_effect=AssertionError("no poll")),
    ):
        # Claude gives a fork its own session id, but even the worker's must not
        # move the task, nor a fork in the task's own pane replace its session.
        assert attach_hook(moto, "w1:p7", "s1") == 0
        assert attach_hook(moto, "w1:p1", "s9") == 0
    assert moto.read_tasks() == before


@pytest.mark.usefixtures("claude_home")
def test_a_fork_of_a_worker_is_a_task_the_user_owns(
    moto: ModuleType, worktree: Path, capsys: pytest.CaptureFixture[str]
):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(
            session="s1", flow="grill", model="opus", effort="high", cwd=str(worktree)
        )
        tasks["abc-1-fork"] = task(pane_id="w1:p5", session="s5")
    parent = moto.read_tasks()["abc-1"]
    worker = {"HERDR_PANE_ID": "w1:p1"}
    # fork-window asks moto, from the worker's pane, which task the fork takes.
    with patch.object(moto, "live_agents", return_value={}):
        for env, named in (
            (worker, {"parent": "abc-1", "name": "abc-1-fork-2"}),
            ({"HERDR_PANE_ID": "w9:p1"}, {}),  # the driver's pane, say
        ):
            with patch.dict("os.environ", env):
                assert moto_main(moto, "fork") == 0
            out = json.loads(capsys.readouterr().out)
            assert {k: out[k] for k in named} == named
    # Then it records the task once Herdr lists the fork in its pane.
    pane = claude_in("w1:p7", cwd=str(worktree))
    record = ["fork", "--pane", "w1:p7", "--name", "abc-1-fork-2", "--session", "s9"]
    with (
        patch.dict("os.environ", worker),
        patch.object(moto, "live_agents", return_value={"w1:p7": pane}),
        patch.object(moto, "herdr"),
    ):
        assert moto_main(moto, *record) == 0
        assert moto_main(moto, *record) == 1  # the pane already has its task
    tasks = moto.read_tasks()
    fork = tasks["abc-1-fork-2"]
    assert len(tasks) == 3
    assert tasks["abc-1"] == parent
    assert "parent" not in fork
    assert {
        k: fork.get(k) for k in ("pane_id", "session", "owner", "requested_by")
    } == {
        "pane_id": "w1:p7",
        "session": "s9",
        "owner": "user",
        "requested_by": "abc-1",
    }
    assert (fork["flow"], fork["model"], fork["effort"]) == ("grill", "opus", "high")
    assert (fork["cwd"], fork["adopted"]) == (str(worktree), True)
    # The fork runs task commands, and its report reaches the driver.
    here = {"HERDR_PANE_ID": "w1:p7", "CLAUDE_CODE_SESSION_ID": "s9"}
    with patch.dict("os.environ", here):
        assert moto_main(moto, "report", "--to-driver", "done", "Grill over.") == 0
    now = moto.time.time()
    news = moto.check(moto.read_tasks(), live("done", 10, "w1:p7"), now)
    assert "abc-1-fork-2 done (passed on): Grill over." in news


def test_transcript_is_the_recorded_session_not_a_fork_with_its_name(
    moto: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(moto, "CLAUDE_HOME", tmp_path / "claude")
    worker = task(title="ABC-1 fix")
    directory = moto.session_dir(worker["cwd"])
    session_file(directory, "s1", "ABC-1 fix", mtime=100)
    # A fork copies the worker's name into the same folder, and is newer.
    session_file(directory, "fork", "ABC-1 fix", mtime=200)
    assert moto.transcript(worker, None) == directory / "fork.jsonl"
    assert moto.transcript(worker | {"session": "s1"}, None) == directory / "s1.jsonl"
    # A recorded session with no transcript falls back to the name.
    assert moto.transcript(worker | {"session": "s0"}, None) == directory / "fork.jsonl"


def test_unpushed_branch_without_a_worktree_blocks_removal(
    moto: ModuleType, pushed_clone: Path
):
    git(pushed_clone, "branch", "parked")
    assert moto.unsaved_work(str(pushed_clone), "parked") is None
    git(pushed_clone, "switch", "-q", "parked")
    git(
        pushed_clone,
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "two",
    )
    git(pushed_clone, "switch", "-q", "-")
    real_run = moto.run

    def run(args: list[str], **kwargs: Any) -> str:
        if args[0] == "gh":
            raise moto.MotoError("no PR")
        return real_run(args, **kwargs)

    with patch.object(moto, "run", run):
        assert (
            moto.unsaved_work(str(pushed_clone), "parked")
            == "1 commit is on no remote and in no merged PR"
        )


def events(moto: ModuleType) -> list[dict[str, Any]]:
    path = moto.state_dir() / "events.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_first_write_snapshots_the_existing_tasks(moto: ModuleType):
    path = moto.state_dir() / "tasks.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"tasks": {"abc-1": task()}}))
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"]["pr"] = "https://x/pull/1"
        moto.record("pr", "abc-1")
    first, pr = events(moto)
    assert (first["v"], first["event"], first["agent"]) == (1, "snapshot", "abc-1")
    assert first["task"]["pr"] is None
    assert pr["event"] == "pr"
    with moto.tasks_for_update():
        moto.record("tell", "abc-1")
    assert [e["event"] for e in events(moto)] == ["snapshot", "pr", "tell"]


def test_failed_update_logs_nothing(moto: ModuleType):
    with pytest.raises(moto.MotoError):
        with moto.tasks_for_update():
            moto.record("tell", "abc-1")
            raise moto.MotoError("boom")
    with moto.tasks_for_update():
        pass
    assert not (moto.state_dir() / "events.jsonl").exists()


def test_report_logs_its_text_and_a_new_pr_once(moto: ModuleType):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task()
    args = argparse.Namespace(
        kind="done",
        text=["PR", "https://github.com/o/r/pull/7"],
        agent="abc-1",
        to_driver=False,
    )
    assert moto.cmd_report(args) == 0
    assert moto.cmd_report(args) == 0
    logged = [(e["event"], e.get("text") or e.get("pr")) for e in events(moto)]
    assert logged[1:] == [
        ("report", "PR https://github.com/o/r/pull/7"),
        ("pr", "https://github.com/o/r/pull/7"),
        ("report", "PR https://github.com/o/r/pull/7"),
    ]


def test_settle_replaces_a_question_without_news(moto: ModuleType):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(
            report={"kind": "question", "text": "which?", "at": 1},
            seen={"status": "done", "seq": 1, "report_at": 1},
        )
    args = argparse.Namespace(agent="abc-1", text=["Jonas", "picked", "main"])
    assert moto.cmd_settle(args) == 0
    report = moto.read_tasks()["abc-1"]["report"]
    assert (report["kind"], report["text"]) == ("done", "Jonas picked main")
    with patch.object(moto, "live_agents", return_value=live("done", 1)):
        assert moto.watch()["lines"] == []


def absorbed(moto: ModuleType) -> list[str]:
    return [e["reason"] for e in moto.pending_events if e["event"] == "absorb"]


def test_turn_answering_the_driver_without_a_report_wakes(moto: ModuleType):
    tasks = {"abc-1": task(told=50.0)}
    turn_in(moto, "t1", "[driver] fix it")
    assert moto.check(tasks, live("done", 2), 0) == [
        "abc-1: stalled, its turn ended without a report"
    ]


def test_herdr_announcing_a_handled_turn_again_is_absorbed(moto: ModuleType):
    tasks = {"abc-1": task()}
    turn_in(moto, "t1", "[driver] fix it")
    assert moto.check(tasks, live("done", 2), 0) == [
        "abc-1: stalled, its turn ended without a report"
    ]
    # Reading the pane bumped Herdr's state, but the transcript has no new turn.
    assert moto.check(tasks, live("done", 3), 100) == []
    assert moto.check(tasks, live("done", 3), 100 + moto.TURN_SETTLE_SECONDS) == []
    assert absorbed(moto) == ["Herdr announced a turn the watch already handled"]
    turn_in(moto, "t2", "[driver] fix it")
    assert moto.check(tasks, live("done", 4), 200) == [
        "abc-1: stalled, its turn ended without a report"
    ]


def test_turn_end_after_a_report_to_the_driver_is_absorbed(moto: ModuleType):
    report = {"kind": "question", "text": "Which base?", "at": 100.0}
    tasks = {"abc-1": task(report=report, told=50.0)}
    turn_in(moto, "t1", "[driver] fix it")
    settled = 100 + moto.REPORT_SETTLE_SECONDS
    assert moto.check(tasks, live("working", 1), settled) == [
        "abc-1 question: Which base?"
    ]
    assert moto.check(tasks, live("done", 2), settled + 5) == []
    assert absorbed(moto) == ["it reported since the driver last wrote to it"]


def test_background_work_defers_the_turn_end_until_it_stops(moto: ModuleType):
    tasks = {"abc-1": task(told=0.0)}
    turn_in(moto, "t1", "[driver] fix it")
    footer_says(moto, "1 shell")
    assert moto.check(tasks, live("done", 2), 0) == []
    assert moto.check(tasks, live("done", 2), 60) == []
    assert absorbed(moto) == ["1 shell still running"]
    footer_says(moto, None)
    # The next turn may be about to start, so the watch waits a moment.
    assert moto.check(tasks, live("done", 2), 61) == []
    late = 60 + moto.TURN_SETTLE_SECONDS
    assert moto.check(tasks, live("done", 2), late) == [
        "abc-1: stalled, its turn ended without a report"
    ]


def test_new_turn_after_background_work_is_judged_afresh(moto: ModuleType):
    tasks = {"abc-1": task(told=0.0)}
    turn_in(moto, "t1", "[driver] fix it")
    footer_says(moto, "1 shell")
    assert moto.check(tasks, live("done", 2), 0) == []
    assert moto.check(tasks, live("working", 3), 90) == []
    footer_says(moto, None)
    turn_in(moto, "t2", "[driver] fix it")
    assert moto.check(tasks, live("done", 4), 95) == [
        "abc-1: stalled, its turn ended without a report"
    ]


def test_long_background_work_never_counts_as_a_stall(moto: ModuleType):
    tasks = {"abc-1": task(told=0.0)}
    footer_says(moto, "1 shell")
    assert moto.check(tasks, live("done", 2), 0) == []
    assert moto.check(tasks, live("done", 2), 24 * 3600) == []


def screen_shows(screen: str) -> Any:
    def run(*_args: Any, **_kwargs: Any) -> str:
        return screen

    return run


def test_footer_counts_background_work(monkeypatch: pytest.MonkeyPatch):
    real = load_moto()
    footer = (
        "\n  Opus │ main\n  ⏵⏵ auto mode on · 1 shell · 2 monitors · ← for agents\n"
    )
    monkeypatch.setattr(real, "run", screen_shows(footer))
    assert real.background_work("w1:p1") == "1 shell and 2 monitors"
    monkeypatch.setattr(real, "run", screen_shows("  ⏵⏵ auto mode on · ← for agents"))
    assert real.background_work("w1:p1") is None


def test_transcript_gives_the_last_reply_and_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    real = load_moto()
    monkeypatch.setattr(real, "CLAUDE_HOME", tmp_path / "claude")
    directory = real.session_dir("/code/widgets-ABC-1-fix")
    directory.mkdir(parents=True)
    entries = [
        {"type": "custom-title", "customTitle": "ABC-1 fix"},
        {"type": "user", "promptSource": "typed", "message": {"content": "hi"}},
        {
            "type": "user",
            "promptSource": "typed",
            "message": {"content": '\n<pasted_content id="1a">\n[driver] fix it'},
        },
        {"type": "assistant", "uuid": "a1"},
        {
            "type": "user",
            "promptSource": "system",
            "message": {"content": "<task-notification>"},
        },
        {"type": "assistant", "uuid": "a2"},
        {"type": "assistant", "uuid": "side", "isSidechain": True},
        {"type": "system", "subtype": "away_summary", "uuid": "s1"},
    ]
    (directory / "s.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries))
    assert real.last_turn(task(title="ABC-1 fix"), None) == ("a2", "[driver] fix it")
    assert real.last_turn(task(title="other"), None) == (None, None)


def test_task_a_worker_started_is_left_to_that_worker(moto: ModuleType):
    details = {
        "agent": "abc-2",
        "repo": "/code/widgets",
        "cwd": "/code/widgets",
        "pane_id": "w2:p1",
        "tab_id": "w2:t1",
        "workspace_id": "w2",
    }
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task()
    args = argparse.Namespace(
        repo="widgets", worktree=None, base=None, name=None, title="t", resume=None
    )
    with (
        patch.dict("os.environ", {"HERDR_PANE_ID": "w1:p1"}),
        patch("sys.stdin.read", return_value="Test it."),
        patch.object(moto, "run", return_value=json.dumps(details)) as run,
    ):
        assert moto.cmd_spawn(args) == 0
    assert run.call_args.kwargs["stdin"].startswith("[abc-1] Test it.")
    tasks = moto.read_tasks()
    assert tasks["abc-2"]["parent"] == "abc-1"
    assert moto.check({"abc-2": tasks["abc-2"]}, {}, 0) == []


@pytest.mark.parametrize(
    ("config", "flow", "user"),
    [
        (None, "grill", False),
        (None, None, True),
        ('[moto]\ndriver_flows = ["ship"]\n', "ship", False),
        ('[moto]\ndriver_flows = ["ship"]\n', "grill", True),
    ],
)
def test_the_driver_owns_a_task_it_launches_only_with_a_listed_flow(
    moto: ModuleType, tmp_path: Path, config: str | None, flow: str | None, user: bool
):
    if config:
        (tmp_path / "no-work-config.toml").write_text(config)
    details = {
        "agent": "abc-2",
        "repo": "/code/widgets",
        "cwd": "/code/widgets",
        "pane_id": "w2:p1",
        "tab_id": "w2:t1",
        "workspace_id": "w2",
    }
    args = argparse.Namespace(
        repo="widgets",
        worktree=None,
        base=None,
        name=None,
        title="t",
        resume=None,
        flow=flow,
    )
    with (
        patch("sys.stdin.read", return_value="Build it."),
        patch.object(moto, "run", return_value=json.dumps(details)),
    ):
        assert moto.cmd_spawn(args) == 0
    assert (moto.read_tasks()["abc-2"].get("owner") == "user") is user


def test_a_worker_hands_a_task_to_the_driver(moto: ModuleType):
    details = {
        "agent": "abc-2",
        "repo": "/code/widgets",
        "cwd": "/code/widgets",
        "pane_id": "w2:p1",
        "tab_id": "w2:t1",
        "workspace_id": "w2",
    }
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task()
    args = argparse.Namespace(
        repo="widgets",
        worktree=None,
        base=None,
        name=None,
        title="t",
        resume=None,
        to_driver=True,
        flow="ship",
    )
    with (
        patch.dict("os.environ", {"HERDR_PANE_ID": "w1:p1"}),
        patch("sys.stdin.read", return_value="Build it."),
        patch.object(moto, "run", return_value=json.dumps(details)) as run,
    ):
        assert moto.cmd_spawn(args) == 0
    assert run.call_args.kwargs["stdin"].startswith("[driver] Flow: ship.")
    tasks = moto.read_tasks()
    assert "parent" not in tasks["abc-2"]
    assert tasks["abc-2"]["requested_by"] == "abc-1"
    assert not moto.unwatched(tasks["abc-2"])
    spawned = [e for e in events(moto) if e["event"] == "spawn"]
    assert spawned[-1]["requested_by"] == "abc-1"
    with patch.dict("os.environ", {"HERDR_PANE_ID": "w1:p1"}):
        with pytest.raises(moto.MotoError, match="use moto report"):
            moto.message_sender(tasks, "abc-2", "hi")


def report(moto: ModuleType, agent: str, kind: str, text: str) -> None:
    moto.cmd_report(
        argparse.Namespace(kind=kind, text=[text], agent=agent, to_driver=False)
    )


def skill(folder: Path, name: str) -> Path:
    (folder / name).mkdir(parents=True)
    (folder / name / "SKILL.md").write_text(f"---\nname: {name}\n---\n")
    return folder / name


def test_link_prefers_the_work_skill_and_leaves_other_links_alone(
    moto: ModuleType,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
):
    core, home, claude = tmp_path / "core", tmp_path / "moto", tmp_path / "claude"
    setattr(moto, "CORE_SKILLS", core)
    setattr(moto, "MOTO_HOME", home)
    setattr(moto, "CLAUDE_HOME", claude)
    skill(core, "moto-wrap")
    skill(core, "moto-brief")
    work = skill(home / "skills", "moto-brief")
    skill(home / "skills", "babysit")
    links = claude / "skills"
    links.mkdir(parents=True)
    (links / "moto-gone").symlink_to(core / "moto-gone")
    (links / "moto-store").symlink_to("/nix/store/abc-home-manager-files/moto-store")
    (links / "moto-mine").symlink_to(tmp_path)
    (links / "other-gone").symlink_to(tmp_path / "other-gone")
    assert moto.cmd_link(argparse.Namespace()) == 0
    out = capsys.readouterr().out
    assert (links / "moto-wrap").readlink() == (core / "moto-wrap").resolve()
    assert (links / "moto-brief").readlink() == work.resolve()
    assert "Removed moto-gone" in out
    assert not (links / "moto-gone").is_symlink()
    assert (links / "moto-store").is_symlink() and (links / "moto-mine").is_symlink()
    assert (links / "babysit").readlink() == (home / "skills/babysit").resolve()
    assert (links / "other-gone").is_symlink()
    assert moto.cmd_link(argparse.Namespace()) == 0
    # The work copy goes, so the generic one takes its place.
    (work / "SKILL.md").unlink()
    work.rmdir()
    assert moto.cmd_link(argparse.Namespace()) == 0
    assert (links / "moto-brief").readlink() == (core / "moto-brief").resolve()
    # A skipped skill loses the link moto made, and the others keep theirs.
    monkeypatch.setenv("MOTO_SKIP_SKILLS", "moto-wrap babysit")
    assert moto.cmd_link(argparse.Namespace()) == 0
    assert not (links / "moto-wrap").is_symlink()
    assert not (links / "babysit").is_symlink()
    assert (links / "moto-brief").is_symlink()


def test_link_refuses_to_replace_what_it_did_not_make(
    moto: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    setattr(moto, "CORE_SKILLS", tmp_path / "core")
    setattr(moto, "MOTO_HOME", tmp_path / "moto")
    setattr(moto, "CLAUDE_HOME", tmp_path / "claude")
    skill(tmp_path / "core", "moto-wrap")
    (tmp_path / "claude/skills/moto-wrap").mkdir(parents=True)
    assert moto.cmd_link(argparse.Namespace()) == 1
    assert "skipped" in capsys.readouterr().err
    assert not (tmp_path / "claude/skills/moto-wrap").is_symlink()


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat()


def typed(at: float, text: str | list[dict[str, str]], **fields: Any) -> dict[str, Any]:
    message = {"content": text}
    return (
        {"type": "user", "promptSource": "typed", "timestamp": iso(at)}
        | {"message": message}
        | fields
    )


def test_user_turns_skip_tagged_prompts_and_those_before_the_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    real = load_moto()
    monkeypatch.setattr(real, "CLAUDE_HOME", tmp_path / "claude")
    directory = real.session_dir("/code/widgets-ABC-1-fix")
    directory.mkdir(parents=True)
    entries = [
        {"type": "custom-title", "customTitle": "ABC-1 fix"},
        typed(100, "before the report"),
        typed(300, "[driver] carry on"),
        typed(400, '<pasted_content id="1">\n[abc-0] from my parent'),
        typed(500, "rebase it"),
        typed(600, "a subagent's prompt", isSidechain=True),
        {"type": "user", "promptSource": "system", "timestamp": iso(700)},
        typed(800, [{"type": "text", "text": "push it"}]),
    ]
    (directory / "s.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries))
    child = task(title="ABC-1 fix", parent="abc-0")
    assert real.user_turns(child, None, 200) == [500, 800]
    snoozed = task(snoozed={"session": "s", "cwd": "/code/widgets-ABC-1-fix"})
    assert real.user_turns(snoozed, None, 200) == [400, 500, 800]
    assert real.user_turns(task(title="other"), None, 200) == []


def test_user_prompt_skips_what_the_driver_the_parent_and_moto_typed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    real = load_moto()
    monkeypatch.setattr(real, "CLAUDE_HOME", tmp_path / "claude")
    directory = real.session_dir("/code/widgets-ABC-1-fix")
    directory.mkdir(parents=True)
    entries = [
        {"type": "custom-title", "customTitle": "ABC-1 fix"},
        typed(100, "rebase it", uuid="mine"),
        typed(200, "[driver] carry on", uuid="d"),
        typed(300, '<pasted_content id="1">\n[abc-0] from my parent', uuid="p"),
        typed(400, "[abc-2 done] PR ready", uuid="c"),
        typed(500, "/takeoff handoff.md", uuid="t"),
        typed(600, "/compact", uuid="k"),
        typed(700, "a subagent's prompt", uuid="s", isSidechain=True),
    ]
    (directory / "s.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries))
    child = task(title="ABC-1 fix", parent="abc-0")
    assert real.user_prompt_at(child, None) == 100
    with pytest.raises(real.MotoError):
        real.user_prompt_at(task(title="other"), None)


def queue_op(at: float, operation: str, text: str | None = None) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "type": "queue-operation",
        "operation": operation,
        "timestamp": iso(at),
    }
    if text is not None:
        entry["content"] = text
    return entry


def test_user_prompt_counts_a_message_queued_mid_turn_unless_withdrawn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    real = load_moto()
    monkeypatch.setattr(real, "CLAUDE_HOME", tmp_path / "claude")
    directory = real.session_dir("/code/widgets-ABC-1-fix")
    directory.mkdir(parents=True)
    path = directory / "s.jsonl"
    child = task(title="ABC-1 fix", parent="abc-0")

    def write(*entries: dict[str, Any]) -> None:
        body = [{"type": "custom-title", "customTitle": "ABC-1 fix"}, *entries]
        path.write_text("".join(json.dumps(e) + "\n" for e in body))

    brief = typed(100, "[driver] the brief")
    # Mid-turn typing is a queue-operation enqueue, then a remove, never a prompt.
    write(
        brief,
        queue_op(200, "enqueue", "verify flow"),
        queue_op(202, "remove", "verify flow"),
    )
    assert real.user_prompt_at(child, None) == 200
    assert real.user_turns(child, None, 150) == [200]
    # What moto, the driver, the parent and Claude queue is not the user's.
    write(
        brief,
        queue_op(200, "enqueue", '<pasted_content id="1">\n[driver] carry on'),
        queue_op(210, "enqueue", "[abc-0] from my parent"),
        queue_op(220, "enqueue", "[abc-2 done] PR ready"),
        queue_op(230, "enqueue", "<task-notification>\n<task-id>x"),
        queue_op(240, "enqueue", "/compact"),
        queue_op(250, "enqueue"),
        queue_op(260, "dequeue"),
    )
    assert real.user_prompt_at(child, None) is None
    assert real.user_turns(child, None, 150) == [240]
    # A message the user pulled back into the input box is withdrawn, and
    # counts again only when they send it.
    write(
        brief,
        queue_op(200, "enqueue", "first"),
        queue_op(210, "enqueue", "second"),
        queue_op(215, "popAll", "first"),
        queue_op(215, "popAll", "second"),
    )
    assert real.user_prompt_at(child, None) is None
    write(
        brief,
        queue_op(200, "enqueue", "first"),
        queue_op(215, "popAll", "first"),
        queue_op(220, "enqueue", "first"),
    )
    assert real.user_prompt_at(child, None) == 220


def test_the_user_keeps_a_task_for_good(moto: ModuleType):
    tasks = {"abc-1": task(told=0.0)}
    user_typed(moto, 100.0)
    assert moto.check(tasks, live("working", 1), 101) == []
    assert tasks["abc-1"]["owner"] == "user"
    # No time limit: turn ends and reports stay the user's.
    assert moto.check(tasks, live("done", 2), 200) == []
    assert moto.check(tasks, live("done", 2), 10 * 24 * 3600) == []


@pytest.mark.parametrize("kind", ["question", "blocked"])
def test_the_first_user_prompt_settles_an_open_question_or_blocked_report(
    moto: ModuleType, kind: str
):
    report = {"kind": kind, "text": "Which base?", "at": 10.0}
    tasks = {
        "abc-1": task(report=report, seen={"status": "working", "report_at": 10.0})
    }
    user_typed(moto, 100.0)
    assert moto.check(tasks, live("working", 1), 101) == []
    settled = tasks["abc-1"]["report"]
    assert (settled["kind"], settled["text"]) == (
        "done",
        "the user answers in the pane",
    )
    assert tasks["abc-1"]["seen"]["report_at"] == settled["at"]
    assert [e["event"] for e in moto.pending_events] == ["taken", "settle"]


def test_the_first_user_prompt_leaves_other_reports_alone(moto: ModuleType):
    for report in (None, {"kind": "done", "text": "Ship it", "at": 10.0}):
        tasks = {
            "abc-1": task(report=report, seen={"status": "working", "report_at": 10.0})
        }
        user_typed(moto, 100.0)
        moto.check(tasks, live("working", 1), 101)
        assert tasks["abc-1"]["report"] == report
        assert "settle" not in [e["event"] for e in moto.pending_events]


def test_user_typing_hands_the_driver_the_report_it_had_not_seen(
    moto: ModuleType,
):
    report = {"kind": "done", "text": "PR ready", "at": 10.0}
    tasks = {"abc-1": task(report=report)}
    user_typed(moto, 20.0)
    assert moto.check(tasks, live("done", 2), 50) == ["abc-1 done: PR ready"]
    assert moto.check(tasks, live("done", 2), 51) == []


def test_old_typing_handoffs_and_unreadable_transcripts_never_take_a_task(
    moto: ModuleType,
):
    user_typed(moto, 100.0)
    old = {"abc-1": task(started=100.0)}
    assert moto.check(old, live("working", 1), 101) == []
    handoff = {"abc-1": task(handoff={"at": 100.0})}
    assert moto.check(handoff, live("working", 1), 101) == []
    assert not moto.user_owns(task(snoozed=SNOOZE), None)

    def unreadable(_task: Any, _agent: Any) -> float | None:
        raise moto.MotoError("no transcript")

    setattr(moto, "user_prompt_at", unreadable)
    fresh = {"abc-1": task()}
    assert moto.check(fresh, live("working", 1), 101) == []
    assert "owner" not in fresh["abc-1"]


def test_drop_held_clears_old_marks_and_flags_once(moto: ModuleType):
    marks: list[tuple[str, ...]] = []
    marks_to(moto, marks)
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(held=True)
        tasks["abc-2"] = task(pane_id="w2:p1", agent="abc-2", held=False)
        tasks["abc-3"] = task(pane_id="w3:p1", agent="abc-3", held=True, snoozed=SNOOZE)
        tasks["abc-4"] = task(pane_id="w4:p1", agent="abc-4")
        moto.drop_held(tasks)
        moto.drop_held(tasks)
    assert not any("held" in t for t in moto.read_tasks().values())
    clear = ("--source", "moto", "--clear-token", "held", "--clear-state-labels")
    assert marks == [
        ("pane", "report-metadata", "w1:p1", *clear),
        ("pane", "report-metadata", "w2:p1", *clear),
    ]


def commit(cwd: Path, message: str, at: int, email: str = "t@t") -> None:
    dated = {"GIT_AUTHOR_DATE": f"@{at}", "GIT_COMMITTER_DATE": f"@{at}"}
    subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.name=t", "-c", f"user.email={email}"]
        + ["commit", "-q", "--allow-empty", "-m", message],
        check=True,
        capture_output=True,
        env=os.environ | dated,
    )


def test_commits_since_counts_the_user_s_own_on_the_branch(
    moto: ModuleType, pushed_clone: Path
):
    git(pushed_clone, "config", "user.email", "t@t")
    git(pushed_clone, "checkout", "-q", "-b", "ABC-1-fix")
    # Git reads a number of nine digits or more as a Unix time.
    commit(pushed_clone, "before", 1_700_001_000)
    commit(pushed_clone, "mine", 1_700_003_000)
    commit(pushed_clone, "from main", 1_700_003_500, email="other@t")
    commit(pushed_clone, "mine again", 1_700_004_000)
    here = task(cwd=str(pushed_clone), repo=str(pushed_clone))
    assert moto.commits_since(here, 1_700_002_000) == 2
    git(pushed_clone, "checkout", "-q", "-")
    gone = task(
        cwd=str(pushed_clone / "gone"),
        repo=str(pushed_clone),
        snoozed={"branch": "ABC-1-fix"},
    )
    assert moto.commits_since(gone, 1_700_002_000) == 2
    assert moto.commits_since(task(), 1_700_002_000) is None
    # A commit in the second of the report came before it.
    assert moto.commits_since(gone, 1_700_003_999.5) == 1
    assert moto.commits_since(gone, 1_700_004_000.5) == 0


def list_output(
    moto: ModuleType,
    capsys: pytest.CaptureFixture[str],
    now: float,
    turns: list[float],
    commits: int | None,
    pr_at: float,
) -> str:
    capsys.readouterr()
    with (
        patch.object(moto, "live_agents", return_value=live("idle", 1)),
        patch.object(moto.time, "time", return_value=now),
        patch.object(moto, "user_turns", return_value=turns),
        patch.object(moto, "commits_since", return_value=commits),
        patch.object(moto, "pr_updated", return_value=pr_at),
    ):
        assert moto.cmd_list(argparse.Namespace(json=False)) == 0
    return capsys.readouterr().out


def test_list_shows_a_task_the_user_owns_and_what_happened_since_its_report(
    moto: ModuleType, capsys: pytest.CaptureFixture[str]
):
    report = {"kind": "done", "text": "Fixed.", "at": 1000.0}
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(
            report=report, pr="https://x/pull/1", owner="user", owned_since=7000.0
        )
        tasks["abc-2"] = task(agent="abc-2", pane_id="w2:p1", report=report)
    out = list_output(moto, capsys, 7300, [2000.0, 7000.0], 3, 6000.0)
    owned, watched = out.split("abc-2")
    assert "· idle · owned by the user for 5m\n" in owned
    assert (
        "  done (1h ago): Fixed.\n  since the report: 2 turns with the user, last 5m"
        + " ago · 3 commits · PR updated 21m ago\n"
    ) in owned
    assert "since the" not in watched and "owned by" not in watched


def test_list_adds_nothing_when_nothing_happened_since_the_report(
    moto: ModuleType, capsys: pytest.CaptureFixture[str]
):
    report = {"kind": "done", "text": "Fixed.", "at": 1000.0}
    user_typed(moto, 7000.0)
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(report=report, pr="https://x/pull/1")
    # The PR changed before the report.
    assert "since the" not in list_output(moto, capsys, 7300, [], None, 900.0)


def test_task_without_a_report_counts_from_its_start(moto: ModuleType):
    started = task(started=500.0)
    with (
        patch.object(moto, "user_turns", return_value=[]) as turns,
        patch.object(moto, "commits_since", return_value=1),
    ):
        info = moto.since_report(started, None, None)
    turns.assert_called_once_with(started, None, 500.0)
    assert moto.activity_line(info, 600.0) == "since the start: 1 commit"
    assert moto.since_report(task(), None, None) is None


# Scheduled jobs: schedules, gates and how a due job reaches the driver.


@pytest.fixture
def jobs_home(moto: ModuleType, tmp_path: Path) -> Path:
    home = tmp_path / "moto-home"
    (home / "jobs").mkdir(parents=True)
    setattr(moto, "MOTO_HOME", home)
    return home / "jobs"


def write_job(jobs_home: Path, name: str, body: str) -> None:
    (jobs_home / f"{name}.toml").write_text(body)


MONDAY_NOON = datetime(2026, 10, 5, 12, 0).timestamp()
# Before the 09:00 slot most jobs here use; a job's first tick only notes it.
MONDAY_MORNING = datetime(2026, 10, 5, 8, 0).timestamp()


def test_weekday_ranges_wrap(moto: ModuleType):
    assert moto.parse_days(["mon-fri"]) == {0, 1, 2, 3, 4}
    assert moto.parse_days(["sat,sun"]) == {5, 6}
    # A range reads forwards, so fri-mon is the weekend and its edges.
    assert moto.parse_days(["fri-mon"]) == {4, 5, 6, 0}
    assert moto.parse_days(None) == set(range(7))
    with pytest.raises(ValueError):
        moto.parse_days(["funday"])


def test_times_are_rejected_not_guessed(moto: ModuleType):
    assert moto.parse_times(["09:00", "14:30"]) == [(9, 0), (14, 30)]
    for bad in (["25:00"], ["9"], [], "09:00"):
        with pytest.raises(ValueError):
            moto.parse_times(bad)


def test_occurrence_skips_days_the_job_does_not_run(moto: ModuleType):
    job = {"at": ["09:00", "14:00"], "days": ["mon-fri"]}
    assert (
        moto.occurrence(job, MONDAY_NOON, ahead=False)
        == datetime(2026, 10, 5, 9, 0).timestamp()
    )
    assert (
        moto.occurrence(job, MONDAY_NOON, ahead=True)
        == datetime(2026, 10, 5, 14, 0).timestamp()
    )
    saturday = datetime(2026, 10, 10, 12, 0).timestamp()
    # Friday's last run behind it, Monday's first ahead of it.
    assert (
        moto.occurrence(job, saturday, ahead=False)
        == datetime(2026, 10, 9, 14, 0).timestamp()
    )
    assert (
        moto.occurrence(job, saturday, ahead=True)
        == datetime(2026, 10, 12, 9, 0).timestamp()
    )


def test_a_job_runs_once_per_occurrence(moto: ModuleType):
    job = {"at": ["09:00"], "days": ["mon-fri"]}
    nine = datetime(2026, 10, 5, 9, 0).timestamp()
    assert moto.due(job, {}, MONDAY_NOON) == (nine, None)
    assert moto.due(job, {"ran_at": nine}, MONDAY_NOON) == (None, None)


def test_a_new_job_waits_for_its_next_slot(moto: ModuleType, jobs_home: Path):
    write_job(
        jobs_home,
        "queue",
        'at = ["09:00", "14:00"]\ngate = "echo now"\ndeliver = "driver"\nbrief = "Look."\n',
    )
    # Added after 09:00, it skips that slot rather than firing at once.
    assert moto.tick(MONDAY_NOON) == []
    assert moto.tick(MONDAY_NOON + 60) == []
    two = datetime(2026, 10, 5, 14, 0).timestamp()
    assert moto.tick(two) == ["queue: left a note for the driver"]


def test_stale_after_records_a_missed_run_instead(moto: ModuleType):
    job = {"at": ["09:00"], "days": ["mon-fri"], "stale_after": 60}
    when, missed = moto.due(job, {}, MONDAY_NOON)
    assert when and missed and "missed by" in missed
    # Without the window the same occurrence simply runs late.
    assert (
        moto.due({k: v for k, v in job.items() if k != "stale_after"}, {}, MONDAY_NOON)[
            1
        ]
        is None
    )


def test_gate_verdicts_follow_the_exit_code(moto: ModuleType):
    assert moto.run_gate({"gate": "echo two waiting"}) == ("run", "two waiting")
    assert moto.run_gate({"gate": "exit 75"}) == ("skip", "")
    verdict, detail = moto.run_gate({"gate": "echo boom >&2; exit 3"})
    assert verdict == "broken" and "exited 3" in detail and "boom" in detail
    # No gate at all means the job always runs.
    assert moto.run_gate({}) == ("run", "")


def test_a_quiet_gate_spends_nothing(moto: ModuleType, jobs_home: Path):
    write_job(
        jobs_home,
        "quiet",
        'at = ["09:00"]\ngate = "exit 75"\ndeliver = "driver"\nbrief = "Look."\n',
    )
    moto.tick(MONDAY_MORNING)
    assert moto.tick(MONDAY_NOON) == ["quiet: nothing to do"]
    assert not moto.pending_notes()


def test_a_busy_gate_leaves_the_driver_a_note(moto: ModuleType, jobs_home: Path):
    write_job(
        jobs_home,
        "queue",
        'at = ["09:00"]\ngate = "echo widgets#7"\ndeliver = "driver"\nbrief = "Look."\n',
    )
    moto.tick(MONDAY_MORNING)
    assert moto.tick(MONDAY_NOON) == ["queue: left a note for the driver"]
    ((name, note),) = moto.pending_notes()
    assert name == "queue"
    assert note["text"].startswith(moto.JOB_TAG)
    assert "widgets#7" in note["text"] and "Look." in note["text"]


def test_a_newer_run_replaces_an_unread_note(moto: ModuleType, jobs_home: Path):
    write_job(
        jobs_home,
        "queue",
        'at = ["09:00", "14:00"]\ngate = "echo now"\ndeliver = "driver"\nbrief = "Look."\n',
    )
    moto.tick(MONDAY_MORNING)
    moto.tick(MONDAY_NOON)
    moto.tick(datetime(2026, 10, 5, 14, 30).timestamp())
    assert len(moto.pending_notes()) == 1


def test_a_broken_gate_never_spawns_a_worker(moto: ModuleType, jobs_home: Path):
    write_job(
        jobs_home,
        "hunt",
        """
at = ["09:00"]
gate = "exit 3"
deliver = "worker"
repo = "widgets"
title = "bug hunt"
brief = "Hunt."
""",
    )
    spawned: list[Any] = []

    def never(*args: Any) -> dict[str, Any]:
        spawned.append(args)
        return {}

    setattr(moto, "start_worker", never)
    moto.tick(MONDAY_MORNING)
    assert moto.tick(MONDAY_NOON) == ["hunt: broken gate, left a note for the driver"]
    assert not spawned
    ((_, note),) = moto.pending_notes()
    assert "check failed" in note["text"]


def test_a_broken_job_file_does_not_silence_the_others(
    moto: ModuleType, jobs_home: Path
):
    write_job(jobs_home, "bad", 'at = ["25:00"]\ndeliver = "driver"\nbrief = "x"\n')
    write_job(
        jobs_home,
        "good",
        'at = ["09:00"]\ngate = "exit 75"\ndeliver = "driver"\nbrief = "Look."\n',
    )
    moto.tick(MONDAY_MORNING)
    lines = moto.tick(MONDAY_NOON)
    assert any("bad.toml" in line for line in lines)
    assert "good: nothing to do" in lines


def test_a_job_without_a_brief_follows_its_markdown_file(
    moto: ModuleType, jobs_home: Path
):
    write_job(
        jobs_home,
        "queue",
        'at = ["09:00"]\ngate = "echo widgets#7"\ndeliver = "driver"\n',
    )
    (jobs_home / "queue.md").write_text("Nag about the queue.\n")
    jobs, problems = moto.load_jobs()
    assert not problems
    assert jobs["queue"]["brief"] == "Follow jobs/queue.md."
    assert moto.job_rows(MONDAY_NOON)[0]["brief"] == "queue.md"
    moto.tick(MONDAY_MORNING)
    moto.tick(MONDAY_NOON)
    ((_, note),) = moto.pending_notes()
    # The gate output still follows the brief.
    assert (
        "Follow jobs/queue.md.\n\nWhat the job's check found:\n\nwidgets#7"
        in note["text"]
    )


def test_an_explicit_brief_beats_the_markdown_file(moto: ModuleType, jobs_home: Path):
    write_job(
        jobs_home, "queue", 'at = ["09:00"]\ndeliver = "driver"\nbrief = "Look."\n'
    )
    (jobs_home / "queue.md").write_text("Nag about the queue.\n")
    jobs, _ = moto.load_jobs()
    assert jobs["queue"]["brief"] == "Look."
    assert moto.job_rows(MONDAY_NOON)[0]["brief"] == "inline"


def test_a_job_with_neither_brief_nor_markdown_is_unusable(
    moto: ModuleType, jobs_home: Path
):
    write_job(jobs_home, "queue", 'at = ["09:00"]\ndeliver = "driver"\n')
    jobs, problems = moto.load_jobs()
    assert not jobs
    assert problems == [
        "queue.toml: no brief, and no .md file of the same name beside it"
    ]


def test_unknown_fields_are_rejected(moto: ModuleType):
    job = {"at": ["09:00"], "deliver": "driver", "brief": "x", "evry": 5}
    assert "evry" in (moto.job_problem(job) or "")


def test_watch_skips_snoozed_tasks(moto: ModuleType):
    with moto.tasks_for_update() as tasks:
        tasks["abc-2"] = task(pane_id="w1:p2", snoozed=SNOOZE)
    with patch.object(moto, "live_agents", side_effect=AssertionError("no poll")):
        assert moto.watch() == {
            "watching": 0,
            "lines": [],
            "notes": None,
            "tasks": ["abc-2"],
        }


def test_watch_checks_a_child_task_without_counting_it(moto: ModuleType):
    report = {"kind": "question", "text": "which?", "at": 1.0}
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(parent="abc-9", report=report, reports=[report])
    with patch.object(moto, "live_agents", return_value=live("done", 2)):
        assert moto.watch() == {
            "watching": 0,
            "lines": ["abc-1 question (child of abc-9, which is gone): which?"],
            "notes": None,
            "tasks": ["abc-1"],
        }
        assert moto.watch()["lines"] == []


def test_watch_checks_the_pane_of_a_task_the_user_owns_without_counting_it(
    moto: ModuleType,
):
    now = moto.time.time()
    user_typed(moto, now)
    seen = {"status": "done", "gone_since": 0.0}
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(owner="user", owned_since=now, seen=seen)
    with (
        patch.object(moto, "live_agents", return_value={}),
        patch.object(moto.subprocess, "Popen") as popen,
    ):
        assert moto.watch() == {
            "watching": 0,
            "lines": [],
            "notes": None,
            "tasks": ["abc-1"],
        }
    assert moto.read_tasks()["abc-1"]["closed_at"] == 0.0
    # Closing can outlast a watch pass, so moto end runs on its own.
    assert popen.call_args.args[0][-3:] == ["end", "abc-1", "pane"]


def test_watch_reports_news_once(moto: ModuleType):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(report={"kind": "question", "text": "which?", "at": 1})
    with patch.object(moto, "live_agents", return_value=live("done", 1)):
        assert moto.watch()["lines"] == ["abc-1 question: which?"]
        assert moto.watch() == {
            "watching": 1,
            "lines": [],
            "notes": None,
            "tasks": ["abc-1"],
        }


def test_watch_leaves_news_for_the_driver_session(
    moto: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(moto, "CLAUDE_HOME", tmp_path / "claude")
    moto.write_driver(pane_id="w1:p1", session="s1")
    transcript = moto.session_dir(str(moto.MOTO_HOME)) / "s1.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text(json.dumps({"type": "user"}) + "\n")
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(report={"kind": "question", "text": "which?", "at": 1})
    with patch.object(moto, "live_agents", return_value=live("done", 1)):
        assert moto.watch("s0") == {
            "other_driver": "s1",
            "watching": 0,
            "lines": [],
            "notes": None,
            "tasks": [],
        }
        assert moto.watch("s1")["lines"] == ["abc-1 question: which?"]
        # The driver moved to the background under a new session id.
        moved = {"type": "continued-in", "continuedInSessionId": "s2"}
        transcript.write_text(json.dumps(moved) + "\n")
        with moto.tasks_for_update() as tasks:
            tasks["abc-1"]["report"] = {"kind": "done", "text": "ok", "at": 2}
        assert moto.watch("s2")["lines"] == ["abc-1 done: ok"]
        assert moto.read_driver()["session"] == "s2"
        (transcript.parent / "s2.jsonl").write_text(json.dumps({"type": "user"}) + "\n")
        assert moto.watch("s1")["other_driver"] == "s2"


def test_watch_takes_the_record_from_a_session_that_never_ran_a_turn(
    moto: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(moto, "CLAUDE_HOME", tmp_path / "claude")
    # A spare session Claude started ahead of time wrote the record.
    moto.write_driver(pane_id="w1:p1", session="spare")
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(report={"kind": "question", "text": "which?", "at": 1})
    with patch.object(moto, "live_agents", return_value=live("done", 1)):
        assert moto.watch("real")["lines"] == ["abc-1 question: which?"]
    assert moto.read_driver()["session"] == "real"


def test_watch_keeps_the_record_of_a_session_with_a_transcript(
    moto: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(moto, "CLAUDE_HOME", tmp_path / "claude")
    moto.write_driver(pane_id="w1:p1", session="s1")
    transcript = moto.session_dir(str(moto.MOTO_HOME)) / "s1.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text(json.dumps({"type": "user"}) + "\n")
    with patch.object(moto, "live_agents", return_value=live("done", 1)):
        assert moto.watch("s0")["other_driver"] == "s1"
    assert moto.read_driver()["session"] == "s1"


def test_watch_hands_a_job_note_over_once(moto: ModuleType, jobs_home: Path):
    write_job(
        jobs_home,
        "queue",
        'at = ["09:00"]\ngate = "echo widgets#7"\ndeliver = "driver"\nbrief = "Look."\n',
    )
    moto.tick(MONDAY_MORNING)
    assert moto.tick(MONDAY_NOON) == ["queue: left a note for the driver"]
    notes = moto.watch()["notes"]
    assert notes.startswith(moto.JOB_TAG) and "widgets#7" in notes
    assert moto.watch()["notes"] is None


def add_check(moto: ModuleType, check: str, **fields: Any) -> str:
    args = {"brief": "Look.", "target": None, "name": None}
    args |= {"every": "10m", "expires": "7d"} | fields
    name, _ = moto.add_when(check=check, now=MONDAY_NOON, **args)
    assert name
    return name


def test_durations_are_rejected_not_guessed(moto: ModuleType):
    assert moto.parse_duration("10m") == 600
    assert moto.parse_duration("7d") == 7 * 86400
    for bad in ("10", "1h30m", "0m", "soon"):
        with pytest.raises(moto.MotoError):
            moto.parse_duration(bad)


@pytest.mark.usefixtures("jobs_home")
def test_a_check_that_errors_or_already_passes_is_not_kept(moto: ModuleType):
    with pytest.raises(moto.MotoError):
        add_check(moto, "no-such-command-anywhere")
    name, output = moto.add_when("echo done", "Look.", None, None, "10m", "7d", 0.0)
    assert name is None and output == "done"
    assert moto.read_whens() == {}


@pytest.mark.usefixtures("jobs_home")
def test_a_check_waits_then_fires_once_and_is_gone(moto: ModuleType, tmp_path: Path):
    flag = tmp_path / "merged"
    name = add_check(moto, f"cat {flag} 2>/dev/null", brief="Close the task.")
    # Not due yet, then due but still waiting.
    assert moto.tick(MONDAY_NOON + 60) == []
    assert moto.tick(MONDAY_NOON + 600) == [f"{name}: not yet"]
    assert moto.read_whens()[name]["next"] == MONDAY_NOON + 1200
    flag.write_text("widgets#7 merged\n")
    assert moto.tick(MONDAY_NOON + 1200) == [f"{name}: left a note for the driver"]
    assert moto.read_whens() == {}
    ((_, note),) = moto.pending_notes()
    assert "Close the task." in note["text"] and "widgets#7 merged" in note["text"]
    assert moto.tick(MONDAY_NOON + 1800) == []


@pytest.mark.usefixtures("jobs_home")
def test_a_failing_check_tells_the_driver_once_per_streak(
    moto: ModuleType, tmp_path: Path
):
    broken = tmp_path / "broken"
    name = add_check(moto, f"test -e {broken} && echo boom >&2; exit 1")
    broken.touch()
    for run in range(1, moto.WHEN_ERROR_LIMIT + 2):
        moto.tick(MONDAY_NOON + 600 * run)
        if run == moto.WHEN_ERROR_LIMIT:
            assert "boom" in moto.take_notes()
    assert moto.take_notes() is None
    # It keeps trying, so a fixed check can still pass.
    assert name in moto.read_whens()


@pytest.mark.usefixtures("jobs_home")
def test_an_expired_check_tells_the_driver_and_is_gone(moto: ModuleType):
    name = add_check(moto, "exit 1", brief="Nudge the reviewer.", expires="1d")
    assert moto.tick(MONDAY_NOON + 86400) == [f"{name}: expired; told the driver"]
    assert moto.read_whens() == {}
    notes = moto.take_notes()
    assert "gave up" in notes and "Nudge the reviewer." in notes


@pytest.mark.usefixtures("jobs_home")
def test_a_check_wakes_its_snoozed_task_with_the_brief(
    moto: ModuleType, tmp_path: Path
):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(snoozed=SNOOZE)
    flag = tmp_path / "reviewed"
    name = add_check(
        moto, f"cat {flag} 2>/dev/null", brief="Address the review.", target="abc-1"
    )
    assert name == "abc-1"
    woken: list[tuple[str, str]] = []

    def wake_task(agent: str, text: str, _sender: str | None) -> None:
        woken.append((agent, text))

    setattr(moto, "wake_task", wake_task)
    flag.write_text("approved\n")
    assert moto.tick(MONDAY_NOON + 600) == ["abc-1: woke abc-1"]
    ((agent, text),) = woken
    assert agent == "abc-1" and "Address the review." in text and "approved" in text
    assert "woke abc-1" in moto.take_notes()


def resnooze(moto: ModuleType, check: str, *reason: str, **fields: Any) -> int:
    args = argparse.Namespace(
        agent="abc-1", reason=list(reason), until_check=check, every="10m"
    )
    args.expires = "7d"
    vars(args).update(fields)
    return moto.cmd_snooze(args)


@pytest.mark.usefixtures("jobs_home")
def test_snoozing_a_snoozed_task_replaces_its_check_and_wakes_nothing(
    moto: ModuleType,
):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(snoozed=SNOOZE)
    old = add_check(moto, "exit 1", target="abc-1")
    before = moto.read_tasks()["abc-1"]
    woke = MagicMock()
    with (
        patch.object(moto, "wake_task", woke),
        patch.object(moto, "tell_task", woke),
        patch.object(moto, "live_agents", woke),
        patch.object(moto, "herdr", woke),
    ):
        resnooze(moto, "exit 1 # new", "now merging by itself")
    woke.assert_not_called()
    (new,) = moto.read_whens()
    assert new != old and moto.read_whens()[new]["check"] == "exit 1 # new"
    assert "now merging by itself" in moto.read_whens()[new]["brief"]
    after = moto.read_tasks()["abc-1"]
    assert after["snoozed"] == {**before["snoozed"], "reason": "now merging by itself"}
    assert after == {**before, "snoozed": after["snoozed"]}


@pytest.mark.usefixtures("jobs_home")
def test_a_replacement_without_a_reason_keeps_the_old_one(moto: ModuleType):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(snoozed=SNOOZE)
    resnooze(moto, "exit 1")
    assert moto.read_tasks()["abc-1"]["snoozed"] == SNOOZE
    (entry,) = moto.read_whens().values()
    assert SNOOZE["reason"] in entry["brief"]


@pytest.mark.usefixtures("jobs_home")
def test_a_refused_replacement_leaves_the_old_check_running(moto: ModuleType):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(snoozed=SNOOZE)
    old = add_check(moto, "exit 1", target="abc-1")
    for bad in ("no-such-command-anywhere", "true"):
        with pytest.raises(moto.MotoError):
            resnooze(moto, bad, "new reason")
    assert list(moto.read_whens()) == [old]
    assert moto.read_tasks()["abc-1"]["snoozed"] == SNOOZE
    # With no new check there is nothing to replace.
    with pytest.raises(moto.MotoError, match="already snoozed"):
        resnooze(moto, None, "new reason")
    assert list(moto.read_whens()) == [old]


def pr_view(**fields: Any) -> dict[str, Any]:
    return {
        "number": 14,
        "state": "OPEN",
        "reviewDecision": "REVIEW_REQUIRED",
        "mergeable": "MERGEABLE",
        "baseRefName": "main",
    } | fields


def test_a_pr_check_names_what_fired_and_waits_on_nothing_else(moto: ModuleType):
    def reasons(checks: list[dict[str, Any]] | None = None, **fields: Any):
        return moto.pr_reasons(pr_view(**fields), checks or [], (2, 3), (2, 3))

    assert reasons() == []
    assert reasons(reviewDecision="") == []
    # GitHub still working out mergeability is not a conflict.
    assert reasons(mergeable="UNKNOWN") == []
    assert reasons(checks=[{"name": "lint", "bucket": "pending"}]) == []
    assert reasons(state="MERGED") == ["PR #14 is merged"]
    assert reasons(reviewDecision="APPROVED") == ["PR #14 is approved"]
    assert reasons(mergeable="CONFLICTING") == ["PR #14 conflicts with main"]
    (failed,) = reasons(checks=[{"name": "unit", "bucket": "fail"}])
    assert "unit" in failed
    assert moto.pr_reasons(pr_view(), [], (2, 3), (3, 5)) == [
        "PR #14 has 1 new review(s)",
        "PR #14 has 2 new comment(s)",
    ]


def test_an_automerge_pr_check_wakes_only_for_what_blocks_the_merge(moto: ModuleType):
    def reasons(
        checks: list[dict[str, Any]] | None = None,
        now: tuple[int, int] = (2, 3),
        **fields: Any,
    ):
        return moto.pr_reasons(pr_view(**fields), checks or [], (2, 3), now, True)

    # An approval is the merge's own trigger, so it wakes nothing.
    assert reasons(reviewDecision="APPROVED") == []
    assert reasons(checks=[{"name": "lint", "bucket": "pass"}]) == []
    assert reasons(reviewDecision="CHANGES_REQUESTED") == [
        "PR #14 has changes requested"
    ]
    assert reasons(now=(2, 4)) == ["PR #14 has 1 new comment(s)"]
    assert reasons(mergeable="CONFLICTING") == ["PR #14 conflicts with main"]
    (failed,) = reasons(checks=[{"name": "unit", "bucket": "fail"}])
    assert "unit" in failed
    assert reasons(state="CLOSED") == ["PR #14 is closed"]


def test_automerge_counts_leave_out_approvals_and_the_authors_own_words(
    moto: ModuleType,
):
    view = {
        "author": {"login": "me"},
        "reviews": [
            {"state": "APPROVED", "author": {"login": "mate"}},
            {"state": "COMMENTED", "author": {"login": "mate"}},
            {"state": "COMMENTED", "author": {"login": "me"}},
        ],
        "comments": [{"author": {"login": "me"}}, {"author": {"login": "mate"}}],
    }
    inline = [{"user": {"login": "me"}}, {"user": {"login": "mate"}}]

    def gh(args: list[str]) -> Any:
        return inline if args[0] == "api" else view

    with patch.object(moto, "gh_json", gh):
        assert moto.pr_activity("acme/widgets", 14, automerge=True) == (1, 2)
        assert moto.pr_activity("acme/widgets", 14) == (3, 4)


def test_an_automerge_check_settles_on_a_merge_and_waits_otherwise(moto: ModuleType):
    def check(state: str) -> int:
        args = argparse.Namespace(
            pr="acme/widgets#14", reviews=2, comments=3, automerge=True
        )
        with (
            patch.object(moto, "gh_json", return_value=pr_view(state=state)),
            patch.object(moto, "pr_activity", return_value=(2, 3)),
            patch.object(moto, "required_checks", return_value=[]),
        ):
            return moto.cmd_pr_check(args)

    assert check("MERGED") == moto.SETTLED_EXIT
    assert check("OPEN") == 1
    assert check("CLOSED") == 0
    assert moto.check_verdict(f"exit {moto.SETTLED_EXIT}", ".")[0] == "settled"
    assert moto.check_verdict("exit 1", ".")[0] == "wait"


@pytest.mark.usefixtures("jobs_home")
def test_a_settled_check_closes_its_snoozed_task_without_waking_anyone(
    moto: ModuleType,
):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(snoozed=SNOOZE, branch=None)
    name = add_check(moto, "exit 1", target="abc-1")
    setattr(moto, "wake_task", lambda *_: pytest.fail("woke the task"))
    with moto.state_for_update("when") as whens:
        whens[name]["check"] = f"echo 'PR #14 is merged'; exit {moto.SETTLED_EXIT}"
    with patch.object(moto, "herdr"):
        assert moto.tick(MONDAY_NOON + 600) == [f"{name}: settled; closed abc-1"]
    assert "abc-1" not in moto.read_tasks()
    assert moto.read_whens() == {}
    assert moto.take_notes() is None


@pytest.mark.usefixtures("jobs_home")
def test_a_settled_check_leaves_a_working_task_alone(moto: ModuleType):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task()
    name = add_check(moto, "exit 1", target="abc-1")
    with moto.state_for_update("when") as whens:
        whens[name]["check"] = f"exit {moto.SETTLED_EXIT}"
    assert moto.tick(MONDAY_NOON + 600) == [f"{name}: settled: done"]
    assert "abc-1" in moto.read_tasks()
    assert moto.read_whens() == {}


def test_pr_references_take_a_url_or_owner_repo_number(moto: ModuleType):
    want = ("acme/widgets", 14)
    assert moto.parse_pr_ref("https://github.com/acme/widgets/pull/14") == want
    assert moto.parse_pr_ref("https://github.com/acme/widgets/pull/14/") == want
    assert moto.parse_pr_ref("acme/widgets#14") == want
    with pytest.raises(moto.MotoError):
        moto.parse_pr_ref("#14")


@pytest.mark.usefixtures("jobs_home")
def test_closing_a_task_cancels_the_checks_that_would_wake_it(moto: ModuleType):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(snoozed=SNOOZE)
    add_check(moto, "exit 1", target="abc-1")
    other = add_check(moto, "exit 1")
    moto.cmd_drop(argparse.Namespace(agent="abc-1"))
    assert list(moto.read_whens()) == [other]


@pytest.fixture
def moto_home(moto: ModuleType, tmp_path: Path) -> Path:
    home = tmp_path / "moto"
    (home / "roles").mkdir(parents=True)
    (home / "roles/reviewer.md").write_text("Review what the driver hands you.\n")
    (home / "notes").mkdir()
    setattr(moto, "MOTO_HOME", home)
    return home.resolve()


def role_spawn(**fields: Any) -> argparse.Namespace:
    return argparse.Namespace(
        **{"repo": None, "worktree": None, "pane": None, "title": "notes review"}
        | fields
    )


def test_spawn_with_a_role_starts_in_moto_home_and_wake_keeps_the_role(
    moto: ModuleType,
    moto_home: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(moto, "CLAUDE_HOME", tmp_path / "claude")
    cwd = str(moto_home / "notes")
    details = {
        "agent": "notes",
        "repo": str(moto_home),
        "cwd": cwd,
        "pane_id": "w1:p2",
        "tab_id": "w1:t2",
        "workspace_id": "w1",
    }
    with (
        patch("sys.stdin.read", return_value="Review the notes."),
        patch.object(moto, "run", return_value=json.dumps(details)) as run,
    ):
        assert moto.cmd_spawn(role_spawn(role="reviewer", repo="notes")) == 0
    assert run.call_args.args[0] == [
        "spawn-session",
        "--json",
        "--repo",
        str(moto_home),
        "--cwd",
        cwd,
        "--title",
        "notes review",
        "--model",
        "opus",
        "--effort",
        "medium",
        "--env",
        "MOTO_ROLE=reviewer",
        "--env",
        "MOTO_WORKER=1",
    ]
    assert moto.read_tasks()["notes"]["role"] == "reviewer"
    assert moto.read_events()[-1]["role"] == "reviewer"

    session_file(moto.session_dir(cwd), "s1", "notes review", mtime=100)
    with moto.tasks_for_update() as tasks:
        tasks["notes"]["snoozed"] = {**SNOOZE, "cwd": cwd, "worktree": False}
    with (
        patch.object(moto, "run", return_value=json.dumps(details)) as run,
        patch.object(moto, "live_agents", return_value=live("working", 3, "w1:p2")),
    ):
        assert moto.cmd_wake(argparse.Namespace(agent="notes", text=[])) == 0
    command = run.call_args.args[0]
    assert command[2:4] == ["--repo", str(moto_home)]
    assert command[command.index("--cwd") + 1] == cwd
    assert command[command.index("--env") + 1] == "MOTO_ROLE=reviewer"
    assert moto.read_tasks()["notes"]["role"] == "reviewer"


@pytest.mark.parametrize(
    ("fields", "error"),
    [
        ({"role": "planner"}, "No role planner"),
        ({"role": "../reviewer"}, "Role names match"),
        ({"role": "driver"}, "moto focus starts it"),
        ({"role": "reviewer", "worktree": "ABC-1-fix"}, "no --worktree or --pane"),
        ({"role": "reviewer", "pane": "w1:p9"}, "no --worktree or --pane"),
        ({"role": "reviewer", "repo": "/tmp"}, "work in a folder of"),
        ({"role": "reviewer", "repo": "missing"}, "work in a folder of"),
        ({}, "Pass --repo, or --role"),
    ],
)
@pytest.mark.usefixtures("moto_home")
def test_spawn_refuses_a_role_it_cannot_load_or_place(
    moto: ModuleType,
    fields: dict[str, Any],
    error: str,
):
    with (
        patch("sys.stdin.read", return_value="Review the notes."),
        patch.object(moto, "run", side_effect=AssertionError("no spawn")),
        pytest.raises(moto.MotoError, match=error),
    ):
        moto.cmd_spawn(role_spawn(**fields))
    assert moto.read_tasks() == {}


def role_hook(
    moto: ModuleType, env: dict[str, str], cwd: Path | None = None
) -> dict[str, Any] | None:
    """Run moto role --hook as Claude would, and return its hook output."""
    stdin = json.dumps({"source": "compact", "cwd": str(cwd or "/elsewhere")})
    with (
        patch.dict("os.environ", env),
        patch("sys.stdin.read", return_value=stdin),
        patch("sys.stdout", new_callable=io.StringIO) as out,
    ):
        assert moto_main(moto, "role", "--hook") == 0
    text = out.getvalue()
    return json.loads(text)["hookSpecificOutput"] if text else None


@pytest.mark.usefixtures("moto_home")
def test_role_hook_hands_the_session_its_role_file(moto: ModuleType):
    output = role_hook(moto, {"MOTO_ROLE": "reviewer"})
    assert output and output["hookEventName"] == "SessionStart"
    assert output["additionalContext"].startswith("Your moto role is reviewer.")
    assert output["additionalContext"].endswith("Review what the driver hands you.\n")


def test_role_hook_orders_a_read_of_a_role_file_too_long_to_inline(
    moto: ModuleType, moto_home: Path
):
    path = moto_home / "roles/reviewer.md"
    path.write_text("x" * (moto.ROLE_INLINE_LIMIT + 1))
    output = role_hook(moto, {"MOTO_ROLE": "reviewer"})
    assert output
    assert f"Read {path} in full" in output["additionalContext"]
    assert "xxx" not in output["additionalContext"]


@pytest.mark.parametrize(
    ("role", "error"),
    [
        ("planner", "role file missing: {home}/roles/planner.md; you have no role"),
        ("../reviewer", "is not a role name; you have no role"),
    ],
)
@pytest.mark.usefixtures("moto_home")
def test_role_hook_says_loudly_when_the_role_cannot_load(
    moto: ModuleType, role: str, error: str
):
    output = role_hook(moto, {"MOTO_ROLE": role})
    assert output
    context = output["additionalContext"]
    assert context.startswith("MOTO ROLE ERROR:")
    assert error.format(home=moto.MOTO_HOME) in context


@pytest.mark.usefixtures("moto_home")
def test_role_hook_is_silent_without_a_role_and_in_a_fork(moto: ModuleType):
    assert role_hook(moto, {"HERDR_PANE_ID": "w1:p2"}) is None
    assert role_hook(moto, {"MOTO_ROLE": "reviewer", "MOTO_FORK": "1"}) is None


def test_role_hook_finds_the_driver_whose_shell_lacks_moto_role(
    moto: ModuleType, moto_home: Path
):
    (moto_home / "roles/driver.md").write_text("Drive.\n")
    pane = {"HERDR_PANE_ID": "w1:p2"}
    output = role_hook(moto, pane, cwd=moto_home)
    assert output and output["additionalContext"].startswith(
        "Your moto role is driver."
    )
    # The recorded driver pane keeps the role after the session leaves MOTO_HOME.
    assert role_hook(moto, pane) is None
    moto.write_driver(pane_id="w1:p2", session="s1")
    assert role_hook(moto, pane)
    # A worker in MOTO_HOME is never the driver, before or after spawn records it.
    assert role_hook(moto, pane | {"MOTO_WORKER": "1"}, cwd=moto_home) is None
    with moto.tasks_for_update() as tasks:
        tasks["notes"] = task(pane_id="w1:p2")
    assert role_hook(moto, pane, cwd=moto_home) is None


def test_session_start_hook_takes_only_the_driver_role_for_the_driver(
    moto: ModuleType, moto_home: Path
):
    def hook(
        env: dict[str, str],
        pane_id: str = "w1:p2",
        session: str = "s1",
        live: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        stdin = json.dumps(
            {"session_id": session, "source": "startup", "cwd": str(moto_home)}
        )
        with (
            patch.dict("os.environ", {"HERDR_PANE_ID": pane_id} | env),
            patch("sys.stdin.read", return_value=stdin),
            patch.object(moto, "live_agents", return_value=live or {}),
        ):
            moto.cmd_attach(argparse.Namespace(agent=None, pane=None, hook=True))

    # A worker with a role starts in MOTO_HOME before spawn records its task.
    hook({"MOTO_ROLE": "reviewer"})
    assert moto.read_driver() == {}
    hook({"MOTO_ROLE": "driver"})
    assert moto.read_driver() == {"pane_id": "w1:p2", "session": "s1"}
    moto.driver_path().unlink()
    hook({})  # no role: the driver is whatever starts in MOTO_HOME, as before
    assert moto.read_driver() == {"pane_id": "w1:p2", "session": "s1"}
    # A worker in MOTO_HOME whose tab lacks MOTO_WORKER, such as one spawned
    # before moto set it, never takes the pane of a driver still running.
    driver = {"w1:p2": {"pane_id": "w1:p2", "agent": "claude"}}
    hook({}, pane_id="w1:p3", session="s2", live=driver)
    assert moto.read_driver() == {"pane_id": "w1:p2", "session": "s1"}
    # The driver resumed in its own pane, and a driver restarted elsewhere.
    hook({}, session="s3", live=driver)
    assert moto.read_driver() == {"pane_id": "w1:p2", "session": "s3"}
    hook({}, pane_id="w1:p4", session="s4")
    assert moto.read_driver() == {"pane_id": "w1:p4", "session": "s4"}
    # A driver moto focus started takes the record from one still running.
    live = {"w1:p4": {"pane_id": "w1:p4", "agent": "claude"}}
    hook({"MOTO_ROLE": "driver"}, pane_id="w1:p5", session="s5", live=live)
    assert moto.read_driver() == {"pane_id": "w1:p5", "session": "s5"}


def rex_block(block_id: str, folder: Path, label: str | None = None) -> dict[str, Any]:
    process = {"cwd": str(folder)}
    return {
        "block_id": block_id,
        "session_id": "s",
        "label": label,
        "child": process,
        "foreground": process,
        "records": [{"app": "claude-code", "state": "idle"}],
        "window_id": f"window:{block_id}",
    }


def test_rex_focus_driver_returns_the_drivers_own_tab(
    moto: ModuleType, moto_home: Path
):
    block = rex_block("block:driver", moto_home)
    with (
        patch.object(moto.rex_backend, "blocks", return_value=[block]),
        patch.object(moto.rex_backend, "rex"),
    ):
        found = moto.rex_backend.focus_driver(moto_home, ["claude"], None, set())
    assert found == {
        "session_id": "s",
        "block_id": "block:driver",
        "window_id": "window:block:driver",
    }


def test_rex_focus_driver_labels_the_window_driver(moto: ModuleType, moto_home: Path):
    block = rex_block("block:driver", moto_home)
    with (
        patch.object(moto.rex_backend, "blocks", return_value=[block]),
        patch.object(moto.rex_backend, "rex") as rex,
    ):
        moto.rex_backend.focus_driver(moto_home, ["claude"], None, set())
    rex.assert_any_call(
        "window", "rename", "-s", "block:driver", "window:block:driver", "driver"
    )


def test_rex_name_tab_leaves_the_drivers_window_alone(moto: ModuleType):
    with (
        patch.object(
            moto.rex_backend, "read_driver", return_value={"pane_id": "block:d"}
        ),
        patch.object(moto.rex_backend, "rex") as rex,
    ):
        moto.rex_backend.name_tab("block:d", "w1")
        rex.assert_not_called()
        moto.rex_backend.name_tab("block:w", "w2")
        rex.assert_called_once_with("window", "rename", "-s", "block:w", "w2", "claude")


def test_rex_focus_driver_returns_the_tab_of_a_driver_it_starts(
    moto: ModuleType, moto_home: Path
):
    started = json.dumps(
        {
            "session_id": "s9",
            "initial_windows": [{"window_id": "w9", "block_ids": ["block:new"]}],
        }
    )
    with (
        patch.object(moto.rex_backend, "blocks", return_value=[]),
        patch.object(moto.rex_backend, "rex", return_value=started),
        patch.object(moto.rex_backend, "rename"),
        patch.object(moto.rex_backend, "put_first"),
    ):
        found = moto.rex_backend.focus_driver(moto_home, ["claude"], None, set())
    assert found["window_id"] == "w9"


def test_rex_driver_block_skips_a_worker_in_moto_home(
    moto: ModuleType, moto_home: Path
):
    found = [
        rex_block("block:worker", moto_home, "driver"),
        rex_block("block:driver", moto_home),
    ]
    with patch.object(moto.rex_backend, "blocks", return_value=found):
        # A stale Herdr pane id, and a worker that carries the label.
        block = moto.rex_backend.driver_block(
            moto_home, "wKX:p1", owned={"block:worker"}
        )
    assert block and block["block_id"] == "block:driver"


def claude_process(moto: ModuleType, pid: int, session: str) -> None:
    sessions = moto.CLAUDE_HOME / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    (sessions / f"{pid}.json").write_text(
        json.dumps({"pid": pid, "sessionId": session}) + "\n"
    )


def finished_pid() -> int:
    child = subprocess.Popen(["true"])
    child.wait()
    return child.pid


@pytest.fixture
def driver_runs(moto: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(moto, "CLAUDE_HOME", tmp_path / "claude")


@pytest.mark.usefixtures("driver_runs")
def test_rex_focus_finds_the_driver_by_session_in_another_folder(
    moto: ModuleType, moto_home: Path, tmp_path: Path
):
    elsewhere = rex_block("block:away", tmp_path / "elsewhere")
    elsewhere["child"] = elsewhere["foreground"] = {
        "cwd": str(tmp_path / "elsewhere"),
        "pid": os.getpid(),
    }
    decoy = rex_block("block:decoy", moto_home)
    claude_process(moto, os.getpid(), "d1")
    with (
        patch.object(moto.rex_backend, "blocks", return_value=[decoy, elsewhere]),
        patch.object(moto.rex_backend, "rex") as rex,
    ):
        found = moto.rex_backend.focus_driver(moto_home, ["claude"], None, set(), "d1")
    assert found["block_id"] == "block:away"
    assert not [c for c in rex.call_args_list if c.args[0] == "new"]


@pytest.mark.usefixtures("driver_runs")
def test_rex_focus_starts_nothing_while_the_driver_session_runs_without_a_block(
    moto: ModuleType, moto_home: Path, tmp_path: Path
):
    claude_process(moto, os.getpid(), "d1")
    with (
        patch.object(moto.rex_backend, "blocks", return_value=[]),
        patch.object(moto.rex_backend, "rex") as rex,
        pytest.raises(moto.MotoError, match="no Rex block shows it"),
    ):
        moto.rex_backend.focus_driver(moto_home, ["claude"], None, set(), "d1")
    rex.assert_not_called()


@pytest.mark.usefixtures("driver_runs")
def test_rex_focus_starts_a_driver_when_the_recorded_session_is_dead(
    moto: ModuleType, moto_home: Path, tmp_path: Path
):
    claude_process(moto, finished_pid(), "d1")
    started = json.dumps(
        {
            "session_id": "s9",
            "initial_windows": [{"window_id": "w9", "block_ids": ["block:new"]}],
        }
    )
    # A block in home that the cwd rule would take is not the dead session.
    stale = rex_block("block:stale", moto_home)
    with (
        patch.object(moto.rex_backend, "blocks", return_value=[stale]),
        patch.object(moto.rex_backend, "rex", return_value=started),
        patch.object(moto.rex_backend, "rename"),
        patch.object(moto.rex_backend, "put_first"),
    ):
        found = moto.rex_backend.focus_driver(moto_home, ["claude"], None, set(), "d1")
    assert found["block_id"] == "block:new"


def test_rex_repo_session_uses_the_kept_session_named_after_the_repo(
    moto: ModuleType, tmp_path: Path
):
    def block(session: str, label: str, cwd: Path) -> dict[str, Any]:
        return {
            "session_id": session,
            "session_label": label,
            "foreground": {"cwd": str(cwd)},
        }

    elsewhere = tmp_path / "elsewhere"
    found = [
        block("s-moto", "moto", elsewhere),
        block("s-background", "background", elsewhere),
    ]
    with patch.object(moto.rex_backend, "checkout_folders", return_value=set()):
        # A repo named like a kept session joins it, though no terminal is in the repo.
        assert moto.rex_backend.repo_session(tmp_path / "moto", found) == "s-moto"
        # Any other repo never lands in a kept session, even with terminals there.
        with patch.object(
            moto.rex_backend, "checkout_folders", return_value={str(elsewhere)}
        ):
            assert moto.rex_backend.repo_session(tmp_path / "other", found) is None


def test_session_start_hook_records_a_rex_driver_over_a_stale_herdr_pane(
    moto: ModuleType, moto_home: Path
):
    moto.write_driver(pane_id="wKX:p1", session="old")
    stdin = json.dumps({"session_id": "s1", "source": "startup", "cwd": str(moto_home)})
    # Herdr still lists the old pane: it belongs to another backend.
    herdr = {"wKX:p1": {"pane_id": "wKX:p1", "agent": "claude"}}
    with (
        patch.dict("os.environ", {"REX_BLOCK": "block:driver", "MOTO_ROLE": "driver"}),
        patch("sys.stdin.read", return_value=stdin),
        patch.object(moto, "live_agents", return_value=herdr),
        patch.object(moto.rex_backend, "rename") as rename,
    ):
        moto.cmd_attach(argparse.Namespace(agent=None, pane=None, hook=True))
    assert moto.read_driver()["pane_id"] == "block:driver"
    rename.assert_called_once_with("block:driver", "driver")


def test_watch_absorbs_the_handoff_turn_and_takeoff_turn(moto: ModuleType):
    tasks = {"abc-1": task(told=50.0, handoff={"at": 0.0, "old": "s1"})}
    turn_in(moto, "t1", "/handoff ship it")
    assert moto.check(tasks, live("done", 2), 10) == []
    tasks["abc-1"]["handoff"]["new"] = "s2"
    turn_in(moto, "t2", "/takeoff handoff.md")
    assert moto.check(tasks, live("working", 3), 20) == []
    assert moto.check(tasks, live("done", 4), 30) == []
    assert absorbed(moto) == ["handoff turn", "takeoff turn of a handoff"]
    # A marker that outlived its handoff stops hiding turn ends.
    turn_in(moto, "t3", "[driver] go on")
    assert moto.check(tasks, live("working", 5), 40 + moto.HANDOFF_MARKER_LIFE) == []
    assert moto.check(tasks, live("done", 6), 50 + moto.HANDOFF_MARKER_LIFE) == [
        "abc-1: stalled, its turn ended without a report"
    ]
    assert "handoff" not in tasks["abc-1"]


def handoff(moto: ModuleType, brief: str = "", goal: str = "ship it") -> int:
    args = argparse.Namespace(agent="abc-1", goal=goal.split())
    with patch("sys.stdin", io.StringIO(brief)):
        return moto.cmd_handoff(args)


def test_handoff_waits_for_the_new_session_and_takeoff_then_briefs_it(
    moto: ModuleType,
):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(session="s1")

    def herdr(*args: str) -> dict[str, Any]:
        if args[2:] == ("abc-1", "/handoff ship it"):
            assert attach_hook(moto, "w1:p1", "s2") == 0  # the session after /clear
        return {}

    turn_in(moto, "t1", "/takeoff handoff.md")
    with (
        patch.object(moto, "live_agents", return_value=live("idle", 5)),
        patch.object(moto, "herdr", side_effect=herdr) as run,
        patch.object(moto.time, "sleep"),
    ):
        assert handoff(moto, "Mind the flaky test.\n") == 0
    assert [c.args[2:] for c in run.call_args_list] == [
        ("abc-1", "/handoff ship it"),
        ("abc-1", "[driver] Mind the flaky test."),
    ]
    saved = moto.read_tasks()["abc-1"]
    assert saved["session"] == "s2"
    assert "handoff" not in saved
    assert saved["seen"]["turn"] == "t1"
    logged = next(e for e in events(moto) if e["event"] == "handoff")
    assert (logged["old"], logged["new"], logged["goal"]) == ("s1", "s2", "ship it")


def test_handoff_succeeds_when_takeoff_is_still_running_at_the_deadline(
    moto: ModuleType,
):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(session="s1")

    status = ["idle"]

    def herdr(*args: str) -> dict[str, Any]:
        if args[2:] == ("abc-1", "/handoff ship it"):
            assert attach_hook(moto, "w1:p1", "s2") == 0
            status[0] = "working"  # takeoff's turn runs in the new session
        return {}

    # The new session is mid-turn: takeoff began, so the handoff worked, and the
    # marker stays so the watch absorbs the turn's end.
    with (
        patch.object(moto, "live_agents", side_effect=lambda: live(status[0], 5)),
        patch.object(moto, "herdr", side_effect=herdr),
        patch.object(moto, "HANDOFF_TAKEOFF_WAIT", 0),
        patch.object(moto.time, "sleep"),
    ):
        assert handoff(moto) == 0
    saved = moto.read_tasks()["abc-1"]
    assert saved["session"] == "s2"
    assert saved["handoff"]["new"] == "s2"
    # An idle pane with no reply means takeoff never began, which still fails.
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(session="s1")
    status[0] = "idle"
    with (
        patch.object(moto, "live_agents", return_value=live("idle", 6)),
        patch.object(moto, "herdr", side_effect=herdr),
        patch.object(moto, "HANDOFF_TAKEOFF_WAIT", 0),
        patch.object(moto.time, "sleep"),
        pytest.raises(moto.MotoError, match="takeoff turn did not end"),
    ):
        handoff(moto)
    assert "handoff" not in moto.read_tasks()["abc-1"]


def test_handoff_refuses_a_busy_worker_and_times_out_without_a_new_session(
    moto: ModuleType,
):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task(session="s1")
    with (
        patch.object(moto, "live_agents", return_value=live("working", 1)),
        patch.object(moto, "herdr") as run,
        pytest.raises(moto.MotoError, match="^abc-1 is working"),
    ):
        handoff(moto)
    run.assert_not_called()
    with (
        patch.object(moto, "live_agents", return_value=live("idle", 2)),
        patch.object(moto, "herdr") as run,
        patch.object(moto, "HANDOFF_SESSION_WAIT", 0),
        pytest.raises(moto.MotoError, match="started no new session"),
    ):
        handoff(moto)
    assert run.call_args.args[2:] == ("abc-1", "/handoff ship it")
    assert "handoff" not in moto.read_tasks()["abc-1"]


# /compact for a worker whose context grew long.


@pytest.fixture
def compact_home(moto: ModuleType, tmp_path: Path) -> Path:
    home = tmp_path / "compact-home"
    home.mkdir()
    setattr(moto, "MOTO_HOME", home)
    return home


def context_holds(moto: ModuleType, tokens: int | None) -> None:
    def context_tokens(_task: Any, _agent: Any) -> int | None:
        return tokens

    setattr(moto, "context_tokens", context_tokens)


def test_long_turn_gets_compact_once_per_growth_step(
    moto: ModuleType, compact_home: Path
):
    tasks = {"abc-1": task(told=0.0)}
    steps: list[Any] = []

    def turn_end(turn: str, seq: int, tokens: int) -> list[str]:
        turn_in(moto, turn, "[driver] babysit the PR")
        context_holds(moto, tokens)
        moto.check(tasks, live("working", seq), seq, [], steps)
        return moto.check(tasks, live("idle", seq + 1), seq + 1, [], steps)

    # Each turn end is one stall line; /compact itself is not the driver's news.
    for turn, seq, tokens in [
        ("t1", 1, 450_000),  # under the limit
        ("t2", 3, 520_000),
        ("t3", 5, 600_000),  # grew less than a step
        ("t4", 7, 730_000),
        ("t5", 9, 20_000),  # compacted
        ("t6", 11, 510_000),
    ]:
        assert len(turn_end(turn, seq, tokens)) == 1
    assert [s.action for s in steps] == ["compact"] * 3
    compacted = [e["tokens"] for e in moto.pending_events if e["event"] == "compact"]
    assert compacted == [520_000, 730_000, 510_000]


def test_worker_the_user_owns_never_gets_compact(moto: ModuleType, compact_home: Path):
    tasks = {"abc-1": task(told=0.0)}
    user_typed(moto, 1.0)
    turn_in(moto, "t1", "babysit the PR")
    context_holds(moto, 900_000)
    steps: list[Any] = []
    moto.check(tasks, live("working", 1), 1, [], steps)
    moto.check(tasks, live("idle", 2), 2, [], steps)
    assert steps == []


def test_context_size_is_the_last_reply_s_usage_and_zero_after_a_compact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    real = load_moto()
    monkeypatch.setattr(real, "CLAUDE_HOME", tmp_path / "claude")
    directory = real.session_dir("/code/widgets-ABC-1-fix")
    directory.mkdir(parents=True)
    usage = {
        "input_tokens": 2,
        "cache_creation_input_tokens": 1_000,
        "cache_read_input_tokens": 120_000,
        "output_tokens": 300,
    }
    entries = [
        {"type": "assistant", "message": {"usage": usage | {"input_tokens": 9}}},
        {"type": "assistant", "message": {"usage": usage}},
        {"type": "assistant", "isSidechain": True, "message": {"usage": {}}},
        {"type": "user", "message": {"content": "next"}},
    ]
    path = directory / "s1.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    assert real.context_tokens(task(session="s1"), None) == 121_302
    with path.open("a") as transcript:
        transcript.write(json.dumps({"type": "system", "subtype": "compact_boundary"}))
    assert real.context_tokens(task(session="s1"), None) == 0
    assert real.context_tokens(task(session="none", title="x"), None) is None


def test_checkout_workspace_skips_background_and_prefers_the_folder_name(
    moto: ModuleType,
):
    checkout = "/home/u/dotfiles"
    listing = {
        "workspaces": [
            # Herdr records the checkout on the background workspace too.
            {
                "workspace_id": "wB",
                "label": "background",
                "worktree": {"checkout_path": checkout},
            },
            {"workspace_id": "wX", "label": "other"},
            {"workspace_id": "wD", "label": "dotfiles"},
        ]
    }
    panes = {
        "panes": [
            {"workspace_id": "wB", "cwd": checkout},
            {"workspace_id": "wX", "cwd": checkout},
            {"workspace_id": "wD", "cwd": checkout},
        ]
    }

    def herdr(*args: str, **_: Any) -> dict[str, Any]:
        return listing if args == ("workspace", "list") else panes

    with patch.object(moto, "herdr", side_effect=herdr):
        assert moto.checkout_workspace(checkout) == "wD"
        panes["panes"].pop()
        assert moto.checkout_workspace(checkout) == "wX"
        panes["panes"].pop()
        assert moto.checkout_workspace(checkout) is None


def test_close_refuses_a_worker_the_user_owns(
    moto: ModuleType,
):
    # The user typed before the done report, so only ownership stops the close.
    user_typed(moto, 800.0)
    with pytest.raises(moto.MotoError, match="the user owns abc-1"):
        close(moto, "idle", [], report=DONE)
    assert "abc-1" in moto.read_tasks()
    close(moto, "idle", [], force=True, report=DONE)
    assert "abc-1" not in moto.read_tasks()
    # A wrap hands the worker to the driver at once.
    wrap = {**DONE, "kind": "wrap"}
    close(moto, "idle", [], report=wrap, reports=[wrap])
    assert "abc-1" not in moto.read_tasks()
    # Typing from before the task started does not take it.
    close(moto, "idle", [], report=DONE, started=900.0)
    assert "abc-1" not in moto.read_tasks()


def listing(*labels: str) -> list[dict[str, str]]:
    return [{"session_id": f"s:{label}", "label": label} for label in labels]


def test_driver_session_goes_right_after_background(moto: ModuleType):
    first_move = moto.rex_backend.first_move
    assert first_move(listing("background", "a", "moto"), "s:moto") == {
        "session_id": "s:moto",
        "before_session_id": "s:a",
    }
    # Already second, or first without a background: nothing to move.
    assert first_move(listing("background", "moto", "a"), "s:moto") is None
    assert first_move(listing("moto", "a"), "s:moto") is None
    assert first_move(listing("a", "moto"), "s:moto") == {
        "session_id": "s:moto",
        "before_session_id": "s:a",
    }
    # Background is not first yet, so the driver goes first and the decorator then
    # puts background above it.
    assert first_move(listing("a", "background", "moto"), "s:moto") == {
        "session_id": "s:moto",
        "before_session_id": "s:a",
    }


def test_inbox_files_a_remote_report_and_leaves_a_copy_in_progress(moto: ModuleType):
    with moto.tasks_for_update() as tasks:
        tasks["abc-1"] = task("block:b1@box", host="box", session="s1")
    inbox = moto.state_dir() / "inbox"
    inbox.mkdir()
    report = {
        "command": "report",
        "kind": "question",
        "text": "which base?",
        "to_driver": False,
        "until": {},
        "session": "s1",
        "pane": "block:b1@box",
    }
    (inbox / "1-a.json").write_text(json.dumps(report))
    (inbox / "2-b.json").write_text('{"command": "rep')

    assert moto.file_inbox() == []
    filed = moto.read_tasks()["abc-1"]["report"]
    assert (filed["kind"], filed["text"]) == ("question", "which base?")
    assert [p.name for p in inbox.iterdir()] == ["2-b.json"]
