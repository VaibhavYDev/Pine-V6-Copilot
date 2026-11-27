"""Private staging for the held-out tasks drafted in the isolated session (BLUEPRINT 13.10).

split RAW STAGING   writes each `=== FILE: <id>.toml ===` and `=== FILE: <id>.pine ===` block of RAW to STAGING/test/
                    and STAGING/scripts/, with the fix and error scripts taken from their tasks. It writes nothing
                    unless all 40 tasks and the 12 generate scripts are present, every block is sound and every task
                    passes eval.check_tasks, with error_text = '' alone on its line. Paste each reply as its code
                    block's copy button copies it: text outside the block, such as a closing sentence copied with the
                    rendered reply, becomes part of the file above it unless a code fence separates them.
errors STAGING CSV  copies each error task's recorded first compile error into its empty error_text, using only rows
                    whose hash matches the current input script, and exits 1 unless all six then hold one. CSV is the
                    owner's compile results file, with the columns script, compiled (y or n), first_error and sha256.

Both print file names, counts and sanitized problems only, never task text, code or error messages. Both refuse the
repository and any folder named claude or .claude (Claude Code's) or Google Drive, My Drive, Shared drives or Other
computers (Google Drive's). That is a safeguard against mistakes, not a sandbox: it reads folder names only, and other
synced folders, other clones of the repository and Claude Code's extra working directories are not detected.
"""
import argparse
import csv
import hashlib
import json
import re
import sys
import tomllib
from collections import Counter
from pathlib import Path

from eval.check_tasks import EXPECTED, task_problems

REPO = Path(__file__).resolve().parents[1]
# Claude Code keeps its scratchpad and settings in folders named claude and .claude. The other four are folders of
# Google Drive, which Claude can reach through a connector.
READABLE_FOLDERS = {"claude", ".claude", "google drive", "my drive", "shared drives", "other computers"}
HEADER = re.compile(r"=== FILE: ((generate|fix|error|lookup|trap)-[0-9]{3})\.(toml|pine) ===")
TOML_POSITION = re.compile(r"\(at [^()]*\)$")
EMPTY_ERROR_TEXT = re.compile(r"""^error_text[ \t]*=[ \t]*(?:''|"")[ \t]*$""", re.M)
RESULT_COLUMNS = {"script", "compiled", "first_error", "sha256"}


def heldout_ids() -> set[str]:
    return {
        f"{category}-{number:03}"
        for category, splits in EXPECTED.items()
        for number in range(splits["dev"] + 1, splits["dev"] + splits["test"] + 1)
    }


def readable_by_claude(path: Path) -> bool:
    resolved = path.resolve()
    inside_repo = resolved == REPO or REPO in resolved.parents
    return inside_repo or any(part.lower() in READABLE_FOLDERS for part in resolved.parts)


def toml_problem(name: str, error: Exception) -> str:
    # The message can quote the text, so only its "(at line L, column C)" part is kept.
    position = TOML_POSITION.search(str(error))
    return f"{name}: not valid TOML {position.group() if position else ''}".rstrip()


def blocks(text: str) -> tuple[dict[str, str], list[str]]:
    """The content of each file block, and every problem that makes the replies unsafe to split."""
    lines_by_name: dict[str, list[str]] = {}
    problems = []
    current = None
    for number, line in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        if line.startswith("===") or "=== FILE:" in line:
            match = HEADER.fullmatch(line.rstrip())
            current = f"{match[1]}.{match[3]}" if match else None
            if current is None:
                problems.append(f"line {number}: malformed header")
            elif current in lines_by_name:
                problems.append(f"{current}: appears more than once")
                current = None
            else:
                lines_by_name[current] = []
        elif current:
            lines_by_name[current].append(line)
    contents = {}
    for name, lines in lines_by_name.items():
        # A code fence may only close a block; anything after it, or a fence before the content, is ambiguous.
        fence = next((index for index, line in enumerate(lines) if line.lstrip().startswith("```")), len(lines))
        body = "\n".join(lines[:fence]).strip("\n")
        if any(line.strip() and not line.lstrip().startswith("```") for line in lines[fence:]):
            problems.append(f"{name}: text after a code fence")
        elif not body.strip():
            problems.append(f"{name}: empty, or a code fence before its content")
        else:
            contents[name] = body + "\n"
    return contents, problems


