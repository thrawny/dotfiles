"""Fork routing without opening terminals or starting paid model turns."""

import importlib.util
import json
import shlex
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
SESSION = "12345678-1234-4123-8123-123456789abc"


def identity(name: str) -> str:
    return name


def fake_binary(name: str) -> str:
    return f"/bin/{name}"


@pytest.fixture
def fork() -> ModuleType:
    loader = SourceFileLoader("fork_window", str(ROOT / "bin/fork-window"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def clean_environment():
    with patch.dict("os.environ", {}, clear=True):
        yield


@pytest.mark.parametrize("harness", ["pi", "claude", "codex"])
def test_requires_exact_session(fork: ModuleType, harness: str):
    with pytest.raises(fork.ForkError, match="exact session"):
        fork.session_ref(harness, None)


@pytest.mark.parametrize(
    "harness,variable",
    [("claude", "CLAUDE_CODE_SESSION_ID"), ("codex", "CODEX_THREAD_ID")],
)
def test_session_environment(fork: ModuleType, harness: str, variable: str):
    with patch.dict("os.environ", {variable: SESSION}):
        assert fork.session_ref(harness, None) == SESSION
        with pytest.raises(fork.ForkError, match="full session UUID"):
            fork.session_ref(harness, "--last")


def test_pi_file(fork: ModuleType, tmp_path: Path):
    file = tmp_path / "session.jsonl"
    file.write_text('{"type":"session"}\n')
    assert fork.session_ref("pi", str(file)) == str(file)
    with pytest.raises(fork.ForkError, match="does not exist"):
        fork.session_ref("pi", str(tmp_path / "missing.jsonl"))


def test_named_claude_fork_gets_a_name_of_its_own(fork: ModuleType, tmp_path: Path):
    project = tmp_path / "projects/-code-widgets"
    project.mkdir(parents=True)
    titles = ["ABC-1 old", "ABC-1 fix"]
    (project / f"{SESSION}.jsonl").write_text(
        "".join(
            json.dumps({"type": "custom-title", "customTitle": t}) + "\n"
            for t in titles
        )
    )
    with (
        patch.dict("os.environ", {"CLAUDE_CONFIG_DIR": str(tmp_path)}),
        patch.object(fork.shutil, "which", side_effect=fake_binary),
    ):
        named = fork.fork_command("claude", SESSION)
        assert named[named.index("/bin/claude") : -1] == [
            "/bin/claude",
            "--resume",
            SESSION,
            "--fork-session",
            "--name",
            "ABC-1 fix fork",
        ]
        (project / f"{SESSION}.jsonl").write_text('{"type":"user"}\n')
        assert "--name" not in fork.fork_command("claude", SESSION)


def test_herdr_precedes_hypr_and_quotes_once(fork: ModuleType, tmp_path: Path):
    command = [
        "/bin/pi",
        "--fork",
        "/some path/'session.jsonl",
        "$(touch /tmp/nope)\nnotice",
    ]
    response = json.dumps({"result": {"root_pane": {"pane_id": "w3:p99"}}})
    with (
        patch.dict(
            "os.environ",
            {
                "HERDR_ENV": "1",
                "HERDR_WORKSPACE_ID": "w3",
                "HYPRLAND_INSTANCE_SIGNATURE": "active",
            },
        ),
        patch.object(fork, "executable", side_effect=identity),
        patch.object(fork, "run", side_effect=[response, ""]) as run,
    ):
        assert fork.launch(command, tmp_path)[1] == "w3:p99"
    assert run.call_args_list[0].args == (
        [
            "herdr",
            "tab",
            "create",
            "--workspace",
            "w3",
            "--cwd",
            str(tmp_path),
            "--focus",
        ],
        tmp_path,
    )
    launch_args = run.call_args_list[1].args[0]
    assert launch_args[:4] == ["herdr", "pane", "run", "w3:p99"]
    assert shlex.split(launch_args[4]) == command


def test_rex_opens_a_tab_in_the_callers_session(fork: ModuleType, tmp_path: Path):
    command = ["/bin/claude", "--resume", "notice\nwith a newline"]
    response = json.dumps({"window_id": "w1", "block_ids": ["block:01"]})
    env = {"REX_BLOCK": "block:00", "HYPRLAND_INSTANCE_SIGNATURE": "active"}
    with (
        patch.dict("os.environ", env),
        patch.object(fork, "rex_binary", return_value="rex"),
        patch.object(fork, "run", return_value=response) as run,
    ):
        assert fork.launch(command, tmp_path)[1] == "block:01"
    args = run.call_args.args[0]
    assert args[args.index("-s") + 1] == "block:00"
    assert args[args.index("--") + 1 :] == command
    # Herdr, when it runs in the Rex terminal, still wins.
    with patch.dict("os.environ", {**env, "HERDR_ENV": "1"}):
        assert not fork.in_rex()


def test_missing_workspace_does_not_fall_back(fork: ModuleType, tmp_path: Path):
    with patch.dict(
        "os.environ", {"HERDR_ENV": "1", "HYPRLAND_INSTANCE_SIGNATURE": "active"}
    ):
        with pytest.raises(fork.ForkError, match="caller workspace"):
            fork.launch(["pi"], tmp_path)


@pytest.mark.parametrize(
    "response", ["not json", "{}", '{"result":{"root_pane":{"pane_id":null}}}']
)
def test_malformed_herdr_response(fork: ModuleType, tmp_path: Path, response: str):
    with (
        patch.dict("os.environ", {"HERDR_ENV": "1", "HERDR_WORKSPACE_ID": "w3"}),
        patch.object(fork, "executable", side_effect=identity),
        patch.object(fork, "run", return_value=response) as run,
        pytest.raises(fork.ForkError, match="inspect it before retrying"),
    ):
        fork.launch(["pi"], tmp_path)
    assert run.call_count == 1


def test_auto_detect_ambiguous(fork: ModuleType):
    with patch.dict(
        "os.environ", {"CLAUDE_CODE_SESSION_ID": SESSION, "CODEX_THREAD_ID": SESSION}
    ):
        with pytest.raises(fork.ForkError, match="Ambiguous"):
            fork.detect_harness()


def test_a_fork_of_a_worker_starts_as_its_own_task(fork: ModuleType):
    task = {
        "name": "abc-1-fork",
        "parent": "abc-1",
        "effort": "low",
        "session": SESSION,
    }
    with (
        patch.dict("os.environ", {"MOTO_ROLE": "scout"}),
        patch.object(fork.shutil, "which", side_effect=fake_binary),
    ):
        tasked = fork.fork_command("claude", SESSION, task)
        untasked = fork.fork_command("claude", SESSION)
    assert "MOTO_FORK=1" not in tasked
    assert "MOTO_ROLE=scout" in tasked
    # moto finds the fork by the session id it gave it.
    claude = tasked[tasked.index("/bin/claude") :]
    assert claude[claude.index("--session-id") + 1] == SESSION
    assert claude[claude.index("--effort") + 1] == "low"
    assert "moto task abc-1-fork" in tasked[-1]
    assert "MOTO_FORK=1" in untasked
    assert "--session-id" not in untasked
    # Codex has no moto tasks, so moto is never asked.
    with patch.object(fork.subprocess, "run", side_effect=AssertionError("no moto")):
        assert fork.fork_task("codex", Path.cwd()) is None
