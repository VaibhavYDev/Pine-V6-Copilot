import json
import posixpath
import re
import sys

# A path under eval/golden other than the dev tasks and the lock: the held-out tasks or a folder or pattern above them.
HELD_OUT = re.compile(r"eval/golden(?!\.lock|/dev(?:/|$))|golden/test")


def normalized(text: str) -> str:
    # Collapse "//" and "/./" so other spellings of a protected path still match.
    return re.sub(r"/(?:\.?/)+", "/", text.replace("\\", "/").lower())


def runs(segments: list[str], module: str, flag: str) -> bool:
    """Whether a command in the chain runs eval/<module> as a module or a script without `flag`."""
    # "python" or the Windows "py" launcher; a ".py" file extension does not count.
    runner = r"(?:python|(?:^|[\s/\"'(`])py(?:\.exe)?\b)"
    return any(re.search(rf"{runner}.*\beval[./]{module}\b", segment) and flag not in segment for segment in segments)


payload = json.load(sys.stdin)
tool_input = payload.get("tool_input", {})
command = normalized(tool_input.get("command", ""))
# Each command in a chain is judged alone and without its comment, so "--check" elsewhere excuses nothing.
segments = [re.sub(r"(^|\s)#.*", "", segment) for segment in re.split(r"[;&|\n]", command)]
# Read, Grep and Glob name what they open in these fields; Grep's "pattern" is search text, not a path.
path_fields = ["file_path", "path", "glob"] + (["pattern"] if payload.get("tool_name") == "Glob" else [])
paths = [posixpath.normpath(normalized(str(tool_input[field]))) for field in path_fields if tool_input.get(field)]
touches_ground_truth = "eval/golden" in command or "golden/test" in command or "labels/pine_editor.csv" in command
# Grep and Glob can split a target into a folder and a pattern, so the two are also checked joined.
opens_held_out_tasks = any(HELD_OUT.search(path) for path in [*paths, posixpath.normpath("/".join(paths))])
refreezes = runs(segments, "freeze", "--check")
checks_held_out_tasks = runs(segments, "check_tasks", "--dev")
if touches_ground_truth or opens_held_out_tasks or refreezes or checks_held_out_tasks:
    print(
        "Blocked: the tasks, their lock file and the Pine Editor labels belong to the owner. "
        "Never change them, and never open the held-out tasks in eval/golden/test/.",
        file=sys.stderr,
    )
    sys.exit(2)
