import codecs
import csv
import hashlib
import shutil
import tomllib
from pathlib import Path

import pytest

from eval import heldout_transfer
from eval.check_tasks import task_problems

SECRET = "placeholder task text that must never be printed"
# The held-out IDs exactly as the drafting prompt's table lists them.
PROMPT_IDS = {"generate": range(9, 21), "fix": range(7, 16), "error": range(5, 11), "lookup": range(8, 16),
              "trap": range(6, 11)}
STEMS = [f"{category}-{number:03}" for category, numbers in PROMPT_IDS.items() for number in numbers]
ERROR_STEMS = [stem for stem in STEMS if stem.startswith("error-")]
READABLE = "outside the repository and folders Claude can read"
FILLED = "error tasks hold their recorded first compile error"


def script(version: int, role: str) -> str:
    return f"//@version={version}\n// {role}: {SECRET}\nplot(close)\n"


def task_toml(stem: str) -> str:
    """A placeholder held-out task in the format the drafting prompt asks for."""
    category = stem.split("-")[0]
    lines = [f'id = "{stem}"', f'category = "{category}"', 'split = "test"', f"question = '{SECRET}'"]
    if category in ("fix", "error"):
        lines.append(f"input_code = '''\n{script(5 if category == 'fix' else 6, 'input')}'''")
    if category == "error":
        lines.append("error_text = ''")
    if category in ("fix", "error"):
        lines.append(f"reference_code = '''\n{script(6, 'reference')}'''")
    if category in ("generate", "fix", "error"):
        lines += ["must_call = ['plot']", "must_not_match = []"]
    if category == "lookup":
        lines.append("gold_symbols = ['plot']")
    if category in ("lookup", "trap"):
        lines.append(f"facts = ['{SECRET}']")
    return "\n".join(lines) + "\n"


def file_block(name: str) -> str:
    stem, kind = name.split(".")
    return f"=== FILE: {name} ===\n" + (task_toml(stem) if kind == "toml" else script(6, "reference"))


def replies(fenced: bool = True) -> str:
    """The five replies, one per category, each in the code fence it keeps when its whole message is copied."""
    messages = []
    for category in PROMPT_IDS:
        names = []
        for stem in (stem for stem in STEMS if stem.startswith(f"{category}-")):
            names += [f"{stem}.toml", f"{stem}.pine"] if category == "generate" else [f"{stem}.toml"]
        messages.append("".join(file_block(name) for name in names))
    return "".join(f"```text\n{message}```\n" if fenced else message for message in messages)


def run(*args: object) -> int:
    return heldout_transfer.main([str(arg) for arg in args])


def printed(capsys) -> str:
    output = capsys.readouterr()
    assert SECRET not in output.out + output.err
    return output.out + output.err


def test_the_held_out_ids_are_the_ones_the_drafting_prompt_lists():
    assert len(STEMS) == 40
    assert heldout_transfer.heldout_ids() == set(STEMS)


@pytest.mark.parametrize("raw_bytes", [
    replies().encode("utf-8"),
    codecs.BOM_UTF8 + replies(fenced=False).replace("\n", "\r\n").encode("utf-8"),
], ids=["fenced", "unfenced with a byte-order mark and CRLF"])
def test_split_writes_every_task_and_script_exactly_without_printing_them(tmp_path, capsys, raw_bytes):
    raw = tmp_path / "raw.txt"
    raw.write_bytes(raw_bytes)
    staging = tmp_path / "staging"
    assert run("split", raw, staging) == 0
    output = printed(capsys)
    assert "generate 12 of 12, fix 9 of 9, error 6 of 6, lookup 8 of 8, trap 5 of 5" in output
    assert "No problems found. The 6 error tasks keep error_text = ''" in output
    scripts = staging / "scripts"
    assert len(list(scripts.iterdir())) == 42
    for stem in STEMS:
        text = (staging / "test" / f"{stem}.toml").read_bytes()
        assert text == task_toml(stem).encode()
        task = tomllib.loads(text.decode())
        if stem.startswith("generate-"):
            assert (scripts / f"{stem}.reference.pine").read_bytes() == script(6, "reference").encode()
        elif stem.startswith(("fix-", "error-")):
            assert (scripts / f"{stem}.input.pine").read_bytes() == task["input_code"].encode()
            assert (scripts / f"{stem}.reference.pine").read_bytes() == task["reference_code"].encode()


