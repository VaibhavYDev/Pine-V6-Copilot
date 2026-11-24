import shutil
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from test_check_tasks import PLACEHOLDER, task_toml, write_tasks

from eval import freeze
from eval.freeze import check_lock, check_public_lock, hash_tasks, write_lock


def freeze_two_tasks(tmp_path: Path) -> tuple[Path, Path]:
    golden = tmp_path / "golden"
    golden.mkdir()
    (golden / "a.toml").write_bytes(b'id = "a"\n')
    (golden / "b.toml").write_bytes(b'id = "b"\n')
    lock = tmp_path / "golden.lock"
    write_lock(golden, lock)
    return golden, lock


def test_matching_lock_passes(tmp_path: Path) -> None:
    golden, lock = freeze_two_tasks(tmp_path)
    assert check_lock(golden, lock) == []


def test_changed_task_fails(tmp_path: Path) -> None:
    golden, lock = freeze_two_tasks(tmp_path)
    (golden / "a.toml").write_bytes(b'id = "edited"\n')
    assert check_lock(golden, lock) == ["changed: a.toml"]


def test_added_task_fails(tmp_path: Path) -> None:
    golden, lock = freeze_two_tasks(tmp_path)
    (golden / "c.toml").write_bytes(b'id = "c"\n')
    assert check_lock(golden, lock) == ["added: c.toml"]


def test_removed_task_fails(tmp_path: Path) -> None:
    golden, lock = freeze_two_tasks(tmp_path)
    (golden / "b.toml").unlink()
    assert check_lock(golden, lock) == ["missing: b.toml"]


def test_missing_lock_fails_even_without_tasks(tmp_path: Path) -> None:
    problems = check_lock(tmp_path / "golden", tmp_path / "golden.lock")
    assert len(problems) == 1
    assert "golden.lock is missing" in problems[0]


def test_an_empty_lock_freezes_nothing_and_fails(tmp_path: Path) -> None:
    lock = tmp_path / "golden.lock"
    lock.write_bytes(b"")
    problems = check_lock(tmp_path / "golden", lock)
    assert len(problems) == 1
    assert "golden.lock lists no tasks, so nothing is frozen" in problems[0]


def test_no_lock_is_written_without_tasks(tmp_path: Path) -> None:
    (tmp_path / "golden").mkdir()
    with pytest.raises(ValueError, match="an empty lock would freeze nothing"):
        write_lock(tmp_path / "golden", tmp_path / "golden.lock")
    assert not (tmp_path / "golden.lock").exists()


def test_the_owner_can_freeze_only_valid_tasks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    golden = write_tasks(tmp_path / "golden")
    lock = tmp_path / "golden.lock"
    monkeypatch.setattr(freeze, "GOLDEN_DIR", golden)
    monkeypatch.setattr(freeze, "LOCK_FILE", lock)
    monkeypatch.setattr(sys, "argv", ["freeze"])
    (golden / "dev" / "trap-005.toml").unlink()
    assert freeze.main() == 1
    assert "dev/ has 4 trap tasks; it needs 5" in capsys.readouterr().err
    assert not lock.exists()
    write_tasks(golden)
    assert freeze.main() == 0
    assert len(lock.read_text(encoding="utf-8").splitlines()) == 70
    assert check_lock(golden, lock) == []


def test_crlf_and_lf_tasks_hash_the_same(tmp_path: Path) -> None:
    (tmp_path / "lf").mkdir()
    (tmp_path / "crlf").mkdir()
    (tmp_path / "lf" / "a.toml").write_bytes(b'id = "a"\nquestion = "q"\n')
    (tmp_path / "crlf" / "a.toml").write_bytes(b'id = "a"\r\nquestion = "q"\r\n')
    assert hash_tasks(tmp_path / "lf") == hash_tasks(tmp_path / "crlf")


def test_lock_checked_out_with_crlf_still_matches(tmp_path: Path) -> None:
    golden, lock = freeze_two_tasks(tmp_path)
    lock.write_bytes(lock.read_bytes().replace(b"\n", b"\r\n"))
    assert check_lock(golden, lock) == []