def blocking_problems(task: dict, stem: str, text: str) -> list[str]:
    """Problems that stop a split: those eval.check_tasks reports, apart from the empty error_text placeholder."""
    problems = [problem for problem in task_problems(task, stem, "test")
                if problem != "error_text is empty" or task["error_text"] != ""]
    if stem.startswith("error-") and isinstance(task.get("error_text"), str) and task["error_text"].strip():
        # Only the owner's recorded compile error may fill it; a drafted one would be invented.
        problems.append("error_text must be '' until the errors command fills it in")
    elif stem.startswith("error-") and task.get("error_text") == "" and len(EMPTY_ERROR_TEXT.findall(text)) != 1:
        problems.append("the errors command needs exactly one line reading error_text = ''")
    return problems


def split(raw: Path, staging: Path) -> int:
    if readable_by_claude(raw) or readable_by_claude(staging):
        return refuse("keep the replies file and the staging folder outside the repository and folders Claude can read")
    if not raw.is_file():
        return refuse("the replies file does not exist")
    if staging.exists() and (not staging.is_dir() or any(staging.iterdir())):
        return refuse("the staging folder must be new or empty")
    try:
        text = raw.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return refuse("the replies file is not UTF-8; save it as UTF-8 and run this again")
    contents, problems = blocks(text)
    expected = heldout_ids()
    tasks = {}
    for name, content in sorted(contents.items()):
        stem, kind = name.split(".")
        if stem not in expected:
            problems.append(f"{name}: not a held-out task ID")
        elif kind == "pine" and not stem.startswith("generate-"):
            problems.append(f"{name}: a script block is accepted only for a generate task")
        elif kind == "toml":
            try:
                tasks[stem] = tomllib.loads(content)
            except (ValueError, RecursionError) as error:
                problems.append(toml_problem(name, error))
    present = {name.split(".")[0] for name in contents if name.endswith(".toml")}
    scripted = {name.split(".")[0] for name in contents if name.endswith(".pine")}
    problems += [f"missing: {stem}.toml" for stem in sorted(expected - present)]
    problems += [f"missing: {stem}.pine" for stem in sorted(expected - scripted) if stem.startswith("generate-")]
    problems += [f"{stem}.toml: {problem}" for stem, task in sorted(tasks.items())
                 for problem in blocking_problems(task, stem, contents[f"{stem}.toml"])]
    if problems:
        print("\n".join(["Nothing was written. Correct the replies file and run this again:", *problems]),
              file=sys.stderr)
        return 1
    (staging / "test").mkdir(parents=True)
    (staging / "scripts").mkdir()
    for name, content in contents.items():
        stem, kind = name.split(".")
        write(staging / "test" / name if kind == "toml" else staging / "scripts" / f"{stem}.reference.pine", content)
    for stem, task in tasks.items():
        if stem.startswith(("fix-", "error-")):
            write(staging / "scripts" / f"{stem}.input.pine", task["input_code"])
            write(staging / "scripts" / f"{stem}.reference.pine", task["reference_code"])
    counts = Counter(stem.split("-")[0] for stem in tasks)
    print(f"{len(tasks)} task files in {staging / 'test'}, "
          f"{sum(1 for _ in (staging / 'scripts').iterdir())} scripts in {staging / 'scripts'}")
    print(", ".join(f"{category} {counts[category]} of {splits['test']}" for category, splits in EXPECTED.items()))
    print(f"No problems found. The {counts['error']} error tasks keep error_text = '' "
          "until the errors command fills it in.")
    return 0


