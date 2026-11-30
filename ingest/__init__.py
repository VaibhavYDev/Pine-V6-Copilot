import csv
import hashlib
import json
import logging
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import date
from functools import cache
from itertools import batched
from pathlib import Path, PurePosixPath

import psycopg

from config import EmbeddingSettings, database_url, embedding_settings
from llm import client

SIGNATURES_FILE = Path(__file__).resolve().parents[1] / "data" / "signatures.json"
MAX_SECTION_CHARS = 2_000
# Texts per embedding request. The installed SDK documents no limit, so this stays modest.
EMBED_BATCH_SIZE = 50
DOCUMENT_TASK = "RETRIEVAL_DOCUMENT"
ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")
DOTTED_NAME = re.compile(r"\b[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+")
# In version 2 an entry's params, returns, returns_order and evidence describe its first form; each overload is
# another form, and an overload with "method": true is called on its first parameter.
ENTRY_FIELDS = {
    1: {"params", "returns", "params_complete", "summary"},
    2: {"params", "returns", "params_complete", "summary", "returns_order", "evidence", "overloads"},
}
FORM_FIELDS = {"params", "returns", "returns_order", "method", "evidence"}
PARAM_FIELDS = {1: {"name", "type"}, 2: {"name", "type", "required", "default", "variadic"}}
# The names exact lookup can match (NAME in retrieval).
FUNCTION_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*")
EVIDENCE_KINDS = ("documentation", "compilation", "observed")
# A probe that fails, even as expected, is a rejected compilation and never counts as compiling.
COMPILE_OUTCOMES = ("accepted", "rejected")
DOCUMENTATION_URL = re.compile(r"https://www\.tradingview\.com/pine-script-(?:reference|docs)/\S*")
REPO = Path(__file__).resolve().parents[1]
LABELS = "labels/pine_editor.csv"

INSERT_CHUNK = """
insert into chunks (source, heading, body, kind, symbols, search_text, embedding, content_hash)
values (%(source)s, %(heading)s, %(body)s, %(kind)s, %(symbols)s, %(search_text)s, %(embedding)s::vector,
        %(content_hash)s)
on conflict (content_hash) do nothing
"""
DELETE_CHUNKS = "delete from chunks where content_hash = any(%(hashes)s)"

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Chunk:
    source: str
    heading: str
    body: str
    kind: str
    symbols: list[str]


@dataclass(frozen=True)
class IngestCounts:
    added: int
    removed: int
    unchanged: int


def ingest(kb: Path, signatures: Path) -> IngestCounts:
    """Make the chunks table match the knowledge base, embedding only chunks it does not hold yet."""
    settings = embedding_settings()
    chunks = {content_hash(chunk, settings): chunk for chunk in read_chunks(kb, signatures)}
    with psycopg.connect(database_url(), autocommit=True, connect_timeout=10) as conn:
        stored = {digest for (digest,) in conn.execute("select content_hash from chunks")}
        new = {digest: chunk for digest, chunk in chunks.items() if digest not in stored}
        gone = sorted(stored - chunks.keys())
        vectors = embed_chunks(list(new.values()))
        rows = [
            asdict(chunk) | {"search_text": search_text(chunk), "embedding": vector, "content_hash": digest}
            for (digest, chunk), vector in zip(new.items(), vectors, strict=True)
        ]
        # One transaction, so a failed insert leaves the previous rows in place.
        with conn.transaction():
            if gone:
                conn.execute(DELETE_CHUNKS, {"hashes": gone})
            with conn.cursor() as cursor:
                cursor.executemany(INSERT_CHUNK, rows)
    return IngestCounts(added=len(new), removed=len(gone), unchanged=len(chunks) - len(new))


def embed_chunks(chunks: list[Chunk]) -> list[list[float]]:
    vectors = []
    for batch in batched(chunks, EMBED_BATCH_SIZE):
        vectors += client.embed([embedding_input(chunk) for chunk in batch], DOCUMENT_TASK)
    return vectors


def embedding_input(chunk: Chunk) -> str:
    return f"{chunk.heading}\n\n{chunk.body}"