def test_split_refuses_a_staging_folder_that_is_not_empty(tmp_path, capsys):
    raw = tmp_path / "raw.txt"
    raw.write_text(replies(), encoding="utf-8")
    staging = tmp_path / "staging"
    staging.mkdir()
    (staging / "earlier.toml").write_text("kept", encoding="utf-8")
    assert run("split", raw, staging) == 1
    assert [path.name for path in staging.iterdir()] == ["earlier.toml"]
    assert "must be new or empty" in printed(capsys)


@pytest.mark.parametrize("folder", [
    "claude", ".claude", "Google Drive", "My Drive", "Shared drives", "Other computers",
])
def test_split_refuses_folders_claude_code_can_read(tmp_path, capsys, folder):
    readable = tmp_path / folder
    readable.mkdir()
    (readable / "raw.txt").write_text(replies(), encoding="utf-8")
    (tmp_path / "raw.txt").write_text(replies(), encoding="utf-8")
    assert run("split", tmp_path / "raw.txt", readable / "staging") == 1
    assert run("split", readable / "raw.txt", tmp_path / "staging") == 1
    assert not (readable / "staging").exists() and not (tmp_path / "staging").exists()
    assert printed(capsys).count(READABLE) == 2


def test_split_refuses_the_repository(tmp_path, capsys):
    (tmp_path / "raw.txt").write_text(replies(), encoding="utf-8")
    staging = heldout_transfer.REPO / "heldout-staging"
    assert run("split", tmp_path / "raw.txt", staging) == 1
    assert run("split", heldout_transfer.REPO / "raw.txt", tmp_path / "staging") == 1
    assert not staging.exists() and not (tmp_path / "staging").exists()
    assert printed(capsys).count(READABLE) == 2


def test_split_refuses_replies_that_are_not_utf8(tmp_path, capsys):
    raw = tmp_path / "raw.txt"
    raw.write_bytes(replies().encode("utf-16"))
    assert run("split", raw, tmp_path / "staging") == 1
    assert not (tmp_path / "staging").exists()
    assert "not UTF-8" in printed(capsys)


# Each case replaces the first occurrence of some text in the replies and names the problem that must be reported.
UNSAFE = [
    pytest.param("trap-010.toml ===", "trap-010.toml", "malformed header", id="malformed header"),
    pytest.param("=== FILE: trap-010", "  === FILE: trap-010", "malformed header", id="indented header"),
    pytest.param("\n=== FILE: trap-010", " === FILE: trap-010", "malformed header", id="header joined to a line"),
    pytest.param("=== FILE: generate-010.toml", "  === FILE: trap-006.toml ===\n=== FILE: generate-010.toml",
                 "malformed header", id="header indented inside a script"),
    pytest.param("FILE: lookup-008.toml", "FILE: ../lookup-008.toml", "malformed header", id="path in a header"),
    pytest.param("=== FILE: trap-007.toml", "=== FILE: trap-006.toml ===\nid = 'trap-006'\n=== FILE: trap-007.toml",
                 "trap-006.toml: appears more than once", id="duplicate block"),
    pytest.param("=== FILE: trap-006.toml", file_block("trap-001.toml") + "=== FILE: trap-006.toml",
                 "trap-001.toml: not a held-out task ID", id="dev ID"),
    pytest.param("=== FILE: fix-008.toml", file_block("fix-007.pine") + "=== FILE: fix-008.toml",
                 "fix-007.pine: a script block is accepted only for a generate task", id="script for a fix task"),
    pytest.param(file_block("lookup-015.toml"), "", "missing: lookup-015.toml", id="missing task"),
    pytest.param(file_block("generate-020.pine"), "", "missing: generate-020.pine", id="missing generate script"),
    pytest.param(task_toml("trap-007"), "", "trap-007.toml: empty, or a code fence before its content",
                 id="empty block"),
    pytest.param("```\n", "```\nType next for the fix tasks.\n", "generate-020.pine: text after a code fence",
                 id="text after a code fence"),
    pytest.param("generate-009.pine ===\n", "generate-009.pine ===\n```\n",
                 "generate-009.pine: text after a code fence", id="code fence inside a block"),
    pytest.param("question = '", "question = '''", "generate-009.toml: not valid TOML", id="invalid TOML"),
    pytest.param("must_call = ['plot']\n", "", "generate-009.toml: must_call is missing", id="missing field"),
    pytest.param("error_text = ''", "error_text = ' '", "error-005.toml: error_text is empty", id="blank error_text"),
    pytest.param("error_text = ''", f"error_text = '{SECRET}'", "error-005.toml: error_text must be ''",
                 id="drafted error_text"),
    pytest.param("error_text = ''", "error_text = ''  # filled in later",
                 "error-005.toml: the errors command needs exactly one line reading error_text = ''",
                 id="commented placeholder"),
    pytest.param("//@version=6\n// input:", "//@version=6\nerror_text = \"\"\n// input:",
                 "error-005.toml: the errors command needs exactly one line reading error_text = ''",
                 id="placeholder line inside a script"),
]