def test_files_other_than_toml_are_ignored(tmp_path: Path) -> None:
    golden, lock = freeze_two_tasks(tmp_path)
    (golden / "desktop.ini").write_bytes(b"[.ShellClassInfo]\n")
    assert check_lock(golden, lock) == []


def freeze_benchmark(tmp_path: Path) -> tuple[Path, Path]:
    """The synthetic 70-task benchmark and a lock written from it."""
    golden = write_tasks(tmp_path / "golden")
    lock = tmp_path / "golden.lock"
    write_lock(golden, lock)
    return golden, lock


def edit(path: Path) -> None:
    path.write_text(path.read_text(encoding="utf-8") + "# edited\n", encoding="utf-8")


def add_dev_task(golden: Path) -> None:
    (golden / "dev" / "trap-099.toml").write_text(task_toml("trap", 99, "dev"), encoding="utf-8")


MALFORMED = "expected a SHA-256, two spaces and a dev/ or test/ task"


def test_the_public_check_verifies_every_task_that_is_present(tmp_path: Path) -> None:
    golden, lock = freeze_benchmark(tmp_path)
    assert check_public_lock(golden, lock) == (
        [],
        [
            "golden.lock: 70 well-formed entries for dev/ and test/",
            "dev/: 30 task files verified against the lock",
            "test/: 40 task files verified against the lock",
        ],
    )


def test_only_the_public_check_accepts_absent_held_out_tasks(tmp_path: Path) -> None:
    golden, lock = freeze_benchmark(tmp_path)
    shutil.rmtree(golden / "test")
    problems, verified = check_public_lock(golden, lock)
    assert problems == []
    assert verified[1:] == [
        "dev/: 30 task files verified against the lock",
        "test/: not present here, so its 40 locked tasks were not verified",
    ]
    strict = check_lock(golden, lock)
    assert len(strict) == 40
    assert all(problem.startswith("missing: test/") for problem in strict)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda golden: (golden / "test" / "trap-010.toml").unlink(), "missing: test/trap-010.toml"),
        (lambda golden: [path.unlink() for path in (golden / "test").iterdir()], "missing: test/generate-009.toml"),
        (lambda golden: edit(golden / "test" / "fix-007.toml"), "changed: test/fix-007.toml"),
        (lambda golden: edit(golden / "dev" / "fix-001.toml"), "changed: dev/fix-001.toml"),
        (lambda golden: (golden / "dev" / "lookup-001.toml").unlink(), "missing: dev/lookup-001.toml"),
        (add_dev_task, "added: dev/trap-099.toml"),
        (lambda golden: shutil.rmtree(golden / "dev"), "dev/ does not exist"),
    ],
    ids=[
        "partial held-out",
        "empty held-out folder",
        "changed held-out",
        "changed dev",
        "missing dev",
        "added dev",
        "missing dev folder",
    ],
)
def test_the_public_check_rejects_a_changed_or_partial_benchmark(
    tmp_path: Path, change: Callable[[Path], object], problem: str
) -> None:
    golden, lock = freeze_benchmark(tmp_path)
    change(golden)
    problems, verified = check_public_lock(golden, lock)
    assert problem in problems
    split = problem.split()[1].split("/")[0]
    assert not any(note.startswith(f"{split}/") for note in verified)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda lines: [*lines, "not a lock line"], f"golden.lock line 71: {MALFORMED}"),
        (lambda lines: [*lines, lines[0]], "golden.lock lists error-001 more than once"),
        (
            lambda lines: [line.replace("test/fix-007.toml", "test/fix-001.toml") for line in lines],
            "golden.lock lists fix-001 more than once",
        ),
        (lambda lines: [lines[0][1:], *lines[1:]], f"golden.lock line 1: {MALFORMED}"),
        (lambda lines: ["g" + lines[0][1:], *lines[1:]], f"golden.lock line 1: {MALFORMED}"),
        (lambda lines: [lines[0][:64].upper() + lines[0][64:], *lines[1:]], f"golden.lock line 1: {MALFORMED}"),
        (lambda lines: [lines[0].replace("dev/", "notes/"), *lines[1:]], f"golden.lock line 1: {MALFORMED}"),
        (lambda lines: [lines[0].replace("-001", "-١٢٣"), *lines[1:]], f"golden.lock line 1: {MALFORMED}"),
        (
            lambda lines: [line for line in lines if not line.endswith("test/trap-010.toml")],
            "golden.lock lists 4 trap tasks in test/; it needs 5",
        ),
        (
            lambda lines: [line for line in lines if not line.endswith("dev/lookup-001.toml")],
            "golden.lock lists 6 lookup tasks in dev/; it needs 7",
        ),
    ],
    ids=[
        "malformed line",
        "duplicate entry",
        "same id in both splits",
        "short hash",
        "non-hex hash",
        "uppercase hash",
        "unexpected path",
        "non-ASCII digits",
        "missing entry",
        "missing dev entry",
    ],
)
def test_the_public_check_rejects_a_malformed_lock(
    tmp_path: Path, change: Callable[[list[str]], list[str]], problem: str
) -> None:
    golden, lock = freeze_benchmark(tmp_path)
    lines = lock.read_text(encoding="utf-8").splitlines()
    lock.write_text("\n".join(change(lines)) + "\n", encoding="utf-8")
    problems, verified = check_public_lock(golden, lock)
    assert problem in problems
    assert not any(note.startswith("golden.lock:") for note in verified)