def read_chunks(kb: Path, signatures: Path) -> list[Chunk]:
    if not kb.is_dir():
        raise ValueError(f"{kb} is not a directory. Set KB_DIR to the knowledge base folder.")
    chunks = []
    for path in sorted(kb.glob("notes/*.md")):
        chunks += note_chunks(read_text(path), source_name(path, kb))
    for path in sorted(kb.glob("scripts/*.pine")):
        chunks.append(script_chunk(read_text(path), source_name(path, kb)))
    if signatures.is_file():
        chunks += signature_chunks(read_text(signatures), source_name(signatures, signatures.parent))
    else:
        logger.warning("%s not found; ingesting no signatures.", signatures)
    return chunks


def read_text(path: Path) -> str:
    return ZERO_WIDTH.sub("", unicodedata.normalize("NFKC", path.read_text(encoding="utf-8")))


def source_name(path: Path, folder: Path) -> str:
    """The path from `folder`'s parent, such as kb/notes/arrays.md, whatever the working directory."""
    return path.resolve().relative_to(folder.resolve().parent).as_posix()


def note_chunks(text: str, source: str) -> list[Chunk]:
    """One chunk per ## section. A ## line inside a code fence does not start a section."""
    lines = text.strip().splitlines()
    if not lines or not lines[0].startswith("# "):
        raise ValueError(f"{source} must start with a '# Title' line.")
    title = lines[0][2:].strip()
    intro: list[str] = []
    sections: list[tuple[str, list[str]]] = []
    in_fence = False
    for line in lines[1:]:
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and line.startswith("## "):
            sections.append((line[3:].strip(), []))
        elif sections:
            sections[-1][1].append(line)
        else:
            intro.append(line)
    if any(line.strip() for line in intro):
        logger.warning("%s: text before the first ## section is not ingested.", source)
    chunks = []
    for section, section_lines in sections:
        body = "\n".join(section_lines).strip()
        if len(body) > MAX_SECTION_CHARS:
            logger.warning(
                "%s: section %r has %d characters; keep a section under %d.", source, section, len(body),
                MAX_SECTION_CHARS,
            )
        chunks.append(text_chunk(source, f"{title}: {section}", body, "note"))
    return chunks


def script_chunk(text: str, source: str) -> Chunk:
    """The whole script, headed by its first comment line that is not a //@ annotation."""
    for line in text.splitlines():
        comment = line.strip()
        heading = comment.lstrip("/").strip()
        if comment.startswith("//") and not comment.startswith("//@") and heading:
            return text_chunk(source, heading, text.strip(), "script")
    raise ValueError(f"{source} needs a comment line that says what the script does.")


def signature_chunks(text: str, source: str) -> list[Chunk]:
    try:
        data = json.loads(text, object_pairs_hook=unique_keys)
    except json.JSONDecodeError as error:
        raise ValueError(f"{source} must be JSON with a functions object ({error!r}).") from None
    except ValueError as error:
        raise ValueError(f"{source} {error}.") from None
    functions = checked_signatures(data, source)
    # A method form's short name is left out of symbols: as a bare word it would match ordinary questions.
    return [
        Chunk(source, name, signature_body(name, function), "signature", [name]) for name, function in functions.items()
    ]


def checked_signatures(data: object, source: str) -> dict[str, dict]:
    """The functions in signature data, once every rule rendering relies on holds. Errors name the failing field."""
    if not isinstance(data, dict) or not isinstance(data.get("functions"), dict):
        raise ValueError(f"{source} must be JSON with a functions object.")
    version = data.get("schema_version", 1)
    if type(version) is not int or version not in ENTRY_FIELDS:
        raise ValueError(f"{source}: schema_version {version!r} is not supported; omit it for version 1, or use 2.")
    extra = data.keys() - {"schema_version", "complete_namespaces", "functions"}
    if extra:
        raise ValueError(f"{source}: unknown top-level fields {sorted(extra)}.")
    namespaces = data.get("complete_namespaces", [])
    if not isinstance(namespaces, list) or not all(isinstance(item, str) and item for item in namespaces):
        raise ValueError(f"{source}: complete_namespaces must be a list of namespace names.")
    for name, function in data["functions"].items():
        if not FUNCTION_NAME.fullmatch(name):
            raise ValueError(f"{source}: {name!r} is not a function name such as ta.sma.")
        check_function(function, version, f"{source}: {name}")
    # The validator cannot see whether a namespace's every function is in the file; the owner confirms that.
    if version == 2:
        for namespace in namespaces:
            members = [entry for name, entry in data["functions"].items() if name.startswith(f"{namespace}.")]
            if not members or not all(entry["params_complete"] for entry in members):
                raise ValueError(
                    f"{source}: complete namespace {namespace!r} needs functions in the file, each with "
                    "params_complete true."
                )
    return data["functions"]


