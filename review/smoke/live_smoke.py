"""Live smoke tests of the answer pipeline, run by the owner from the repository root. Nothing is sent by default.

generate  One draft through answer(), without retrieval or repair: one model request.
repair    The repair loop on a fixture recorded as failing in the Pine Editor: at most two model requests. The draft
          is seeded from the fixture; the model did not write it.
"""
import argparse
import difflib
import hashlib
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))

from checker import Finding, check, declares_v6  # noqa: E402
from config import writer_model  # noqa: E402
from llm.client import ModelCallError  # noqa: E402
from pipeline.answer import (  # noqa: E402
    Answer,
    Draft,
    ModelCall,
    answer,
    answer_from_draft,
    errors,
    user_message,
)

OUT = Path(__file__).resolve().parent / "out"
GENERATE_REQUEST = (
    "Write a Pine Script v6 indicator that plots the midpoint of each bar, (high + low) / 2, on the price chart. "
    "Draw the line green when the midpoint is above the previous bar's midpoint and red otherwise."
)
SEEDED_REQUESTS = {
    "E01": "Write a Pine Script v6 strategy that enters long when the close is above the open.",
    "E02": "Write a Pine Script v6 indicator that plots the close in blue at 50% transparency.",
    "E13": "Write a Pine Script v6 indicator that plots the close in green only while it is above the open.",
}


def seeded_draft(rule: str) -> Draft:
    script = Path(f"tests/fixtures/{rule}_bad.pine").read_text(encoding="utf-8").rstrip("\n")
    call = ModelCall(
        purpose="draft",
        status="code",
        text=f"```pine\n{script}\n```",
        finish_reason=None,
        model=None,
        attempts=0,
        input_tokens=None,
        output_tokens=None,
        latency_ms=0,
    )
    return Draft(
        model=writer_model(),
        user_message=user_message("", SEEDED_REQUESTS[rule], None),
        sources=[],
        retrieved_ids=[],
        call=call,
        code=script,
        findings=check(script),
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        retrieval_ms=0,
        latency_ms=0,
    )


def show_findings(label: str, findings: list[Finding]) -> None:
    print(f"{label}: {len(findings) or 'none'}")
    for f in findings:
        print(f"  {f.severity} {f.rule} line {f.line}, col {f.col}: {f.message}")


def show_calls(result: Answer, live: list[ModelCall]) -> None:
    for call in live:
        print(
            f"{call.purpose}: status={call.status} finish_reason={call.finish_reason!r} model={call.model} "
            f"provider_requests={call.attempts} input_tokens={call.input_tokens} output_tokens={call.output_tokens} "
            f"latency_ms={call.latency_ms}"
        )
        if call.error:
            print(f"  {call.error}")
    attempts = [call.attempts for call in live]
    print("model requests:", len(live))
    print("provider requests:", "unknown, a call failed after 1 or 2" if None in attempts else sum(attempts))
    print("input tokens:", result.input_tokens, "| output tokens:", result.output_tokens)
    print("latency_ms:", result.latency_ms)


def save(name: str, code: str) -> None:
    OUT.mkdir(exist_ok=True)
    data = f"{code}\n".encode()
    (OUT / name).write_bytes(data)
    print(f"saved: {OUT / name}\nSHA-256: {hashlib.sha256(data).hexdigest()}")


def generate() -> int:
    result = answer(GENERATE_REQUEST, retrieve=False, repair=False)
    show_calls(result, result.calls)
    print("stop_reason:", result.stop_reason)
    print("static_check_status:", result.static_check_status)
    if result.code is None:
        print("No script was taken from this reply, so there is nothing to compile.")
        return 1
    show_findings("static checker findings", result.findings)
    print("plain v6 declaration:", declares_v6(result.code))
    save("generated.pine", result.code)
    print(f"--- generated script ---\n{result.code}")
    return 0


def repair(rule: str) -> int:
    draft = seeded_draft(rule)
    print(f"Seeded draft: tests/fixtures/{rule}_bad.pine. It is deliberately invalid and was not written by the model.")
    show_findings("seeded draft findings", draft.findings)
    if [f.rule for f in errors(draft.findings)] != [rule]:
        print("The seeded draft does not have exactly that one error, so nothing was sent.")
        return 1
    result = answer_from_draft(draft)
    show_calls(result, result.calls[1:])
    print("repairs:", result.repairs, "| fixed:", result.fixed)
    print("stop_reason:", result.stop_reason)
    print("static_check_status:", result.static_check_status)
    show_findings("findings left", result.findings)
    print("original draft retained:", result.draft.code == draft.code)
    print("plain v6 declaration:", declares_v6(result.code))
    if result.code == draft.code:
        print("No usable repair: the seeded draft is still the selected script.")
        return 1
    save(f"repaired_{rule}.pine", result.code)
    changed = difflib.unified_diff(draft.code.splitlines(), result.code.splitlines(), "seeded", "repaired", lineterm="")
    print("--- changes from the seeded draft ---", *changed, "--- repaired script ---", result.code, sep="\n")
    return 0 if rule in result.fixed and not errors(result.findings) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Live smoke tests of the answer pipeline.")
    parser.add_argument("test", choices=("generate", "repair"))
    parser.add_argument("--rule", choices=tuple(SEEDED_REQUESTS), default="E01", help="seeded error for repair")
    parser.add_argument("--authorize-live-calls", action="store_true")
    options = parser.parse_args(argv)
    if not options.authorize_live_calls:
        parser.error("No request sent. Pass --authorize-live-calls only after setting provider spending limits.")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        return generate() if options.test == "generate" else repair(options.rule)
    except (RuntimeError, ModelCallError) as error:
        # These messages name settings and the model, never the key or the prompt.
        print(f"No result: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
