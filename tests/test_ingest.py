import json
import math
import re
from dataclasses import replace
from pathlib import Path

import psycopg
import pytest

from config import EmbeddingSettings
from ingest import (
    Chunk,
    IngestCounts,
    content_hash,
    ingest,
    note_chunks,
    read_chunks,
    read_text,
    script_chunk,
    search_text,
    signature_chunks,
    text_chunk,
)
from ingest.__main__ import main
from llm import client

FIXTURES = Path(__file__).parent / "fixtures"
SOURCE = "data/signatures.json"
# The E13_bad fixture's row in labels/pine_editor.csv: it failed to compile.
E13_BAD = "0d18de1b75ed09d8ad9c75e08f3fc759328e99a9ffed567a7b63cb0939b391f3"
# Synthetic functions, not Pine built-ins: they exercise the version 2 fields without claiming any real signature.
SINGLE = {
    "params": [{"name": "value", "type": "series float"}],
    "returns": "series float",
    "params_complete": False,
    "summary": "Synthetic record for tests.",
}
PAIR = {
    "params": [
        {"name": "id", "type": "map<string, float>"},
        {"name": "key", "type": "series string"},
        {"name": "fallback", "type": "series float", "required": False, "default": "na"},
    ],
    "returns": "[series float, map<string, float>]",
    "returns_order": ["value", "updated map"],
    "params_complete": False,
    "summary": "Synthetic record for tests.",
    "overloads": [
        {"params": [{"name": "id", "type": "array<T>"}, {"name": "index", "type": "series int", "required": False}],
         "returns": "T"},
        {"params": [{"name": "id", "type": "map<string, float>"}, {"name": "key", "type": "series string"}],
         "returns": "series float", "method": True},
        {"params": [{"name": "first", "type": "series float"},
                    {"name": "rest", "type": "series float", "variadic": True}],
         "returns": "series float"},
    ],
}
PAIR_LINES = [
    "probe.pair(id: map<string, float>, key: series string, fallback: series float = na) → "
    "[value: series float, updated map: map<string, float>]",
    "probe.pair(id: array<T>, index?: series int) → T",
    "(id: map<string, float>).pair(key: series string) → series float",
    "probe.pair(first: series float, ...rest: series float) → series float",
]


def version_2(functions: dict[str, dict]) -> str:
    return json.dumps({"schema_version": 2, "complete_namespaces": [], "functions": functions})


def evidence(kind: str, covers: list[str], outcome: str | None = None) -> dict[str, object]:
    record = {"kind": kind, "date": "2026-11-28", "ref": "review/START_HERE.md#synthetic", "covers": covers}
    return record | ({"outcome": outcome} if outcome else {})


def single(**param_fields: object) -> dict[str, object]:
    return {"schema_version": 2, "functions": {"probe.single": SINGLE | {
        "params": [{"name": "value", "type": "series float", **param_fields}]}}}


def entry(**fields: object) -> dict[str, object]:
    return {"schema_version": 2, "functions": {"probe.single": SINGLE | fields}}


def stored(url: str, query: str) -> list[tuple[object, ...]]:
    with psycopg.connect(url) as conn:
        return conn.execute(query).fetchall()


def test_each_note_section_becomes_a_chunk_headed_by_title_and_section() -> None:
    chunks = note_chunks("# Test note\n\n## First\nFirst body.\n\n## Second\nSecond body.\n", "kb/notes/test.md")
    assert [(chunk.heading, chunk.body) for chunk in chunks] == [
        ("Test note: First", "First body."),
        ("Test note: Second", "Second body."),
    ]
    assert {(chunk.source, chunk.kind) for chunk in chunks} == {("kb/notes/test.md", "note")}


def test_a_heading_inside_a_code_fence_does_not_start_a_section() -> None:
    [chunk] = note_chunks("# Test note\n\n## Section\nBefore.\n```\n## not a heading\n```\nAfter.\n", "kb/notes/x.md")
    assert chunk.body == "Before.\n```\n## not a heading\n```\nAfter."


def test_text_before_the_first_section_is_reported(caplog: pytest.LogCaptureFixture) -> None:
    [chunk] = note_chunks("# Test note\n\nIntro.\n\n## Section\nBody.\n", "kb/notes/x.md")
    assert chunk.body == "Body."
    assert "kb/notes/x.md: text before the first ## section is not ingested" in caplog.text