@pytest.mark.parametrize(("old", "new", "problem"), UNSAFE)
def test_split_writes_nothing_when_the_replies_are_unsafe(tmp_path, capsys, old, new, problem):
    text = replies()
    assert old in text
    raw = tmp_path / "raw.txt"
    raw.write_text(text.replace(old, new, 1), encoding="utf-8")
    staging = tmp_path / "staging"
    assert run("split", raw, staging) == 1
    assert not staging.exists()
    output = printed(capsys)
    assert "Nothing was written" in output and problem in output


def staged(tmp_path: Path) -> Path:
    raw = tmp_path / "raw.txt"
    raw.write_text(replies(), encoding="utf-8")
    staging = tmp_path / "staging"
    assert run("split", raw, staging) == 0
    return staging


def result(staging: Path, stem: str, message: str, compiled: str = "n") -> dict[str, str]:
    """A results row as the owner's compile loop records it."""
    path = staging / "scripts" / f"{stem}.input.pine"
    return {"script": path.name, "expected": "FAIL", "compiled": compiled, "first_error": message,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "checked_on": "2026-11-27"}


def results_file(path: Path, rows: list[dict[str, str]]) -> Path:
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, ["script", "expected", "compiled", "first_error", "sha256", "checked_on"])
        writer.writeheader()
        writer.writerows(rows)
    return path


def error_tasks(staging: Path) -> dict[str, bytes]:
    return {path.stem: path.read_bytes() for path in (staging / "test").glob("error-*.toml")}


def test_errors_copies_each_recorded_first_error_exactly(tmp_path, capsys):
    staging = staged(tmp_path)
    messages = {stem: f"{SECRET} {stem}" for stem in ERROR_STEMS}
    messages["error-008"] = f"{SECRET} on one line\nand on the next"
    messages["error-009"] = f'{SECRET} with a back\\slash and "double" quotes'
    messages["error-010"] = f"{SECRET} with 'single' and \"double\" quotes"
    rows = [result(staging, stem, message) for stem, message in messages.items()]
    rows[0]["sha256"] = rows[0]["sha256"].upper()
    rows[1]["compiled"] = "no"
    # The same result recorded twice, once with spaces and capitals, is not a conflict.
    rows.append(rows[2] | {"script": f" {rows[2]['script']} ", "compiled": " N "})
    assert run("errors", staging, results_file(tmp_path / "results.csv", rows)) == 0
    assert f"6 of 6 {FILLED}" in printed(capsys)
    for stem, message in messages.items():
        task = tomllib.loads((staging / "test" / f"{stem}.toml").read_text(encoding="utf-8"))
        assert task == tomllib.loads(task_toml(stem)) | {"error_text": message}
        assert task_problems(task, stem, "test") == []


def test_errors_leaves_tasks_it_cannot_fill_exactly_unchanged(tmp_path, capsys):
    staging = staged(tmp_path)
    rows = [
        result(staging, "error-005", f"{SECRET} for the script before it changed"),
        result(staging, "error-007", f"{SECRET} first reading"),
        result(staging, "error-007", f"{SECRET} second reading"),
        result(staging, "error-008", f"{SECRET} for the compiled script"),
        result(staging, "error-009", "", compiled="y"),
        result(staging, "error-010", f"{SECRET} with a control character \x7f"),
    ]
    changed = staging / "scripts" / "error-005.input.pine"
    changed.write_text(script(6, "changed input"), encoding="utf-8", newline="\n")
    edited = staging / "test" / "error-008.toml"
    text = edited.read_text(encoding="utf-8").replace("// input:", "// edited input:")
    edited.write_text(text, encoding="utf-8", newline="\n")
    before = error_tasks(staging)
    assert run("errors", staging, results_file(tmp_path / "results.csv", rows)) == 1
    output = printed(capsys)
    assert f"0 of 6 {FILLED}" in output
    assert "error-005: no recorded result matches the input script's current content" in output
    assert "error-006: no recorded compile result" in output
    assert "error-007: conflicting compile results for the same script" in output
    assert "error-008: input_code no longer matches the compiled input script" in output
    assert "error-009: no recorded compile error for its input script" in output
    assert "error-010: the error could not be written exactly" in output
    assert error_tasks(staging) == before