def test_the_public_check_never_accepts_an_empty_or_missing_lock(tmp_path: Path) -> None:
    golden, lock = freeze_benchmark(tmp_path)
    lock.write_text("", encoding="utf-8")
    assert check_public_lock(golden, lock) == (check_lock(golden, lock), [])
    assert "lists no tasks" in check_lock(golden, lock)[0]
    lock.unlink()
    assert check_public_lock(golden, lock) == (check_lock(golden, lock), [])
    assert "is missing" in check_lock(golden, lock)[0]


def test_the_public_check_validates_the_dev_tasks(tmp_path: Path) -> None:
    golden = write_tasks(tmp_path / "golden")
    (golden / "dev" / "lookup-001.toml").write_text(task_toml("lookup", 1, "dev", facts="[]"), encoding="utf-8")
    (golden / "dev" / "notes.txt").write_text("", encoding="utf-8")
    lock = tmp_path / "golden.lock"
    write_lock(golden, lock)
    problems, _ = check_public_lock(golden, lock)
    assert "dev/lookup-001.toml: facts is empty" in problems
    assert "dev/notes.txt: not a task file; the lock covers .toml task files only" in problems


def test_public_mode_needs_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(freeze, "GOLDEN_DIR", tmp_path / "golden")
    monkeypatch.setattr(freeze, "LOCK_FILE", tmp_path / "golden.lock")
    monkeypatch.setattr(sys, "argv", ["freeze", "--public"])
    with pytest.raises(SystemExit) as stopped:
        freeze.main()
    assert stopped.value.code == 2


def test_the_public_command_says_what_it_did_not_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    golden, lock = freeze_benchmark(tmp_path)
    shutil.rmtree(golden / "test")
    monkeypatch.setattr(freeze, "GOLDEN_DIR", golden)
    monkeypatch.setattr(freeze, "LOCK_FILE", lock)
    monkeypatch.setattr(sys, "argv", ["freeze", "--check", "--public"])
    assert freeze.main() == 0
    printed = capsys.readouterr().out
    assert "test/: not present here, so its 40 locked tasks were not verified" in printed
    assert "test/: 40 task files verified" not in printed
    assert PLACEHOLDER not in printed
    monkeypatch.setattr(sys, "argv", ["freeze", "--check"])
    assert freeze.main() == 1
    edit(golden / "dev" / "fix-001.toml")
    monkeypatch.setattr(sys, "argv", ["freeze", "--check", "--public"])
    assert freeze.main() == 1
    failed = capsys.readouterr()
    assert "changed: dev/fix-001.toml" in failed.err
    assert PLACEHOLDER not in failed.out + failed.err
