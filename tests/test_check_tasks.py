import sys
from pathlib import Path

import pytest

from eval import check_tasks
from eval.check_tasks import EXPECTED, validate

PLACEHOLDER = "placeholder task text that is never printed"
V5_SCRIPT = "'''\n//@version=5\nplot(close)\n'''"
V6_SCRIPT = "'''\n//@version=6\nplot(close)\n'''"
# TOML values for the fields each category needs. Tests replace one value at a time.
FIELDS = {
    "generate": {"must_call": "['plot']", "must_not_match": r"['\btransp\s*=']"},
    "fix": {"input_code": V5_SCRIPT, "reference_code": V6_SCRIPT, "must_call": "['plot']", "must_not_match": "[]"},
    "error": {
        "input_code": V6_SCRIPT,
        "error_text": f"'{PLACEHOLDER}'",
        "reference_code": V6_SCRIPT,
        "must_call": "['plot']",
        "must_not_match": "[]",
    },
    "lookup": {"gold_symbols": "['plot']", "facts": f"['{PLACEHOLDER}']"},
    "trap": {"facts": f"['{PLACEHOLDER}']"},
}


def task_toml(category: str, number: int, split: str, /, **changes: str | None) -> str:
    """A placeholder task; each keyword replaces a field's TOML value, or removes the field when None."""
    fields = {
        "id": f"'{category}-{number:03d}'",
        "category": f"'{category}'",
        "split": f"'{split}'",
        "question": f"'{PLACEHOLDER}'",
    }
    fields |= FIELDS[category] | changes
    return "".join(f"{name} = {value}\n" for name, value in fields.items() if value is not None)


def write_tasks(root: Path) -> Path:
    """A synthetic benchmark with the counts of BLUEPRINT 13.1, numbered across both splits."""
    for category, counts in EXPECTED.items():
        number = 0
        for split in ("dev", "test"):
            (root / split).mkdir(parents=True, exist_ok=True)
            for _ in range(counts[split]):
                number += 1
                text = task_toml(category, number, split)
                (root / split / f"{category}-{number:03d}.toml").write_text(text, encoding="utf-8")
    return root


@pytest.fixture
def golden(tmp_path: Path) -> Path:
    return write_tasks(tmp_path / "golden")


def rewrite(golden: Path, name: str, **changes: str | None) -> list[str]:
    """Rewrite dev/<name>.toml with `changes` and return the problems found."""
    category, number = name.rsplit("-", 1)
    (golden / "dev" / f"{name}.toml").write_text(task_toml(category, int(number), "dev", **changes), encoding="utf-8")
    return validate(golden)


def test_a_complete_benchmark_is_valid(golden: Path) -> None:
    assert validate(golden) == []
    assert validate(golden, ("dev",)) == []