def register_errors(staging: Path, results: Path) -> int:
    if readable_by_claude(staging) or readable_by_claude(results):
        return refuse("keep the staging folder and the results file outside the repository and folders Claude can read")
    if not (staging / "test").is_dir() or not results.is_file():
        return refuse("the staging folder or the results file does not exist")
    try:
        with results.open(encoding="utf-8-sig", newline="") as file:
            # A short row gets empty values, so it matches no script's hash.
            reader = csv.DictReader(file, restval="")
            columns, rows = set(reader.fieldnames or []), list(reader)
    except (UnicodeDecodeError, csv.Error):
        return refuse("the results file is not a UTF-8 CSV file")
    if not RESULT_COLUMNS <= columns:
        return refuse("the results file needs the columns script, compiled, first_error and sha256")
    stems = sorted(stem for stem in heldout_ids() if stem.startswith("error-"))
    filled, notes = 0, []
    for stem in stems:
        note = register_error(staging / "test" / f"{stem}.toml", staging / "scripts" / f"{stem}.input.pine", rows)
        if note:
            notes.append(f"{stem}: {note}")
        else:
            filled += 1
    print(f"{filled} of {len(stems)} error tasks hold their recorded first compile error")
    if notes:
        print("\n".join(notes))
    return 0 if filled == len(stems) else 1


def register_error(path: Path, script: Path, rows: list[dict[str, str]]) -> str | None:
    """Fill the empty error_text with the recorded first error; return why not, or None once it holds that error."""
    if not path.is_file():
        return "no task file"
    try:
        text = path.read_text(encoding="utf-8")
        task = tomllib.loads(text)
    except (ValueError, RecursionError):
        return "not valid TOML"
    if not script.is_file():
        return "no input script"
    digest = hashlib.sha256(script.read_bytes()).hexdigest()
    recorded = [row for row in rows if row["script"].strip() == script.name]
    outcomes = {(row["compiled"].strip().lower() in ("n", "no"), row["first_error"].strip())
                for row in recorded if row["sha256"].strip().lower() == digest}
    if not outcomes:
        return ("no recorded result matches the input script's current content" if recorded
                else "no recorded compile result")
    if len(outcomes) > 1:
        return "conflicting compile results for the same script"
    [(failed, message)] = outcomes
    if not failed or not message:
        return "no recorded compile error for its input script"
    try:
        code = script.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return "the input script is not UTF-8"
    if task.get("input_code") != code:
        return "input_code no longer matches the compiled input script"
    if task.get("error_text") == message:
        return None  # filled by an earlier run
    if task.get("error_text") != "" or len(EMPTY_ERROR_TEXT.findall(text)) != 1:
        return "error_text is not the empty placeholder, so it was left as it is"
    value = f"'{message}'" if "'" not in message and message.isprintable() else json.dumps(message, ensure_ascii=False)
    updated = EMPTY_ERROR_TEXT.sub(lambda _: f"error_text = {value}", text)
    try:
        exact = tomllib.loads(updated) == task | {"error_text": message}
    except (ValueError, RecursionError):
        exact = False
    if not exact:
        return "the error could not be written exactly, so it was left as it is"
    if readable_by_claude(path):
        return "the task file resolves into a folder Claude can read, so it was left as it is"
    path.write_text(updated, encoding="utf-8", newline="\n")
    return None


def write(path: Path, text: str) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as file:
        file.write(text)


def refuse(reason: str) -> int:
    print(f"Refused: {reason}.", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Private staging for the held-out tasks. Prints names and counts.")
    commands = parser.add_subparsers(dest="command", required=True)
    split_command = commands.add_parser("split", help="split the drafting replies into task and script files")
    split_command.add_argument("raw", type=Path)
    split_command.add_argument("staging", type=Path)
    errors_command = commands.add_parser("errors", help="copy recorded first compile errors into error_text")
    errors_command.add_argument("staging", type=Path)
    errors_command.add_argument("results", type=Path)
    args = parser.parse_args(argv)
    if args.command == "split":
        return split(args.raw, args.staging)
    return register_errors(args.staging, args.results)


if __name__ == "__main__":
    sys.exit(main())
