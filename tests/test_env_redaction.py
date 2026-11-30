"""The sandbox env and printenv shims never print a secret in the clear."""

import os
import subprocess
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parents[1] / "bin"
SECRET = "supersecret1234"


def run(program: str, *args: str) -> subprocess.CompletedProcess[str]:
    environment = {**os.environ, "SANDBOX": "1", "DEMO_TOKEN": SECRET}
    return subprocess.run(
        [str(BIN / program), *args],
        capture_output=True,
        env=environment,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["-uFOO"],
        ["-0uFOO"],
        ["-v"],
        ["--deb"],
        ["--nu"],
        ["--ignore-sig=INT"],
        ["--list-signal-handling"],
        ["A-B=1"],
        ["--", "A=1"],
    ],
)
def test_env_redacts_every_printing_form(args: list[str]):
    result = run("env", *args)
    assert result.returncode == 0
    assert SECRET not in result.stdout
    assert "DEMO_TOKEN=REDACTED_1234" in result.stdout.replace("\0", "\n")


@pytest.mark.parametrize("args", [["--nu", "DEMO_TOKEN"], ["-0", "DEMO_TOKEN"], []])
def test_printenv_redacts_every_printing_form(args: list[str]):
    result = run("printenv", *args)
    assert result.returncode == 0
    assert SECRET not in result.stdout
    assert "REDACTED_1234" in result.stdout


def test_env_still_runs_commands_with_the_real_environment():
    result = run("env", "-uFOO", "sh", "-c", 'printf %s "$DEMO_TOKEN"')
    assert result.stdout == SECRET
