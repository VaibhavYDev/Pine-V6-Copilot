from pathlib import Path

from eval import near_duplicates

SECRET = "placeholder wording that must never be printed"


def write_task(folder: Path, stem: str, **fields: str) -> None:
    folder.mkdir(exist_ok=True)
    lines = [f"id = '{stem}'", f"category = '{stem.split('-')[0]}'"]
    lines += [f"{key} = {value}" for key, value in fields.items()]
    (folder / f"{stem}.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")


def code(*lines: str) -> str:
    return "'''\n" + "\n".join(lines) + "\n'''"


def flagged(capsys) -> dict[tuple[str, str], str]:
    output = capsys.readouterr()
    assert SECRET not in output.out + output.err
    lines = [line.split("  ") for line in output.out.splitlines() if line.count("  ") == 2]
    return {(left, right): found for left, right, found in lines}


def test_overlapping_dev_and_test_pairs_are_listed_by_id(tmp_path, capsys):
    dev, test = tmp_path / "dev", tmp_path / "test"
    placeholder = [f"line {number} of a placeholder script" for number in range(13)]
    write_task(dev, "generate-001", question=f"'Plot the upper band of the {SECRET} on every bar'")
    write_task(test, "generate-009", question=f"'plot the upper band of the {SECRET} on every bar.'")
    write_task(dev, "lookup-001", question=f"'What does ta.valuewhen return before the {SECRET} occurs?'")
    write_task(test, "lookup-008", question=f"'What does ta.valuewhen return before the {SECRET} first occurs?'")
    write_task(dev, "fix-001", question="'Convert it.'", input_code=code("//@version=5", f"// {SECRET}", "plot(close)"))
    write_task(test, "fix-007", question="'Convert this.'",
               input_code=code("//@version=5", "// changed", "plot(close)"))
    write_task(dev, "error-001", question="'What is wrong?'", input_code=code(*placeholder[:12]))
    write_task(test, "error-005", question="'What is wrong?'", input_code=code(*placeholder[1:]))
    write_task(dev, "trap-001", question="'Why does it repaint?'", facts=f"['{SECRET} first fact']")
    write_task(test, "trap-006", question="'Why are values missing?'", facts=f"['{SECRET}  first fact']")
    write_task(dev, "generate-002", question="'Combine ta.ema, ta.rsi and ta.atr in one oscillator'")
    write_task(test, "generate-010", question="'Average ta.atr with ta.rsi, then subtract ta.ema'")
    write_task(test, "generate-011", question="'Draw a table of session highs'")
    assert near_duplicates.main([str(dev), str(test)]) == 0
    pairs = flagged(capsys)
    assert pairs[("generate-001", "generate-009")] == "identical question"
    assert pairs[("lookup-001", "lookup-008")].startswith("question similarity")
    assert pairs[("fix-001", "fix-007")] == "identical code"
    assert pairs[("error-001", "error-005")].startswith("code similarity")
    assert pairs[("trap-001", "trap-006")] == "identical fact"
    assert pairs[("generate-002", "generate-010")] == "3 shared built-in names"
    assert not any("generate-011" in pair for pair in pairs)


def test_the_same_folder_twice_compares_tasks_within_it(tmp_path, capsys):
    test = tmp_path / "test"
    write_task(test, "trap-006", question=f"'Why is the {SECRET} late on realtime bars?'")
    write_task(test, "trap-007", question=f"'Why is the {SECRET} late on the realtime bars?'")
    assert near_duplicates.main([str(test), str(test)]) == 0
    assert list(flagged(capsys)) == [("trap-006", "trap-007")]


def test_common_names_and_templated_questions_are_not_flagged(tmp_path, capsys):
    test = tmp_path / "test"
    questions = ["Plot a ribbon of two averages", "Mark each session open with a label", "Colour bars by volume",
                 "Alert when price leaves a channel", "Shade the overnight range", "Show weekly pivots as lines",
                 "Count consecutive higher closes", "Draw the previous day high and low"]
    for number, question in enumerate(questions, 9):
        rare = ", 'ta.ema', 'ta.rsi'" if number in (9, 10) else ""
        write_task(test, f"generate-{number:03}", question=f"'{question}'",
                   must_call=f"['strategy.entry', 'strategy.exit'{rare}]")
    for stem in ("fix-007", "fix-008", "error-005"):
        write_task(test, stem, question=f"'Convert this {SECRET} script to Pine Script v6.'")
    assert near_duplicates.main([str(test), str(test)]) == 0
    assert flagged(capsys) == {("generate-009", "generate-010"): "2 shared built-in names"}


def test_invalid_task_files_are_skipped_and_missing_folders_refused(tmp_path, capsys):
    test = tmp_path / "test"
    write_task(test, "trap-006", question=f"'Why is the {SECRET} late?'")
    (test / "trap-007.toml").write_text(f"question = '''{SECRET}\n", encoding="utf-8")
    assert near_duplicates.main([str(test), str(test)]) == 0
    assert near_duplicates.main([str(test), str(tmp_path / "missing")]) == 1
    output = capsys.readouterr()
    assert SECRET not in output.out + output.err
    assert "trap-007.toml: skipped, not valid TOML (at" in output.err
    assert "0 pairs compared, 0 flagged" in output.out
    assert "Refused: both folders must exist." in output.err
