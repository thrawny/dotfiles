"""rex-decorator drops a Jira key the tab's session already shows."""

import importlib.util
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "bin/rex-decorator"


@pytest.fixture(scope="module")
def decorator() -> ModuleType:
    loader = SourceFileLoader("rex_decorator", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


def test_session_with_the_key_swaps_it_for_the_repo(decorator: ModuleType):
    label = decorator.tab_label(
        "medium kind", ["#30"], "ABC-123", "widgets", "ABC-123 platform music"
    )
    assert label == "widgets · medium kind #30"


def test_session_with_the_key_and_no_pr_shows_no_key(decorator: ModuleType):
    label = decorator.tab_label(
        "medium kind", ["ABC-123"], "ABC-123", "widgets", "ABC-123 platform music"
    )
    assert label == "widgets · medium kind"


def test_other_sessions_keep_the_label(decorator: ModuleType):
    assert (
        decorator.tab_label("medium kind", ["ABC-123"], "ABC-123", "widgets", "widgets")
        == "medium kind ABC-123"
    )
    assert (
        decorator.tab_label("medium kind", ["#30"], "ABC-123", "widgets", None)
        == "medium kind #30"
    )


def test_session_with_the_key_drops_it_from_the_agent_name(decorator: ModuleType):
    label = decorator.tab_label(
        "abc-123-retry", ["#30"], "ABC-123", "widgets", "ABC-123 platform music"
    )
    assert label == "widgets · retry #30"


def test_jira_key_comes_from_the_start_of_the_agent_name(decorator: ModuleType):
    assert decorator.jira_key("main", "abc-123-retry", []) == "ABC-123"
    assert decorator.jira_key("main", "abc-123", []) == "ABC-123"
    assert decorator.jira_key("main", "retry-abc-123", []) is None
    assert decorator.jira_key("main", "utf8-fix", []) is None


def test_unknown_repo_keeps_the_label(decorator: ModuleType):
    label = decorator.tab_label("medium kind", [], "ABC-123", None, "ABC-123 group")
    assert label == "medium kind"


def test_repo_name_is_the_main_checkouts_also_from_a_worktree(
    decorator: ModuleType, tmp_path: Path
):
    main = tmp_path / "widgets"
    main.mkdir()
    for args in (
        ["init", "-q", "-b", "main"],
        [
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "x",
        ],
        ["worktree", "add", "-q", str(tmp_path / "wt-branch"), "-b", "feature"],
    ):
        subprocess.run(["git", "-C", str(main), *args], check=True)
    assert decorator.main_checkout_name(str(main)) == "widgets"
    assert decorator.main_checkout_name(str(tmp_path / "wt-branch")) == "widgets"


def sessions(*labels: str) -> list[dict[str, str]]:
    return [{"session_id": f"s:{label}", "label": label} for label in labels]


def test_background_moves_above_the_first_session(decorator: ModuleType):
    move = decorator.background_move(sessions("moto", "widgets", "background"))
    assert move == {"session_id": "s:background", "before_session_id": "s:moto"}


def test_background_already_first_or_missing_moves_nothing(decorator: ModuleType):
    assert decorator.background_move(sessions("background", "moto")) is None
    assert decorator.background_move(sessions("moto", "widgets")) is None
    assert decorator.background_move([]) is None


def test_driver_window_is_never_relabelled(decorator: ModuleType):
    calls: list[tuple[str, ...]] = []
    original = decorator.rex
    decorator.rex = lambda *args, **kwargs: calls.append(args) or ""
    try:
        deco = decorator.Decorator()
        deco.driver_block = "block:d"
        worker = decorator.Worker(
            name="driver", block_id="block:d", window_id="w1", task={}, block={}
        )
        deco.label(worker)
        assert calls == []
        deco.driver_block = "block:other"
        deco.label(worker)
        assert calls and calls[0][:2] == ("window", "rename")
    finally:
        decorator.rex = original