def test_errors_reports_unreadable_and_missing_inputs_and_carries_on(tmp_path, capsys):
    staging = staged(tmp_path)
    utf16 = staging / "scripts" / "error-005.input.pine"
    utf16.write_bytes(utf16.read_text(encoding="utf-8").encode("utf-16"))
    stems = ("error-005", "error-008", "error-009", "error-010")
    results = results_file(tmp_path / "results.csv", [result(staging, stem, f"{SECRET} {stem}") for stem in stems])
    with results.open("a", encoding="utf-8", newline="") as file:
        file.write("error-006.input.pine\r\n")
    (staging / "test" / "error-007.toml").unlink()
    (staging / "scripts" / "error-008.input.pine").unlink()
    assert run("errors", staging, results) == 1
    output = printed(capsys)
    assert f"2 of 6 {FILLED}" in output
    assert "error-005: the input script is not UTF-8" in output
    assert "error-006: no recorded result matches the input script's current content" in output
    assert "error-007: no task file" in output
    assert "error-008: no input script" in output


def test_errors_can_run_again_and_never_overwrites_other_text(tmp_path, capsys):
    staging = staged(tmp_path)
    rows = [result(staging, stem, f"{SECRET} {stem}") for stem in ERROR_STEMS]
    results = results_file(tmp_path / "results.csv", rows)
    assert run("errors", staging, results) == 0
    filled = error_tasks(staging)
    assert run("errors", staging, results) == 0
    assert error_tasks(staging) == filled
    (staging / "test" / "error-005.toml").write_text(f"question = '''{SECRET}\n", encoding="utf-8")
    rows[1]["first_error"] = f"{SECRET} recorded again in other words"
    before = error_tasks(staging)
    assert run("errors", staging, results_file(tmp_path / "again.csv", rows)) == 1
    output = printed(capsys)
    assert output.count(f"6 of 6 {FILLED}") == 2 and f"4 of 6 {FILLED}" in output
    assert "error-005: not valid TOML" in output
    assert "error-006: error_text is not the empty placeholder" in output
    assert error_tasks(staging) == before


def test_errors_never_writes_a_task_file_that_resolves_into_a_readable_folder(tmp_path, capsys, monkeypatch):
    staging = staged(tmp_path)
    rows = [result(staging, stem, f"{SECRET} {stem}") for stem in ERROR_STEMS]
    results = results_file(tmp_path / "results.csv", rows)
    before = error_tasks(staging)
    monkeypatch.setattr(heldout_transfer, "readable_by_claude", lambda path: path.suffix == ".toml")
    assert run("errors", staging, results) == 1
    assert printed(capsys).count("resolves into a folder Claude can read") == 6
    assert error_tasks(staging) == before


def test_errors_refuses_readable_folders_and_unusable_results(tmp_path, capsys):
    staging = staged(tmp_path)
    results = results_file(tmp_path / "results.csv", [result(staging, "error-005", f"{SECRET} message")])
    readable = tmp_path / "claude"
    shutil.copytree(staging, readable / "staging")
    shutil.copy(results, readable / "results.csv")
    (tmp_path / "columns.csv").write_text("script,compiled,first_error\n", encoding="utf-8")
    (tmp_path / "utf16.csv").write_bytes("script,compiled,first_error,sha256\n".encode("utf-16"))
    assert run("errors", readable / "staging", results) == 1
    assert run("errors", staging, readable / "results.csv") == 1
    assert run("errors", staging, tmp_path / "columns.csv") == 1
    assert run("errors", staging, tmp_path / "utf16.csv") == 1
    assert run("errors", staging, tmp_path / "missing.csv") == 1
    output = printed(capsys)
    assert output.count(READABLE) == 2
    assert "needs the columns" in output and "not a UTF-8 CSV file" in output and "does not exist" in output
    assert error_tasks(readable / "staging") == error_tasks(staging)
    assert b"error_text = ''" in error_tasks(staging)["error-005"]