def test_the_dev_check_never_opens_a_test_task(golden: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (golden / "test" / "trap-010.toml").write_text("not = [valid", encoding="utf-8")
    opened = []
    read_text = Path.read_text

    def recording_read_text(path: Path, *args: object, **kwargs: object) -> str:
        opened.append(path)
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", recording_read_text)
    assert validate(golden, ("dev",)) == []
    assert len(opened) == 30
    assert all(path.parent.name == "dev" for path in opened)


@pytest.mark.parametrize(
    ("name", "changes", "problem"),
    [
        ("generate-001", {"question": "''"}, "question is empty"),
        ("generate-001", {"question": None}, "question is missing or is not a string"),
        ("generate-001", {"question": "['x']"}, "question is missing or is not a string"),
        ("generate-001", {"must_call": "[]"}, "must_call is empty"),
        ("generate-001", {"must_call": "'plot'"}, "must_call is missing or is not a list"),
        ("generate-001", {"must_call": "['plot()']"}, "must_call item 1 is not a function name such as ta.sma"),
        ("generate-001", {"must_not_match": "['(']"}, "must_not_match item 1 is not a valid regular expression"),
        (
            "generate-001",
            {"must_not_match": "['a{9999999999}']"},
            "must_not_match item 1 is not a valid regular expression",
        ),
        ("generate-001", {"must_not_match": "['(?u)(?a)']"}, "must_not_match item 1 is not a valid regular expression"),
        ("generate-001", {"must_not_match": "[1]"}, "must_not_match must hold non-empty strings only"),
        ("generate-001", {"notes": "'x'"}, "fields outside the schema: notes"),
        ("generate-001", {"split": "'test'"}, "split must be dev, the folder the file is in"),
        ("generate-001", {"id": "'generate-1'"}, "id and file name must both be generate-NNN, such as generate-001"),
        ("generate-001", {"id": "5"}, "id and file name must both be generate-NNN, such as generate-001"),
        ("generate-001", {"category": "['generate']"}, "category must be generate, fix, error, lookup or trap"),
        ("fix-001", {"reference_code": None}, "reference_code is missing or is not a string"),
        ("error-001", {"error_text": "'   '"}, "error_text is empty"),
        ("lookup-001", {"gold_symbols": "[]"}, "gold_symbols is empty"),
        ("lookup-001", {"facts": "[]"}, "facts is empty"),
        ("trap-001", {"facts": "['']"}, "facts must hold non-empty strings only"),
    ],
)
def test_a_malformed_field_is_named(golden: Path, name: str, changes: dict[str, str | None], problem: str) -> None:
    assert f"dev/{name}.toml: {problem}" in rewrite(golden, name, **changes)


@pytest.mark.parametrize(
    ("name", "field", "code", "version"),
    [
        ("fix-001", "input_code", V6_SCRIPT, "5"),
        ("fix-001", "reference_code", V5_SCRIPT, "6"),
        ("error-001", "input_code", "'''\nplot(close)\n'''", "6"),
        ("error-001", "reference_code", "'''\nlabel = \"//@version=6\"\nplot(close)\n'''", "6"),
        ("error-001", "reference_code", "'''\n// written for //@version=6\nplot(close)\n'''", "6"),
        ("error-001", "reference_code", "'''\n//@version=6\n//@version=6\nplot(close)\n'''", "6"),
        ("error-001", "reference_code", "'''\n//@version=6 or later\nplot(close)\n'''", "6"),
    ],
    ids=["v6 fix input", "v5 fix reference", "none", "only in a string", "only in a comment", "twice", "extra text"],
)
def test_each_script_needs_its_own_version_annotation(
    golden: Path, name: str, field: str, code: str, version: str
) -> None:
    problem = f"dev/{name}.toml: {field} needs exactly one //@version={version} annotation"
    assert problem in rewrite(golden, name, **{field: code})


def test_an_id_needs_ascii_digits(golden: Path) -> None:
    name = "trap-١٢٣"
    (golden / "dev" / f"{name}.toml").write_text(task_toml("trap", 1, "dev", id=f"'{name}'"), encoding="utf-8")
    assert f"dev/{name}.toml: id and file name must both be trap-NNN, such as trap-001" in validate(golden)


def test_a_spaced_annotation_counts_as_it_does_for_the_checker(golden: Path) -> None:
    assert rewrite(golden, "fix-001", reference_code="'''\n// @version = 6\nplot(close)\n'''") == []


def test_files_outside_the_layout_are_named(golden: Path) -> None:
    (golden / "trap-001.toml").write_text("", encoding="utf-8")
    (golden / "dev" / "notes.txt").write_text("", encoding="utf-8")
    (golden / "dev" / "extra").mkdir()
    (golden / "dev" / "fix-099.toml").write_bytes(b"\xff\xfe")
    (golden / "dev" / "fix-098.toml").write_text("question = 'unclosed", encoding="utf-8")
    (golden / "dev" / "fix-097.toml").write_text("x = " + "[" * 3000 + "]" * 3000, encoding="utf-8")
    (golden / "dev" / "fix-096.toml").write_text("x = " + "9" * 5000, encoding="utf-8")
    problems = validate(golden)
    assert "trap-001.toml: only dev/ and test/ belong here" in problems
    assert "dev/notes.txt: not a task file; the lock covers .toml task files only" in problems
    assert "dev/extra: not a task file; the lock covers .toml task files only" in problems
    assert "dev/fix-099.toml: not UTF-8" in problems
    assert any(problem.startswith("dev/fix-098.toml: not valid TOML (") for problem in problems)
    assert "dev/fix-097.toml: not valid TOML (nested too deeply)" in problems
    assert "dev/fix-096.toml: not valid TOML" in problems


@pytest.mark.parametrize(
    ("check", "name", "problem"),
    [
        ("is_symlink", "dev", "dev/ is a link; it must be a real folder"),
        ("is_junction", "dev", "dev/ is a link; it must be a real folder"),
        ("is_symlink", "fix-001.toml", "dev/fix-001.toml: not a task file; the lock covers .toml task files only"),
    ],
)
def test_links_are_not_followed(
    golden: Path, monkeypatch: pytest.MonkeyPatch, check: str, name: str, problem: str
) -> None:
    monkeypatch.setattr(Path, check, lambda path: path.name == name)
    assert problem in validate(golden, ("dev",))


def test_counts_and_duplicate_ids_are_checked(golden: Path) -> None:
    (golden / "dev" / "trap-005.toml").unlink()
    (golden / "test" / "generate-001.toml").write_text(task_toml("generate", 1, "test"), encoding="utf-8")
    problems = validate(golden)
    assert "dev/ has 4 trap tasks; it needs 5" in problems
    assert "test/ has 13 generate tasks; it needs 12" in problems
    assert "id generate-001 is used by 2 files" in problems


def test_missing_folders_and_an_empty_benchmark_are_invalid(tmp_path: Path) -> None:
    assert validate(tmp_path / "golden") == ["golden/ does not exist, so there are no tasks"]
    (tmp_path / "golden").mkdir()
    problems = validate(tmp_path / "golden")
    assert problems[:2] == ["dev/ does not exist", "test/ does not exist"]
    assert "dev/ has 0 generate tasks; it needs 8" in problems
    assert validate(tmp_path / "golden", ("dev",))[0] == "dev/ does not exist"


def test_messages_never_quote_a_task(golden: Path) -> None:
    rewrite(golden, "fix-001", must_not_match="['(']", reference_code=f"'''\n// {PLACEHOLDER}\n'''")
    (golden / "dev" / "fix-002.toml").write_text(f"question = '{PLACEHOLDER}\n", encoding="utf-8")
    (golden / "dev" / "fix-003.toml").write_text(f'["{PLACEHOLDER}"]\n["{PLACEHOLDER}"]\n', encoding="utf-8")
    rewrite(golden, "generate-001", id=f"'{PLACEHOLDER}'")
    rewrite(golden, "lookup-002", **{f'"{PLACEHOLDER}"': "'x'"})
    problems = rewrite(golden, "generate-002", id=f"'{PLACEHOLDER}'")
    assert "dev/lookup-002.toml: fields outside the schema: a quoted key" in problems
    assert len(problems) >= 7
    assert PLACEHOLDER not in "\n".join(problems)


@pytest.mark.parametrize(
    ("arguments", "summary"), [(["--dev"], "30 task files in dev/"), ([], "70 task files in dev/ and test/")]
)
def test_the_command_reports_structure_only(
    golden: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    arguments: list[str],
    summary: str,
) -> None:
    monkeypatch.setattr(check_tasks, "GOLDEN_DIR", golden)
    monkeypatch.setattr(sys, "argv", ["check_tasks", *arguments])
    assert check_tasks.main() == 0
    printed = capsys.readouterr().out
    assert f"{summary} are structurally valid." in printed
    assert "does not show that any script compiles" in printed


def test_the_command_fails_without_printing_task_text(
    golden: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (golden / "dev" / "lookup-001.toml").write_text(task_toml("lookup", 1, "dev", facts="[]"), encoding="utf-8")
    monkeypatch.setattr(check_tasks, "GOLDEN_DIR", golden)
    monkeypatch.setattr(sys, "argv", ["check_tasks", "--dev"])
    assert check_tasks.main() == 1
    output = capsys.readouterr()
    assert "dev/lookup-001.toml: facts is empty" in output.err
    assert PLACEHOLDER not in output.out + output.err