def check_function(function: object, version: int, where: str) -> None:
    if not isinstance(function, dict) or not {"params", "returns", "summary"} <= function.keys():
        raise ValueError(f"{where} needs params with a name and type, returns and summary.")
    check_fields(function.keys(), ENTRY_FIELDS, version, where)
    if not is_line(function["summary"]):
        raise ValueError(f"{where} needs a one-line summary.")
    complete = function.get("params_complete", False)
    if not isinstance(complete, bool) or (version == 2 and "params_complete" not in function):
        raise ValueError(f"{where}: params_complete must be true or false.")
    overloads = function.get("overloads", [])
    if not isinstance(overloads, list) or ("overloads" in function and not overloads):
        raise ValueError(f"{where}: overloads must be a non-empty list of forms.")
    forms = [first_form(function), *overloads]
    for number, form in enumerate(forms, 1):
        names = check_form(form, version, f"{where}, form {number}", first=number == 1)
        # Version 1 keeps its unverified flags. A version 2 flag needs the reference read for every form.
        if version == 2 and complete and not {*names, "returns"} <= documented(form):
            raise ValueError(
                f"{where}: params_complete is true, but form {number} has no documentation evidence covering every "
                "parameter and its returns."
            )
    if version == 2 and complete and "overloads" not in documented(forms[0]):
        raise ValueError(
            f'{where}: params_complete is true, but no documentation record on form 1 covers "overloads", '
            "the list of forms."
        )


def check_form(form: object, version: int, where: str, first: bool) -> list[str]:
    """Raises unless the form is sound, and returns its parameter names."""
    if not isinstance(form, dict) or not {"params", "returns"} <= form.keys():
        raise ValueError(f"{where} needs params and returns.")
    check_fields(form.keys(), {2: FORM_FIELDS}, 2, where)
    params = form["params"]
    if not isinstance(params, list) or not is_line(form["returns"]):
        raise ValueError(f"{where} needs params with a name and type, returns and summary.")
    names: list[str] = []
    for index, param in enumerate(params):
        if not isinstance(param, dict) or not is_line(param.get("name")) or not is_line(param.get("type")):
            raise ValueError(f"{where} needs params with a name and type, returns and summary.")
        label = f"{where}, parameter {param['name']!r}"
        check_fields(param.keys(), PARAM_FIELDS, version, label)
        if param["name"] in names:
            raise ValueError(f"{label} appears twice.")
        names.append(param["name"])
        required, variadic = param.get("required"), param.get("variadic", False)
        if ("required" in param and not isinstance(required, bool)) or not isinstance(variadic, bool):
            raise ValueError(f"{label}: required and variadic must be true or false.")
        if variadic and (index != len(params) - 1 or required is True or "default" in param):
            raise ValueError(f"{label}: only the last parameter can be variadic, and then it has no default and is "
                             "not required.")
        if "default" in param and (required is not False or not is_line(param["default"])):
            raise ValueError(f'{label}: a default needs "required": false and one line of Pine text.')
    if "returns_order" in form:
        labels, elements = form["returns_order"], tuple_elements(form["returns"])
        if not isinstance(labels, list) or not all(is_line(label) for label in labels) or elements is None \
                or len(elements) != len(labels):
            raise ValueError(f"{where}: returns_order needs a tuple return with one type per label.")
    if not isinstance(form.get("method", False), bool):
        raise ValueError(f"{where}: method must be true or false.")
    if form.get("method") and (not params or params[0].get("variadic")):
        raise ValueError(f"{where}: a method form needs its receiver as its first parameter.")
    if "evidence" in form:
        check_evidence(form["evidence"], names, first, where)
    return names


