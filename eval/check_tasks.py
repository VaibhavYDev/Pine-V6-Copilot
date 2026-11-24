import argparse
import re
import sys
import tomllib
from collections import Counter
from pathlib import Path

from checker import VERSION_COMMENT, version_comments

GOLDEN_DIR = Path(__file__).parent / "golden"
SPLITS = ("dev", "test")
# BLUEPRINT 13.1: how many tasks each category has in each split.
EXPECTED = {
    "generate": {"dev": 8, "test": 12},
    "fix": {"dev": 6, "test": 9},
    "error": {"dev": 4, "test": 6},
    "lookup": {"dev": 7, "test": 8},
    "trap": {"dev": 5, "test": 5},
}
CODE_TASK = {"must_call": list, "must_not_match": list}
# BLUEPRINT 13.2: the fields each category adds to id, category, split and question, with their TOML types.
FIELDS = {
    "generate": CODE_TASK,
    "fix": {"input_code": str, "reference_code": str} | CODE_TASK,
    "error": {"input_code": str, "error_text": str, "reference_code": str} | CODE_TASK,
    "lookup": {"gold_symbols": list, "facts": list},
    "trap": {"facts": list},
}
# A fix task starts from a v5 script; every other script in a task is v6.
VERSIONS = {
    ("fix", "input_code"): "5",
    ("fix", "reference_code"): "6",
    ("error", "input_code"): "6",
    ("error", "reference_code"): "6",
}
FUNCTION_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")


def validate(root: Path, splits: tuple[str, ...] = SPLITS) -> list[str]:
    """Problems with the task files in `splits`. Messages name files and fields, never field values."""
    if not root.is_dir():
        return [f"{root.name}/ does not exist, so there are no tasks"]
    problems = [f"{entry.name}: only dev/ and test/ belong here" for entry in sorted(root.iterdir())
                if entry.name not in SPLITS]
    counts: Counter[tuple[str, str]] = Counter()
    ids: Counter[str] = Counter()
    for split in splits:
        folder = root / split
        if not folder.is_dir():
            problems.append(f"{split}/ does not exist")
            continue
        # A link could lead a dev-only check into the test tasks.
        if folder.is_symlink() or folder.is_junction():
            problems.append(f"{split}/ is a link; it must be a real folder")
            continue
        for path in sorted(folder.iterdir()):
            name = f"{split}/{path.name}"
            if path.suffix != ".toml" or not path.is_file() or path.is_symlink():
                problems.append(f"{name}: not a task file; the lock covers .toml task files only")
                continue
            try:
                task = tomllib.loads(path.read_text(encoding="utf-8"))
            except UnicodeDecodeError:
                problems.append(f"{name}: not UTF-8")
                continue
            except RecursionError:
                problems.append(f"{name}: not valid TOML (nested too deeply)")
                continue
            except ValueError as error:
                # TOMLDecodeError, or a number too long to convert. The message can quote key names,
                # so only its "(at line L, column C)" part is kept.
                position = re.search(r"\(at [^()]*\)$", str(error))
                problems.append(f"{name}: not valid TOML {position.group() if position else ''}".rstrip())
                continue
            problems += [f"{name}: {problem}" for problem in task_problems(task, path.stem, split)]
            if task.get("id") == path.stem:
                ids[path.stem] += 1
            category = task.get("category")
            if isinstance(category, str) and category in FIELDS:
                counts[(category, split)] += 1
    problems += [f"id {task_id} is used by {count} files" for task_id, count in ids.items() if count > 1]
    for category, expected in EXPECTED.items():
        for split in splits:
            found = counts[(category, split)]
            if found != expected[split]:
                problems.append(f"{split}/ has {found} {category} tasks; it needs {expected[split]}")
    return problems


def task_problems(task: dict[str, object], stem: str, split: str) -> list[str]:
    category = task.get("category")
    if not isinstance(category, str) or category not in FIELDS:
        return ["category must be generate, fix, error, lookup or trap"]
    problems = []
    if task.get("split") != split:
        problems.append(f"split must be {split}, the folder the file is in")
    if task.get("id") != stem or not re.fullmatch(rf"{category}-[0-9]{{3}}", stem):
        problems.append(f"id and file name must both be {category}-NNN, such as {category}-001")
    fields = {"question": str} | FIELDS[category]
    for field, kind in fields.items():
        value = task.get(field)
        if not isinstance(value, kind):
            problems.append(f"{field} is missing or is not a {'string' if kind is str else 'list'}")
        elif isinstance(value, str):
            problems += text_problems(category, field, value)
        else:
            problems += list_problems(field, value)
    unknown = sorted(set(task) - {"id", "category", "split"} - set(fields))
    if unknown:
        # Only a quoted key can hold free text, so its name is not printed.
        names = [key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else "a quoted key" for key in unknown]
        problems.append(f"fields outside the schema: {', '.join(names)}")
    return problems


def text_problems(category: str, field: str, text: str) -> list[str]:
    if not text.strip():
        return [f"{field} is empty"]
    version = VERSIONS.get((category, field))
    if version and declared_versions(text) != [version]:
        return [f"{field} needs exactly one //@version={version} annotation"]
    return []


def list_problems(field: str, items: list[object]) -> list[str]:
    if not all(isinstance(item, str) and item.strip() for item in items):
        return [f"{field} must hold non-empty strings only"]
    if not items and field != "must_not_match":
        return [f"{field} is empty"]
    if field in ("must_call", "gold_symbols"):
        return [f"{field} item {number} is not a function name such as ta.sma"
                for number, item in enumerate(items, 1) if not FUNCTION_NAME.fullmatch(item)]
    if field == "must_not_match":
        return [f"must_not_match item {number} is not a valid regular expression"
                for number, item in enumerate(items, 1) if not compiles(item)]
    return []


def compiles(pattern: str) -> bool:
    try:
        re.compile(pattern)
    except (re.error, ValueError, OverflowError, RecursionError):
        return False
    return True


def declared_versions(code: str) -> list[str]:
    """Versions from //@version annotations, read as the checker reads them: never from strings or other comments."""
    return [VERSION_COMMENT.fullmatch(comment).group(1).strip() for comment in version_comments(code)]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check that the benchmark task files are complete and well formed. Prints file and field "
        "names, never field values."
    )
    parser.add_argument("--dev", action="store_true", help="check eval/golden/dev/ only; never opens the test tasks")
    splits = ("dev",) if parser.parse_args().dev else SPLITS
    problems = validate(GOLDEN_DIR, splits)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    count = sum(EXPECTED[category][split] for category in EXPECTED for split in splits)
    print(f"{count} task files in {' and '.join(f'{split}/' for split in splits)} are structurally valid.")
    print("This does not show that any script compiles, that a task is well written, or that the tasks are frozen.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