def test_a_long_section_is_reported_but_kept_whole(caplog: pytest.LogCaptureFixture) -> None:
    [chunk] = note_chunks(f"# Test note\n\n## Long\n{'x' * 2_001}\n", "kb/notes/x.md")
    assert len(chunk.body) == 2_001
    assert "section 'Long' has 2001 characters" in caplog.text


def test_a_note_without_a_title_is_rejected() -> None:
    with pytest.raises(ValueError, match="kb/notes/x.md must start with a '# Title' line"):
        note_chunks("## Section\nBody.\n", "kb/notes/x.md")


def test_a_script_is_headed_by_its_first_comment_that_is_not_an_annotation() -> None:
    script = (FIXTURES / "E01_ok.pine").read_text(encoding="utf-8")
    text = script.replace("//@version=6\n", "//@version=6\n// Test script built from the E01_ok fixture.\n")
    chunk = script_chunk(text, "kb/scripts/entry.pine")
    assert (chunk.heading, chunk.body, chunk.kind) == ("Test script built from the E01_ok fixture.", text.strip(), "script")
    assert chunk.symbols == ["strategy.entry", "strategy.long"]


def test_a_script_without_a_description_comment_is_rejected() -> None:
    with pytest.raises(ValueError, match="kb/scripts/entry.pine needs a comment line"):
        script_chunk((FIXTURES / "E01_ok.pine").read_text(encoding="utf-8"), "kb/scripts/entry.pine")


def test_a_signature_chunk_is_the_signature_line_and_the_summary(knowledge_base: tuple[Path, Path]) -> None:
    _, signatures = knowledge_base
    rsi, _ = signature_chunks(signatures.read_text(encoding="utf-8"), "data/signatures.json")
    assert rsi == Chunk(
        "data/signatures.json",
        "ta.rsi",
        "ta.rsi(source: series int/float, length: simple int) → series float\n"
        "Relative strength index of source over length bars.",
        "signature",
        ["ta.rsi"],
    )


def test_a_signature_without_a_summary_is_rejected() -> None:
    text = json.dumps({"functions": {"ta.rsi": {"params": [], "returns": "series float"}}})
    with pytest.raises(ValueError, match="ta.rsi needs params with a name and type, returns and summary"):
        signature_chunks(text, "data/signatures.json")


def test_signature_data_without_a_functions_object_is_rejected() -> None:
    with pytest.raises(ValueError, match="data/signatures.json must be JSON with a functions object"):
        signature_chunks('{"function": {}}', "data/signatures.json")


def test_a_version_2_entry_renders_one_line_per_form_then_the_summary() -> None:
    [chunk] = signature_chunks(version_2({"probe.pair": PAIR}), SOURCE)
    assert chunk.body == "\n".join([*PAIR_LINES, "Synthetic record for tests."])
    assert (chunk.heading, chunk.kind, chunk.symbols) == ("probe.pair", "signature", ["probe.pair"])


def test_a_version_2_entry_without_new_fields_renders_as_version_1_does() -> None:
    version_1 = json.dumps({"functions": {"probe.single": SINGLE}})
    assert signature_chunks(version_2({"probe.single": SINGLE}), SOURCE) == signature_chunks(version_1, SOURCE)
    [chunk] = signature_chunks(version_1, SOURCE)
    assert chunk.body == "probe.single(value: series float) → series float\nSynthetic record for tests."


def test_evidence_changes_neither_the_chunk_nor_its_content_hash() -> None:
    settings = EmbeddingSettings("key", "model-a", 768)
    [plain] = signature_chunks(version_2({"probe.pair": PAIR}), SOURCE)
    read = evidence("documentation", ["id", "key", "fallback", "returns"])
    rejected = evidence("compilation", ["returns"], "rejected")
    with_evidence = PAIR | {
        "evidence": [read, evidence("observed", ["returns"])],
        "overloads": [form | {"evidence": [rejected]} for form in PAIR["overloads"]],
    }
    [documented] = signature_chunks(version_2({"probe.pair": with_evidence}), SOURCE)
    assert documented == plain
    assert content_hash(documented, settings) == content_hash(plain, settings)


