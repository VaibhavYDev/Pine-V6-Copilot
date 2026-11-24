import json
import subprocess
import sys
from pathlib import Path

import pytest

GUARD = Path(__file__).resolve().parents[1] / ".claude" / "hooks" / "protect_golden.py"


def guard_exit_code(command: str) -> int:
    return tool_guard_exit_code("Bash", {"command": command})


def tool_guard_exit_code(tool_name: str, tool_input: dict[str, str]) -> int:
    payload = json.dumps({"tool_name": tool_name, "tool_input": tool_input})
    return subprocess.run([sys.executable, str(GUARD)], input=payload, capture_output=True, text=True).returncode


@pytest.mark.parametrize(
    "command",
    [
        "rm eval/golden/t-001.toml",
        "rm eval//golden/t-001.toml",
        "cat labels//pine_editor.csv",
        "rm eval/./golden/t-001.toml",
        "rm eval/.//./golden/t-001.toml",
        "Remove-Item EVAL\\GOLDEN\\t-001.toml",
        "del .\\eval\\.\\golden\\t-001.toml",
        'cat "labels\\\\pine_editor.csv"',
        "python -m eval.freeze",
        "python -m eval.check_tasks",
        "python eval/freeze.py",
        "python eval\\check_tasks.py",
        "python -m eval.freeze --check && python -m eval.freeze",
        "python -m eval.check_tasks --dev; python -m eval.check_tasks",
        "python -m eval.freeze  # --check",
        "cd eval && cat golden/test/fix-007.toml",
        "py -m eval.freeze",
        "py eval\\freeze.py",
        "C:\\Windows\\py.exe -m eval.check_tasks",
        "echo $(py -m eval.freeze)",
    ],
)
def test_guard_blocks_ground_truth_paths_and_refreeze(command: str) -> None:
    assert guard_exit_code(command) == 2


@pytest.mark.parametrize(
    "command",
    [
        "python -m eval.freeze --check",
        ".venv/Scripts/python -m eval.freeze --check",
        "python -m eval.check_tasks --dev",
        "python eval/check_tasks.py --dev",
        "python -m pytest -q tests/test_freeze.py tests/test_check_tasks.py",
        "py -m eval.freeze --check",
        "py -m eval.check_tasks --dev",
        "git diff tests/test_freeze.py eval/freeze.py",
        "git diff eval/freeze.py",
        "pytest -q",
        "ruff check .",
        "git status",
        "docker compose ps",
    ],
)
def test_guard_allows_ordinary_commands(command: str) -> None:
    assert guard_exit_code(command) == 0


@pytest.mark.parametrize(
    ("tool_name", "tool_input"),
    [
        ("Read", {"file_path": "C:\\repo\\eval\\golden\\test\\generate-009.toml"}),
        ("Read", {"file_path": "/repo/EVAL//golden/./test/trap-006.toml"}),
        ("Grep", {"pattern": "plot", "path": "eval/golden/test"}),
        ("Grep", {"pattern": "plot", "glob": "eval/golden/test/*.toml"}),
        ("Glob", {"pattern": "eval/golden/test/**"}),
        ("Glob", {"pattern": "*.toml", "path": "C:\\repo\\eval\\golden\\test"}),
        ("Read", {"file_path": "C:\\repo\\eval\\golden\\dev\\..\\test\\fix-007.toml"}),
        ("Grep", {"pattern": "plot", "path": "eval/golden"}),
        ("Grep", {"pattern": "plot", "path": "eval", "glob": "golden/test/*.toml"}),
        ("Glob", {"pattern": "eval/golden/t*/*.toml"}),
        ("Glob", {"pattern": "../test/*.toml", "path": "eval/golden/dev"}),
        ("Grep", {"pattern": "plot", "glob": "**/golden/test/*.toml"}),
    ],
)
def test_guard_blocks_file_tools_on_held_out_tasks(tool_name: str, tool_input: dict[str, str]) -> None:
    assert tool_guard_exit_code(tool_name, tool_input) == 2


@pytest.mark.parametrize(
    ("tool_name", "tool_input"),
    [
        ("Read", {"file_path": "C:\\repo\\eval\\golden\\dev\\generate-001.toml"}),
        ("Read", {"file_path": "C:\\repo\\eval\\freeze.py"}),
        ("Grep", {"pattern": "eval/golden/test", "path": "eval/freeze.py"}),
        ("Grep", {"pattern": "plot", "path": "eval/golden/dev", "glob": "*.toml"}),
        ("Read", {"file_path": "C:\\repo\\eval\\golden.lock"}),
        ("Glob", {"pattern": "eval/*.py"}),
    ],
)
def test_guard_allows_file_tools_elsewhere(tool_name: str, tool_input: dict[str, str]) -> None:
    assert tool_guard_exit_code(tool_name, tool_input) == 0
