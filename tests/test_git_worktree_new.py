"""git-worktree-new creates or re-enters the branch's own worktree."""

import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "bin/git-worktree-new"


def git_environment(tmp_path: Path) -> dict[str, str]:
    environment = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "WORKTREES_DIR": str(tmp_path / "worktrees"),
    }
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        environment.pop(name, None)
    return environment


def test_rerun_seeds_missing_files_and_keeps_existing_ones(tmp_path: Path) -> None:
    environment = git_environment(tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()

    def run(*args: str) -> None:
        subprocess.run(args, cwd=repo, env=environment, capture_output=True, check=True)

    run("git", "init", "--initial-branch=main")
    run("git", "commit", "--allow-empty", "-m", "Initial commit")
    (repo / ".claude").mkdir()
    (repo / "sub").mkdir()
    (repo / ".env").write_text("root\n")
    (repo / "sub/.envrc").write_text("root\n")
    (repo / "sub/CLAUDE.local.md").write_text("root\n")
    (repo / ".claude/settings.local.json").write_text('{"source": "root"}\n')

    # A tag named like the branch must not stop the branch re-entering its worktree.
    run("git", "tag", "topic")
    run(str(SCRIPT), "topic")
    worktree = tmp_path / "worktrees/repo/topic"
    assert (worktree / "sub/.envrc").read_text() == "root\n"
    assert (worktree / "sub/CLAUDE.local.md").read_text() == "root\n"

    (worktree / ".env").write_text("edited in worktree\n")
    (worktree / ".claude/settings.local.json").write_text('{"source": "worktree"}\n')
    (repo / ".env.local").write_text("added later\n")
    run(str(SCRIPT), "topic")

    assert (worktree / ".env").read_text() == "edited in worktree\n"
    assert (worktree / ".claude/settings.local.json").read_text() == (
        '{"source": "worktree"}\n'
    )
    assert (worktree / ".env.local").read_text() == "added later\n"


def test_refuses_a_worktree_folder_that_holds_another_branch(tmp_path: Path) -> None:
    environment = git_environment(tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()

    def run(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            args, cwd=repo, env=environment, capture_output=True, text=True
        )

    run("git", "init", "--initial-branch=main")
    run("git", "commit", "--allow-empty", "-m", "Initial commit")
    assert run(str(SCRIPT), "feat/x").returncode == 0

    # feat-x has the same folder name as feat/x.
    result = run(str(SCRIPT), "feat-x")

    assert result.returncode != 0
    assert result.stdout == ""
    assert run("git", "branch", "--list", "feat-x").stdout == ""