def check_evidence(records: object, names: list[str], first: bool, where: str) -> None:
    if not isinstance(records, list) or not records:
        raise ValueError(f"{where}: evidence must be a non-empty list of records.")
    for number, record in enumerate(records, 1):
        label = f"{where}, evidence {number}"
        kind = record.get("kind") if isinstance(record, dict) else None
        if kind not in EVIDENCE_KINDS:
            raise ValueError(f"{label}: kind must be documentation, compilation or observed.")
        fields = {"kind", "date", "ref", "covers"} | ({"outcome"} if kind == "compilation" else set())
        if record.keys() != fields:
            raise ValueError(f"{label} needs exactly the fields {sorted(fields)}.")
        if kind == "compilation" and record["outcome"] not in COMPILE_OUTCOMES:
            raise ValueError(f'{label}: outcome must be "accepted" or "rejected".')
        if not is_date(record["date"]) or not is_line(record["ref"]):
            raise ValueError(f"{label} needs a YYYY-MM-DD date and a ref to its verification record.")
        problem = ref_problem(record)
        if problem:
            raise ValueError(f"{label}: {problem}.")
        # "overloads" claims the documented list of forms matches the file, which only a reading can show.
        allowed = {*names, "returns"} | ({"overloads"} if first and kind == "documentation" else set())
        covers = record["covers"]
        if not isinstance(covers, list) or not covers or not all(isinstance(item, str) for item in covers) \
                or not set(covers) <= allowed:
            raise ValueError(f'{label}: covers must name parameters of this form or "returns" ("overloads" only in '
                             "form 1 documentation).")


def ref_problem(record: dict) -> str | None:
    """Why the record's ref leads to no verification record, or None when it leads to one."""
    ref, kind = record["ref"], record["kind"]
    if kind == "documentation" and DOCUMENTATION_URL.fullmatch(ref):
        return None
    path, _, anchor = ref.replace("\\", "/").partition("#")
    parts = [part.lower() for part in PurePosixPath(path).parts]
    # These checks read only the ref's spelling and run before the path is touched, so a ref can never name a path
    # under the benchmark tasks. Spelling cannot reveal a symlink or a junction (review/, labels/ or docs/ itself may
    # be one), a hard link, copied content or a Windows short-path alias, so none of these is detected. Windows
    # ignores a trailing dot or space in a name, so such names are refused rather than compared.
    if parts[:2] == ["eval", "golden"]:
        return "ref must not point into the benchmark tasks"
    if path.startswith("/") or ":" in path or ".." in parts or any(part.endswith((".", " ")) for part in parts) \
            or parts[:1] not in (["review"], ["labels"], ["docs"]) or not (REPO / path).is_file():
        return "ref must be a file under review/, labels/ or docs/" + (
            " or a Pine Script documentation URL" if kind == "documentation" else ""
        )
    if parts == LABELS.split("/"):
        origin, compiles = label_results().get(anchor, (None, None))
        if origin is None:
            return f"ref names no script_id in {LABELS}"
        # Only these origins: any other row, today's task references or a later kind, is a benchmark label.
        if origin not in ("fixture", "kb_script"):
            return f"ref must cite a fixture or knowledge-base script in {LABELS}, never a benchmark label"
        if kind == "compilation" and compiles not in ("yes", "no"):
            return f"ref names a script with no recorded yes or no Pine Editor result in {LABELS}"
        if kind == "compilation" and (compiles, record["outcome"]) not in (("yes", "accepted"), ("no", "rejected")):
            return f"outcome contradicts the Pine Editor result recorded in {LABELS}"
    return None


@cache
def label_results() -> dict[str, tuple[str, str]]:
    """Each labelled script's origin and whether it compiled."""
    with (REPO / LABELS).open(encoding="utf-8", newline="") as file:
        return {row["script_id"]: (row["origin"], row["compiles"]) for row in csv.DictReader(file)}


