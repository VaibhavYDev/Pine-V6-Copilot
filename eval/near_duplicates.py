"""List task pairs that may overlap, for the owner to read (BLUEPRINT 13.10 item 1).

python -m eval.near_duplicates FIRST SECOND compares every task in FIRST with every task in SECOND, such as the dev
tasks with the staged held-out tasks. Giving the same folder twice compares the tasks within it.

The checks are lexical: identical questions, code and facts, similar wording or code, and shared dotted built-in names
such as ta.ema. Their limits:
- wording is compared only within one category, and never between fix or error tasks, whose questions share a
  template; their code is compared instead;
- generate tasks keep their reference scripts outside the TOML, so only their wording and names are compared;
- facts count only when identical;
- names used by more than a quarter of the tasks compared are ignored, so the cut-off moves with the folders, and user
  methods such as arr.push count as names;
- a paraphrase in other words, or rewritten code, is missed.

It flags pairs for a person to judge and changes or rejects nothing. It prints task IDs and scores, never task text, but
an "identical" flag against a dev task tells anyone who knows the dev tasks, Claude Code included, what the held-out
task says. Keep the output of a dev against held-out run out of Claude Code sessions.
"""
import argparse
import re
import sys
import tomllib
from collections import Counter
from difflib import SequenceMatcher
from itertools import combinations, product
from pathlib import Path

WORD = re.compile(r"[a-z0-9_]+(?:\.[a-z0-9_]+)*")
BUILTIN = re.compile(r"\b[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)+")
COMMENT = re.compile(r"//[^\n]*")
TOML_POSITION = re.compile(r"\(at [^()]*\)$")
QUESTION_SIMILARITY = 0.7
CODE_SIMILARITY = 0.75
SHARED_NAMES = 0.5
# Fix and error questions share a template; their code is what can repeat.
CODE_CATEGORIES = ("fix", "error")


def load(folder: Path) -> dict[str, dict]:
    tasks = {}
    for path in sorted(folder.glob("*.toml")):
        try:
            tasks[path.stem] = tomllib.loads(path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError) as error:
            # The message can quote the text, so only its "(at line L, column C)" part is kept.
            position = TOML_POSITION.search(str(error))
            print(f"{path.name}: skipped, not valid TOML {position.group() if position else ''}".rstrip(),
                  file=sys.stderr)
    return tasks


def words(text: str) -> str:
    return " ".join(WORD.findall(text.lower()))


def code(task: dict) -> str:
    scripts = [task[field] for field in ("input_code", "reference_code") if isinstance(task.get(field), str)]
    return " ".join(COMMENT.sub("", "\n".join(scripts)).split())


def names(task: dict) -> set[str]:
    text = " ".join([task.get("question", ""), code(task), *task.get("must_call", []), *task.get("gold_symbols", [])])
    return set(BUILTIN.findall(text.lower()))


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def findings(a: dict, b: dict, common: set[str]) -> list[str]:
    found = []
    if a.get("category") not in CODE_CATEGORIES or b.get("category") not in CODE_CATEGORIES:
        question_a, question_b = words(a.get("question", "")), words(b.get("question", ""))
        if question_a == question_b:
            found.append("identical question")
        elif a.get("category") == b.get("category"):
            if (score := similarity(question_a, question_b)) >= QUESTION_SIMILARITY:
                found.append(f"question similarity {score:.2f}")
    code_a, code_b = code(a), code(b)
    if code_a and code_a == code_b:
        found.append("identical code")
    elif code_a and code_b and (score := similarity(code_a, code_b)) >= CODE_SIMILARITY:
        found.append(f"code similarity {score:.2f}")
    if {words(fact) for fact in a.get("facts", [])} & {words(fact) for fact in b.get("facts", [])}:
        found.append("identical fact")
    names_a, names_b = names(a) - common, names(b) - common
    shared = names_a & names_b
    if len(shared) >= 2 and len(shared) / len(names_a | names_b) >= SHARED_NAMES:
        found.append(f"{len(shared)} shared built-in names")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="List possibly overlapping tasks by ID, for a person to review.")
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    args = parser.parse_args(argv)
    if not args.first.is_dir() or not args.second.is_dir():
        print("Refused: both folders must exist.", file=sys.stderr)
        return 1
    first, second = load(args.first), load(args.second)
    within = args.first.resolve() == args.second.resolve()
    pairs = list(combinations(first, 2)) if within else list(product(first, second))
    everything = list(first.values()) + ([] if within else list(second.values()))
    # Names in more than a quarter of all tasks, such as strategy.entry, say nothing about overlap.
    usage = Counter(name for task in everything for name in names(task))
    common = {name for name, count in usage.items() if count > len(everything) / 4}
    flagged = 0
    for left, right in pairs:
        found = findings(first[left], (first if within else second)[right], common)
        if found:
            flagged += 1
            print(f"{left}  {right}  {'; '.join(found)}")
    print(f"{len(pairs)} pairs compared, {flagged} flagged. Flags are hints for a person to read, not decisions.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
