import argparse
import hashlib
import re
import sys
from collections import Counter
from pathlib import Path

from eval.check_tasks import EXPECTED, SPLITS, validate

GOLDEN_DIR = Path(__file__).parent / "golden"
LOCK_FILE = Path(__file__).parent / "golden.lock"
# A lock line as write_lock writes it: the SHA-256, two spaces and dev/ or test/<category>-NNN.toml.
LOCK_LINE = re.compile(rf"([0-9a-f]{{64}})  ((dev|test)/(({'|'.join(EXPECTED)})-[0-9]{{3}})\.toml)")


def hash_tasks(golden_dir: Path) -> dict[str, str]:
    hashes = {}
    for path in golden_dir.rglob("*.toml"):
        # Git on Windows can check the tasks out with CRLF, so hash them with LF endings.
        content = path.read_bytes().replace(b"\r\n", b"\n")
        hashes[path.relative_to(golden_dir).as_posix()] = hashlib.sha256(content).hexdigest()
    return hashes


def read_lock(lock_file: Path) -> dict[str, str]:
    hashes = {}
    for line in lock_file.read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        hashes[name] = digest
    return hashes


def write_lock(golden_dir: Path, lock_file: Path) -> int:
    hashes = hash_tasks(golden_dir)
    if not hashes:
        raise ValueError(f"No task files in {golden_dir}: an empty lock would freeze nothing.")
    lines = [f"{hashes[name]}  {name}\n" for name in sorted(hashes)]
    lock_file.write_text("".join(lines), encoding="utf-8", newline="\n")
    return len(lines)


def check_lock(golden_dir: Path, lock_file: Path) -> list[str]:
    """Return one line per difference between the task files and the lock; empty when they match."""
    if not lock_file.exists():
        return [f"{lock_file.name} is missing. The owner creates it with: python -m eval.freeze"]
    locked = read_lock(lock_file)
    if not locked:
        return [f"{lock_file.name} lists no tasks, so nothing is frozen. The owner freezes them: python -m eval.freeze"]
    return differences(locked, hash_tasks(golden_dir))


def differences(locked: dict[str, str], current: dict[str, str]) -> list[str]:
    problems = [f"missing: {name}" for name in sorted(locked.keys() - current.keys())]
    problems += [f"added: {name}" for name in sorted(current.keys() - locked.keys())]
    problems += [
        f"changed: {name}"
        for name in sorted(locked.keys() & current.keys())
        if locked[name] != current[name]
    ]
    return problems


def check_public_lock(golden_dir: Path, lock_file: Path) -> tuple[list[str], list[str]]:
    """Problems, and what was verified, when the held-out tasks may be absent, as in public CI (BLUEPRINT 13.7)."""
    lines = lock_file.read_text(encoding="utf-8").splitlines() if lock_file.exists() else []
    if not lines:
        return check_lock(golden_dir, lock_file), []
    locked: dict[str, str] = {}
    ids: set[str] = set()
    counts: Counter[tuple[str, str]] = Counter()
    problems = []
    for number, line in enumerate(lines, 1):
        match = LOCK_LINE.fullmatch(line)
        if not match:
            problems.append(f"{lock_file.name} line {number}: expected a SHA-256, two spaces and a dev/ or test/ task")
        elif match[4] in ids:
            # Task IDs are unique across both splits (BLUEPRINT 13.2).
            problems.append(f"{lock_file.name} lists {match[4]} more than once")
        else:
            ids.add(match[4])
            locked[match[2]] = match[1]
            counts[(match[5], match[3])] += 1
    for category, expected in EXPECTED.items():
        for split in SPLITS:
            found, needed = counts[(category, split)], expected[split]
            if found != needed:
                problems.append(f"{lock_file.name} lists {found} {category} tasks in {split}/; it needs {needed}")
    verified = [] if problems else [f"{lock_file.name}: {len(locked)} well-formed entries for dev/ and test/"]
    problems += validate(golden_dir, ("dev",))
    current = hash_tasks(golden_dir)
    for split in SPLITS:
        in_lock = {name: digest for name, digest in locked.items() if name.startswith(f"{split}/")}
        if split == "test" and not (golden_dir / split).exists():
            verified.append(f"test/: not present here, so its {len(in_lock)} locked tasks were not verified")
            continue
        on_disk = {name: digest for name, digest in current.items() if name.startswith(f"{split}/")}
        mismatches = differences(in_lock, on_disk)
        problems += mismatches
        if not mismatches:
            verified.append(f"{split}/: {len(in_lock)} task files verified against the lock")
    return problems, verified


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Write eval/golden.lock (owner only) or, with --check, compare the task files with it."
    )
    parser.add_argument("--check", action="store_true", help="exit 1 if the task files differ from the lock")
    parser.add_argument(
        "--public", action="store_true", help="with --check: accept an absent test/ folder, as public CI does"
    )
    args = parser.parse_args()
    if args.public and not args.check:
        parser.error("--public only works with --check")
    if args.public:
        problems, verified = check_public_lock(GOLDEN_DIR, LOCK_FILE)
        if verified:
            print("\n".join(verified))
        if problems:
            print("\n".join(problems), file=sys.stderr)
            return 1
        return 0
    if not args.check:
        problems = validate(GOLDEN_DIR)
        if problems:
            problems.append("Nothing was frozen: python -m eval.check_tasks must pass first.")
            print("\n".join(problems), file=sys.stderr)
            return 1
        count = write_lock(GOLDEN_DIR, LOCK_FILE)
        print(f"Wrote {count} task hashes to eval/golden.lock.")
        return 0
    problems = check_lock(GOLDEN_DIR, LOCK_FILE)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    print("Task files match eval/golden.lock.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