def test_version_2_completeness_needs_every_form_and_the_list_of_forms_documented() -> None:
    read = evidence("documentation", ["value", "returns", "overloads"])
    complete = SINGLE | {"params_complete": True, "evidence": [read]}
    assert signature_chunks(version_2({"probe.single": complete}), SOURCE)
    cases = [
        (complete | {"evidence": [evidence("compilation", ["value", "returns"], "accepted")]},
         "form 1 has no documentation evidence covering every parameter and its returns"),
        (complete | {"evidence": [evidence("documentation", ["value", "returns"])]},
         'no documentation record on form 1 covers "overloads"'),
        # A form with no parameters still needs its return read.
        (complete | {"overloads": [{"params": [], "returns": "T"}]},
         "form 2 has no documentation evidence covering every parameter and its returns"),
    ]
    for incomplete, problem in cases:
        with pytest.raises(ValueError, match=re.escape(problem)):
            signature_chunks(version_2({"probe.single": incomplete}), SOURCE)


def test_evidence_refs_lead_to_the_pine_documentation_or_a_record_in_the_repository() -> None:
    manual = evidence("documentation", ["value"]) | {"ref": "https://www.tradingview.com/pine-script-reference/v6/"}
    failed = evidence("compilation", ["value"], "rejected") | {"ref": f"labels/pine_editor.csv#{E13_BAD}"}
    noted = evidence("observed", ["returns"])
    assert signature_chunks(version_2({"probe.single": SINGLE | {"evidence": [manual, failed, noted]}}), SOURCE)


def test_a_benchmark_ref_is_refused_before_the_filesystem_is_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []
    real_is_file = Path.is_file
    monkeypatch.setattr(Path, "is_file", lambda path: asked.append(path.as_posix()) or real_is_file(path))
    refs = ["eval/golden/test/x.toml", "Eval\\Golden\\test\\x.toml", "eval./golden/test/x.toml", "eval/golden /x.toml"]
    for ref in refs:
        record = evidence("observed", ["value"]) | {"ref": ref}
        with pytest.raises(ValueError, match="ref must"):
            signature_chunks(version_2({"probe.single": SINGLE | {"evidence": [record]}}), SOURCE)
    assert not [path for path in asked if "golden" in path.lower()]


# Synthetic rows in place of labels/pine_editor.csv, so these tests never take a real benchmark label as input.
LABEL_ROWS = {
    "a" * 64: ("fixture", "no"),
    "b" * 64: ("kb_script", "yes"),
    "c" * 64: ("task_reference", "yes"),
    "d" * 64: ("test_reference", "no"),
}
KINDS = ["documentation", "compilation", "observed"]


def citing_label(kind: str, script_id: str, outcome: str) -> str:
    """Signature data whose only evidence record cites a labels row; only a compilation record keeps the outcome."""
    record = evidence(kind, ["value"], outcome if kind == "compilation" else None)
    record["ref"] = f"labels/pine_editor.csv#{script_id}"
    return version_2({"probe.single": SINGLE | {"evidence": [record]}})


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(("script_id", "outcome"), [("c" * 64, "accepted"), ("d" * 64, "rejected")],
                         ids=["task reference", "unknown origin"])
def test_a_benchmark_label_is_never_evidence_for_a_signature(
    monkeypatch: pytest.MonkeyPatch, kind: str, script_id: str, outcome: str
) -> None:
    # Each outcome agrees with its row, so only the row's origin can refuse the record.
    monkeypatch.setattr("ingest.label_results", lambda: LABEL_ROWS)
    with pytest.raises(ValueError, match="never a benchmark label"):
        signature_chunks(citing_label(kind, script_id, outcome), SOURCE)