def check_fields(fields: object, allowed: dict[int, set[str]], version: int, where: str) -> None:
    extra = set(fields) - allowed[version]
    if extra:
        hint = ' They need "schema_version": 2.' if version == 1 and extra <= allowed.get(2, set()) else ""
        raise ValueError(f"{where} has unsupported fields {sorted(extra)}.{hint}")


def unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """A JSON object, refusing a repeated key, where json.loads would let the last copy win."""
    keys = [key for key, _ in pairs]
    for key in keys:
        if keys.count(key) > 1:
            raise ValueError(f"repeats the key {key!r}")
    return dict(pairs)


def first_form(function: dict) -> dict:
    return {key: function[key] for key in ("params", "returns", "returns_order", "evidence") if key in function}


def documented(form: dict) -> set[str]:
    records = form.get("evidence", [])
    return {item for record in records if record["kind"] == "documentation" for item in record["covers"]}


def is_line(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and "\n" not in value


def is_date(value: object) -> bool:
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def tuple_elements(returns: str) -> list[str] | None:
    """The element types of a tuple return such as [series float, map<string, float>], or None for any other."""
    text = returns.strip()
    if not (text.startswith("[") and text.endswith("]")):
        return None
    elements, depth, start = [], 0, 1
    for index, char in enumerate(text[1:-1], 1):
        if char in "<[(":
            depth += 1
        elif char in ">])":
            depth -= 1
            if depth < 0:
                return None
        elif char == "," and depth == 0:
            elements.append(text[start:index].strip())
            start = index + 1
    elements.append(text[start:-1].strip())
    return elements if depth == 0 and all(elements) else None


def signature_body(name: str, function: dict) -> str:
    """One line per form, the first form first, then the summary. A version 1 entry renders as it always has."""
    forms = [first_form(function), *function.get("overloads", [])]
    return "\n".join([*(form_line(name, form) for form in forms), function["summary"]])


def form_line(name: str, form: dict) -> str:
    params, call = form["params"], name
    if form.get("method"):
        receiver, *params = params
        # The receiver's type tells this line apart from another function's method of the same short name.
        call = f"({receiver['name']}: {receiver['type']}).{name.rsplit('.', 1)[-1]}"
    return f"{call}({', '.join(param_text(param) for param in params)}) → {returns_text(form)}"


def param_text(param: dict) -> str:
    if param.get("variadic"):
        return f"...{param['name']}: {param['type']}"
    if "default" in param:
        return f"{param['name']}: {param['type']} = {param['default']}"
    if param.get("required") is False:
        return f"{param['name']}?: {param['type']}"
    return f"{param['name']}: {param['type']}"


def returns_text(form: dict) -> str:
    labels = form.get("returns_order")
    if not labels:
        return form["returns"]
    pairs = zip(labels, tuple_elements(form["returns"]), strict=True)
    return f"[{', '.join(f'{label}: {element}' for label, element in pairs)}]"


def text_chunk(source: str, heading: str, body: str, kind: str) -> Chunk:
    symbols = sorted(set(DOTTED_NAME.findall(f"{heading}\n{body}")))
    return Chunk(source, heading, body, kind, symbols)


def search_text(chunk: Chunk) -> str:
    """BLUEPRINT 10.4: the spaced copy (ta sma) lets a search for "sma" find ta.sma."""
    spaced = [symbol.replace(".", " ") for symbol in chunk.symbols]
    return "\n".join([chunk.heading, chunk.body, " ".join(chunk.symbols), " ".join(spaced)])


def content_hash(chunk: Chunk, settings: EmbeddingSettings) -> str:
    """Covers every stored field and all that shapes the vector: the embedding model, size, task and input text.

    So a change to any of them, including a change in how symbols or search text are built, replaces the row.
    """
    fields = [
        settings.model, settings.dim, DOCUMENT_TASK, embedding_input(chunk),
        chunk.kind, chunk.source, chunk.heading, chunk.body, chunk.symbols, search_text(chunk),
    ]
    return hashlib.sha256(json.dumps(fields).encode("utf-8")).hexdigest()