@pytest.mark.parametrize("kind", KINDS)
def test_a_labels_ref_must_name_a_recorded_script(monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    monkeypatch.setattr("ingest.label_results", lambda: LABEL_ROWS)
    for script_id in ["e" * 64, ""]:
        with pytest.raises(ValueError, match="ref names no script_id"):
            signature_chunks(citing_label(kind, script_id, "rejected"), SOURCE)


@pytest.mark.parametrize("compiles", ["", "pending", "Yes"])
@pytest.mark.parametrize("outcome", ["accepted", "rejected"])
def test_a_blank_or_unknown_result_is_never_read_as_a_rejection(
    monkeypatch: pytest.MonkeyPatch, compiles: str, outcome: str
) -> None:
    monkeypatch.setattr("ingest.label_results", lambda: {"a" * 64: ("fixture", compiles)})
    with pytest.raises(ValueError, match="no recorded yes or no Pine Editor result"):
        signature_chunks(citing_label("compilation", "a" * 64, outcome), SOURCE)


def test_a_compilation_outcome_must_match_the_recorded_result(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ingest.label_results", lambda: LABEL_ROWS)
    for script_id, outcome in [("a" * 64, "accepted"), ("b" * 64, "rejected")]:
        with pytest.raises(ValueError, match="outcome contradicts the Pine Editor result"):
            signature_chunks(citing_label("compilation", script_id, outcome), SOURCE)


@pytest.mark.parametrize("kind", KINDS)
def test_fixture_and_knowledge_base_labels_are_evidence(monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    monkeypatch.setattr("ingest.label_results", lambda: LABEL_ROWS)
    for script_id, outcome in [("a" * 64, "rejected"), ("b" * 64, "accepted")]:
        assert signature_chunks(citing_label(kind, script_id, outcome), SOURCE)


def test_a_repeated_key_is_rejected_rather_than_the_last_copy_winning() -> None:
    entry_text = '{"params": [], "returns": "T", "params_complete": false, "params_complete": true, "summary": "S."}'
    with pytest.raises(ValueError, match="repeats the key 'params_complete'"):
        signature_chunks(f'{{"schema_version": 2, "functions": {{"probe.single": {entry_text}}}}}', SOURCE)


MALFORMED = [
    pytest.param({"schema_version": 3, "functions": {}}, "schema_version 3 is not supported", id="unknown version"),
    pytest.param({"schema_version": "2", "functions": {}}, "schema_version '2' is not supported", id="version as text"),
    pytest.param({"schema_version": True, "functions": {}}, "schema_version True is not supported",
                 id="boolean version"),
    pytest.param({"functions": {"probe.pair": PAIR}}, 'They need "schema_version": 2.',
                 id="version 2 fields in version 1"),
    pytest.param({"functions": {"probe.single": single(required=False)["functions"]["probe.single"]}},
                 'They need "schema_version": 2.', id="version 2 parameter field in version 1"),
    pytest.param({"schema_version": 2, "functions": {}, "variables": {}}, "unknown top-level fields ['variables']",
                 id="unknown top-level field"),
    pytest.param({"schema_version": 2, "complete_namespaces": "ta", "functions": {}},
                 "complete_namespaces must be a list of namespace names", id="namespaces not a list"),
    pytest.param(entry(overload=[]), "has unsupported fields ['overload']", id="misspelled field"),
    pytest.param(entry(method=True), "has unsupported fields ['method']", id="method on the first form"),
    pytest.param(entry(params_complete="yes"), "params_complete must be true or false", id="completeness not boolean"),
    pytest.param({"schema_version": 2, "functions": {"probe.single": {k: v for k, v in SINGLE.items()
                                                                       if k != "params_complete"}}},
                 "params_complete must be true or false", id="completeness missing in version 2"),
    pytest.param(entry(summary="Two\nlines."), "needs a one-line summary", id="multi-line summary"),
    pytest.param(entry(overloads=[]), "overloads must be a non-empty list of forms", id="empty overloads"),
    pytest.param(entry(overloads=[{"params": []}]), "form 2 needs params and returns", id="overload without returns"),
    pytest.param(entry(params=[{"name": "value", "type": "T"}, {"name": "value", "type": "T"}]),
                 "parameter 'value' appears twice", id="duplicate parameter"),
    pytest.param(single(default="na"), 'a default needs "required": false', id="default on a required parameter"),
    pytest.param(single(required="no"), "required and variadic must be true or false", id="required not boolean"),
    pytest.param(entry(params=[{"name": "rest", "type": "T", "variadic": True}, {"name": "value", "type": "T"}]),
                 "only the last parameter can be variadic", id="variadic not last"),
    pytest.param(single(variadic=True, required=False, default="na"), "only the last parameter can be variadic",
                 id="variadic with a default"),
    pytest.param(entry(returns_order=["value"]), "returns_order needs a tuple return with one type per label",
                 id="labels without a tuple"),
    pytest.param(entry(returns="[series float, series int]", returns_order=["value"]),
                 "returns_order needs a tuple return with one type per label", id="label count mismatch"),
    pytest.param(entry(overloads=[{"params": [], "returns": "T", "method": True}]),
                 "a method form needs its receiver", id="method without a receiver"),
    pytest.param(entry(evidence=[]), "evidence must be a non-empty list of records", id="empty evidence"),
    pytest.param(entry(evidence=[evidence("tested", ["value"])]), "kind must be documentation, compilation or observed",
                 id="unknown evidence kind"),
    pytest.param(entry(evidence=["read the manual"]), "kind must be documentation, compilation or observed",
                 id="evidence not an object"),
    pytest.param(entry(evidence=[evidence("compilation", ["value"])]),
                 "needs exactly the fields ['covers', 'date', 'kind', 'outcome', 'ref']", id="compile without outcome"),
    pytest.param(entry(evidence=[evidence("compilation", ["value"], "passed")]),
                 'outcome must be "accepted" or "rejected"', id="unknown compile outcome"),
    pytest.param(entry(evidence=[evidence("documentation", ["value"]) | {"outcome": "accepted"}]),
                 "needs exactly the fields ['covers', 'date', 'kind', 'ref']", id="outcome on documentation"),
    pytest.param(entry(evidence=[evidence("observed", ["value"]) | {"date": "28/11/2026"}]),
                 "needs a YYYY-MM-DD date", id="date not ISO"),
    pytest.param(entry(evidence=[{"kind": "observed", "date": "2026-11-28", "covers": ["value"]}]),
                 "needs exactly the fields", id="evidence without a ref"),
    pytest.param(entry(evidence=[evidence("documentation", ["length"])]),
                 "covers must name parameters of this form", id="covers an unknown parameter"),
    pytest.param(entry(evidence=[evidence("documentation", [])]), "covers must name", id="empty covers"),
    pytest.param(entry(evidence=[evidence("documentation", [1])]), "covers must name", id="covers not text"),
    pytest.param(entry(evidence=[evidence("observed", ["value", "overloads"])]), "covers must name",
                 id="list of forms from an observation"),
    pytest.param(entry(overloads=[{"params": [], "returns": "T",
                                   "evidence": [evidence("documentation", ["overloads"])]}]),
                 "covers must name", id="list of forms on form 2"),
    pytest.param(entry(evidence=[evidence("observed", ["value"]) | {"ref": " "}]), "needs a YYYY-MM-DD date and a ref",
                 id="blank ref"),
    pytest.param(entry(evidence=[evidence("observed", ["value"]) | {"ref": "review/missing.md"}]),
                 "ref must be a file under review/, labels/ or docs/", id="ref to a missing file"),
    pytest.param(entry(evidence=[evidence("observed", ["value"]) | {"ref": "review/../BLUEPRINT.md"}]),
                 "ref must be a file under review/, labels/ or docs/", id="ref through a parent folder"),
    pytest.param(entry(evidence=[evidence("observed", ["value"]) | {"ref": "review./START_HERE.md"}]),
                 "ref must be a file under review/, labels/ or docs/", id="trailing dot in a folder name"),
    pytest.param(entry(evidence=[evidence("observed", ["value"]) | {"ref": "README.md"}]),
                 "ref must be a file under review/, labels/ or docs/", id="file outside the record folders"),
    pytest.param(entry(evidence=[evidence("compilation", ["value"], "accepted")
                                 | {"ref": f"./labels/pine_editor.csv#{E13_BAD}"}]),
                 "outcome contradicts the Pine Editor result", id="respelled labels path"),
    pytest.param(entry(evidence=[evidence("observed", ["value"]) | {"ref": "Eval\\Golden\\test\\x.toml"}]),
                 "ref must not point into the benchmark tasks", id="ref into the benchmark"),
    pytest.param(entry(evidence=[evidence("documentation", ["value"]) | {"ref": "https://example.com/pine"}]),
                 "or a Pine Script documentation URL", id="documentation ref elsewhere"),
    pytest.param(entry(evidence=[evidence("compilation", ["value"], "accepted")
                                 | {"ref": "https://www.tradingview.com/pine-script-reference/v6/"}]),
                 "ref must be a file under review/, labels/ or docs/", id="compile ref to the manual"),
    pytest.param(entry(evidence=[evidence("compilation", ["value"], "rejected")
                                 | {"ref": f"labels/pine_editor.csv#{'0' * 64}"}]),
                 "ref names no script_id", id="unknown labels row"),
    pytest.param(entry(evidence=[evidence("compilation", ["value"], "accepted")
                                 | {"ref": f"labels/pine_editor.csv#{E13_BAD}"}]),
                 "outcome contradicts the Pine Editor result", id="contradicting labels row"),
    pytest.param({"schema_version": 2, "functions": {"probe single": SINGLE}}, "'probe single' is not a function name",
                 id="name with a space"),
    pytest.param(single(required=None), "required and variadic must be true or false", id="required null"),
    pytest.param(entry(returns_order=None), "returns_order needs a tuple return", id="labels null"),
    pytest.param(entry(returns="[series float, series int] or [series bool, T]", returns_order=["a", "b", "c"]),
                 "returns_order needs a tuple return", id="two tuples"),
    pytest.param(entry(overloads=[{"params": [{"name": "rest", "type": "T", "variadic": True}], "returns": "T",
                                   "method": True}]),
                 "a method form needs its receiver", id="variadic receiver"),
    pytest.param({"schema_version": 2, "complete_namespaces": ["probe"], "functions": {"probe.single": SINGLE}},
                 "complete namespace 'probe' needs functions in the file, each with params_complete true",
                 id="incomplete function in a complete namespace"),
    pytest.param({"schema_version": 2, "complete_namespaces": ["ta"], "functions": {"probe.single": SINGLE}},
                 "complete namespace 'ta' needs functions in the file", id="complete namespace without functions"),
]


@pytest.mark.parametrize(("data", "problem"), MALFORMED)
def test_malformed_signature_data_is_rejected_with_the_field_named(data: dict[str, object], problem: str) -> None:
    with pytest.raises(ValueError, match=re.escape(problem)):
        signature_chunks(json.dumps(data), SOURCE)


def test_text_is_nfkc_normalised_and_zero_width_characters_are_removed(tmp_path: Path) -> None:
    path = tmp_path / "note.md"
    path.write_text("\ufeffｔａ.ｒｓｉ\u200b and \ufb01ll", encoding="utf-8")
    assert read_text(path) == "ta.rsi and fill"


def test_symbols_are_the_dotted_names_in_heading_and_body_sorted_once() -> None:
    chunk = text_chunk("kb/notes/x.md", "About ta.rsi", "Use color.new, then ta.rsi again. Not 3.5.", "note")
    assert chunk.symbols == ["color.new", "ta.rsi"]


def test_search_text_adds_the_symbols_with_and_without_dots() -> None:
    chunk = Chunk("kb/notes/x.md", "Heading", "Body", "note", ["color.new", "ta.rsi"])
    assert search_text(chunk) == "Heading\nBody\ncolor.new ta.rsi\ncolor new ta rsi"


def test_the_content_hash_changes_with_the_embedding_model_but_not_the_key() -> None:
    chunk = Chunk("kb/notes/x.md", "Heading", "Body", "note", [])
    digest = content_hash(chunk, EmbeddingSettings("key", "model-a", 768))
    assert digest == content_hash(chunk, EmbeddingSettings("other-key", "model-a", 768))
    assert digest != content_hash(chunk, EmbeddingSettings("key", "model-b", 768))


def test_the_content_hash_changes_with_everything_else_that_shapes_the_vector(monkeypatch: pytest.MonkeyPatch) -> None:
    chunk = Chunk("kb/notes/x.md", "Heading", "Body", "note", [])
    settings = EmbeddingSettings("key", "model-a", 768)
    digest = content_hash(chunk, settings)
    assert digest != content_hash(chunk, EmbeddingSettings("key", "model-a", 1536))
    with monkeypatch.context() as patch:
        patch.setattr("ingest.DOCUMENT_TASK", "RETRIEVAL_QUERY")
        assert content_hash(chunk, settings) != digest
    with monkeypatch.context() as patch:
        patch.setattr("ingest.embedding_input", lambda chunk: chunk.body)
        assert content_hash(chunk, settings) != digest
    assert content_hash(chunk, settings) == digest


def test_the_content_hash_changes_with_the_stored_symbols_and_search_text(monkeypatch: pytest.MonkeyPatch) -> None:
    chunk = Chunk("kb/notes/x.md", "Heading", "Body", "note", ["ta.rsi"])
    settings = EmbeddingSettings("key", "model-a", 768)
    digest = content_hash(chunk, settings)
    monkeypatch.setattr("ingest.search_text", lambda chunk: f"{chunk.heading}\n{chunk.body}")
    rebuilt = content_hash(chunk, settings)
    assert rebuilt != digest
    # This search text ignores the symbols, so only the hashed symbols can tell the next two chunks apart.
    assert content_hash(replace(chunk, symbols=["ta.rsi", "ta.sma"]), settings) != rebuilt


def test_unchanged_chunks_keep_their_content_hashes(knowledge_base: tuple[Path, Path]) -> None:
    settings = EmbeddingSettings("key", "model-a", 768)
    digests = [content_hash(chunk, settings) for chunk in read_chunks(*knowledge_base)]
    assert digests == [content_hash(chunk, settings) for chunk in read_chunks(*knowledge_base)]
    assert len(set(digests)) == len(digests)
    # A fixed value: an unintended change to what is hashed would re-embed every chunk on the next ingest.
    chunk = Chunk("kb/notes/x.md", "Heading", "Body", "note", ["ta.rsi"])
    assert content_hash(chunk, settings) == "74b29546477a5d971dfe377fc932b3d30db26ba5af2f254b5890c1ed6c44fa10"


def test_a_missing_knowledge_base_folder_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="is not a directory"):
        read_chunks(tmp_path / "kb", tmp_path / "data" / "signatures.json")


def test_a_missing_signatures_file_is_reported(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    (tmp_path / "kb").mkdir()
    assert read_chunks(tmp_path / "kb", tmp_path / "data" / "signatures.json") == []
    assert "ingesting no signatures" in caplog.text


def test_ingest_stores_each_section_script_and_signature(
    database: str, embed_calls: list[tuple[list[str], str]], knowledge_base: tuple[Path, Path]
) -> None:
    assert ingest(*knowledge_base) == IngestCounts(added=5, removed=0, unchanged=0)
    assert stored(database, "select kind, source, heading, symbols from chunks order by id") == [
        ("note", "kb/notes/test.md", "Test note: Line colours", ["color.new"]),
        ("note", "kb/notes/test.md", "Test note: Background", []),
        ("script", "kb/scripts/entry.pine", "Test script built from the E01_ok fixture.", ["strategy.entry", "strategy.long"]),
        ("signature", "data/signatures.json", "ta.rsi", ["ta.rsi"]),
        ("signature", "data/signatures.json", "probe", ["probe"]),
    ]
    [(text,)] = stored(database, "select search_text from chunks where heading = 'ta.rsi'")
    assert text.endswith("\nta.rsi\nta rsi")


def test_documents_are_embedded_in_batches_with_the_document_task(
    database: str,
    embed_calls: list[tuple[list[str], str]],
    knowledge_base: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("ingest.EMBED_BATCH_SIZE", 2)
    ingest(*knowledge_base)
    assert [len(texts) for texts, _ in embed_calls] == [2, 2, 1]
    assert {task for _, task in embed_calls} == {"RETRIEVAL_DOCUMENT"}
    assert embed_calls[0][0][0] == "Test note: Line colours\n\nThis section mentions color.new by name."


def test_a_second_ingest_without_changes_makes_no_embedding_calls(
    database: str, embed_calls: list[tuple[list[str], str]], knowledge_base: tuple[Path, Path]
) -> None:
    ingest(*knowledge_base)
    rows = stored(database, "select id, content_hash from chunks order by id")
    embed_calls.clear()
    assert ingest(*knowledge_base) == IngestCounts(added=0, removed=0, unchanged=5)
    assert embed_calls == []
    assert stored(database, "select id, content_hash from chunks order by id") == rows


def test_only_changed_chunks_are_embedded_and_removed_ones_are_deleted(
    database: str, embed_calls: list[tuple[list[str], str]], knowledge_base: tuple[Path, Path]
) -> None:
    kb, signatures = knowledge_base
    ingest(kb, signatures)
    note = kb / "notes" / "test.md"
    note.write_text(note.read_text(encoding="utf-8").replace("behind", "under"), encoding="utf-8")
    (kb / "scripts" / "entry.pine").unlink()
    embed_calls.clear()
    assert ingest(kb, signatures) == IngestCounts(added=1, removed=2, unchanged=3)
    text = "Test note: Background\n\nThis section is about shading under the bars."
    assert embed_calls == [([text], "RETRIEVAL_DOCUMENT")]
    assert stored(database, "select id, heading from chunks order by id") == [
        (1, "Test note: Line colours"),
        (4, "ta.rsi"),
        (5, "probe"),
        (6, "Test note: Background"),
    ]


def test_changing_the_embedding_model_embeds_every_chunk_again(
    database: str,
    embed_calls: list[tuple[list[str], str]],
    knowledge_base: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ingest(*knowledge_base)
    monkeypatch.setenv("EMBED_MODEL", "another-embedding-model")
    assert ingest(*knowledge_base) == IngestCounts(added=5, removed=5, unchanged=0)


def test_a_change_in_how_search_text_is_built_replaces_every_stored_row(
    database: str,
    embed_calls: list[tuple[list[str], str]],
    knowledge_base: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ingest(*knowledge_base)
    monkeypatch.setattr("ingest.search_text", lambda chunk: f"{chunk.heading}\n{chunk.body}")
    assert ingest(*knowledge_base) == IngestCounts(added=5, removed=5, unchanged=0)
    [(text,)] = stored(database, "select search_text from chunks where heading = 'ta.rsi'")
    assert text.endswith("Relative strength index of source over length bars.")


def test_malformed_signatures_stop_ingest_before_any_embedding_or_database_change(
    database: str, embed_calls: list[tuple[list[str], str]], knowledge_base: tuple[Path, Path]
) -> None:
    kb, signatures = knowledge_base
    ingest(kb, signatures)
    rows = stored(database, "select id, content_hash from chunks order by id")
    embed_calls.clear()
    signatures.write_text(json.dumps({"schema_version": 3, "functions": {}}), encoding="utf-8")
    with pytest.raises(ValueError, match="schema_version 3 is not supported"):
        ingest(kb, signatures)
    assert embed_calls == []
    assert stored(database, "select id, content_hash from chunks order by id") == rows


def test_a_failed_write_keeps_the_previous_rows(
    database: str,
    embed_calls: list[tuple[list[str], str]],
    knowledge_base: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    kb, signatures = knowledge_base
    ingest(kb, signatures)
    rows = stored(database, "select id, content_hash from chunks order by id")
    (kb / "scripts" / "entry.pine").unlink()
    note = kb / "notes" / "test.md"
    note.write_text(note.read_text(encoding="utf-8").replace("behind", "under"), encoding="utf-8")
    monkeypatch.setattr(client, "embed", lambda texts, task: [[math.nan] * 768 for _ in texts])
    with pytest.raises(psycopg.DataError, match="NaN not allowed in vector"):
        ingest(kb, signatures)
    assert stored(database, "select id, content_hash from chunks order by id") == rows


def test_an_unreachable_database_stops_ingest_before_any_embedding(
    embed_calls: list[tuple[list[str], str]], knowledge_base: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres:postgres@db.invalid:5432/postgres")
    with pytest.raises(psycopg.OperationalError):
        ingest(*knowledge_base)
    assert embed_calls == []


def test_the_command_reports_what_it_changed(
    database: str,
    embed_calls: list[tuple[list[str], str]],
    knowledge_base: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    kb, signatures = knowledge_base
    monkeypatch.setenv("KB_DIR", str(kb))
    monkeypatch.setattr("ingest.__main__.SIGNATURES_FILE", signatures)
    assert main() == 0
    assert capsys.readouterr().out == "Chunks: 5 added, 0 removed, 0 unchanged.\n"


def test_the_command_reports_a_failure_in_one_line(
    embed_calls: list[tuple[list[str], str]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing = tmp_path / "missing"
    monkeypatch.setenv("KB_DIR", str(missing))
    assert main() == 1
    assert capsys.readouterr().err == f"Ingest failed: {missing} is not a directory. Set KB_DIR to the knowledge base folder.\n"
    assert embed_calls == []
