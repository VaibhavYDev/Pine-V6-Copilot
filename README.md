# Pine v6 Copilot

A Pine Script v6 assistant in early development. It is planned in three parts:

- a checker that reads a Pine script and lists v6 problems, offline and without a model;
- an assistant that looks up notes and function signatures, asks a model to write the answer, runs the checker and asks for a fix when needed;
- an evaluation that runs AI-drafted, owner-reviewed tasks through the assistant and compares the results with TradingView's Pine Editor, checked by hand.

## Status

Implemented and tested locally:

- **Static checker** (`checker/`): input limits, parsing with pynescript, and seven rules (E01, E02, E07, E11, E13, E14 and E15), plus E00 for code the parser cannot read. The rules and their test scripts are documented in [docs/rules.md](docs/rules.md). The owner has tested the E01, E02 and E13 test scripts in TradingView's Pine Editor: each bad script failed to compile on the line the checker reports, and each corrected script compiled. The other rules' test scripts are untested. E01, E02 and E13 are promoted: they report errors in a script with one plain `//@version=6` line above its code, E13 only for a `plot()` statement directly in a top-level `if` body. Every other finding is a warning, not a confirmed compile error.
- **Check page and `POST /check`** (`api/`): runs the checker on pasted code. No model is called and the code is not stored.
- **Retrieval** (`ingest/`, `retrieval/`): `python -m ingest` splits the knowledge base into chunks (one per note section, script and function signature), embeds new or changed chunks with `gemini-embedding-001` at 768 dimensions and stores them in Postgres with pgvector. `search(question)` returns the signature chunks for function names in the question, then the best chunks from full-text and vector search combined by Reciprocal Rank Fusion. It is tested against a real Postgres with a fake embedding function. Retrieval quality has not been measured.
- **Answer pipeline** (`pipeline/answer.py`, `prompts/`): `answer(question, code=None, retrieve=True, repair=True)` looks up references when retrieval is on, asks the writer model for a draft with the versioned prompts in `prompts/` and runs the checker on the script. It sends at most two repair requests, and only for findings with `error` severity, which only E01, E02 and E13 can give today. A repaired script is used only if its one version annotation is still a plain `//@version=6` line above its code. It keeps the draft next to the selected script and reports each model call, token counts, timings and sources. A reply that was cut off, filtered or not confirmed complete is never returned as code. The pipeline's automated tests use fake model replies. On 2026-11-25 the owner's probe with `review/one_live_finish_reason.py` reached Groq's `openai/gpt-oss-120b`, which completed one short reply with `finish_reason` `stop` (details in [review/PROVIDER_SETUP.md](review/PROVIDER_SETUP.md)). On 2026-11-26 the owner ran two live smoke tests with that model, recorded in [review/smoke/README.md](review/smoke/README.md): a draft with retrieval and repair off was a checker-clean indicator that compiled in the Pine Editor, and a repair of a deliberately broken E01 test script came back after one request as the fixture's corrected version, which also compiles. Each ran once, so neither measures accuracy. Retrieval has not been run live, and no endpoint uses the pipeline yet. A clean static check does not show that a script compiles or does what was asked.

A starter knowledge base is in `kb/` and `data/signatures.json`: 50 note sections, 10 example scripts and 31 function signatures. It was drafted with AI assistance and is waiting for the owner's review and approval. It and the v1 prompts were written before the benchmark tasks, the reverse of the order BLUEPRINT section 13.7 sets. After the benchmark was frozen, 17 of the 50 note sections were corrected or added; `review/START_HERE.md` lists them. Two of the new passages cover what dev tasks error-001 and fix-005 test, so dev results on those two tasks are not independent of the knowledge base. The signature list is partial. On 2026-11-26 the owner compiled all 10 scripts, unchanged, in TradingView's Pine Editor; `review/script_verification.csv` records each result and what was seen on the chart against the script's SHA-256. The tests check that every recorded hash still matches its script. Compiling is not approval: no script's behaviour has been reviewed in full, and none is approved. The knowledge base has not been ingested yet.

Still under development, in this order: the baseline evaluation, the `/ask` endpoint and page, and code reuse. The 70-task benchmark is frozen, with two verification tools: `python -m eval.check_tasks` checks the structure of the task files (`--dev` checks the dev split only) and `python -m eval.freeze` locks their hashes. The 40 held-out tasks will stay out of this public repository until the final evaluation is complete and its publication approved: `eval/golden/test/` is git-ignored, the owner keeps a private backup, and `eval/golden.lock` records all 70 task hashes. CI runs `python -m eval.freeze --check --public` after the tests. It checks the lock's format and distribution and verifies the 30 dev tasks, and it cannot verify held-out tasks that are not present; the owner's `python -m eval.freeze --check` requires all 70 task files. The benchmark was frozen on 27 November 2026.

The app is for local development only. The parser has no hard time limit yet, so the service must not be exposed publicly.

## Run locally

You need Python 3.12. Docker is only needed for the database that retrieval uses.

```shell
py -3.12 -m venv .venv          # macOS/Linux: python3.12 -m venv .venv
.venv\Scripts\Activate.ps1      # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
uvicorn api.app:app             # Check page on http://127.0.0.1:8000
```

`POST /check` takes `{"code": "<Pine Script source>"}` and returns `findings` (each with `rule`, `severity`, `line`, `col` and `message`; lines count from 1 and columns from 0), the `errors` and `warnings` counts, and a `note`. Empty code, or code over 40,000 characters, 800 lines or 50 levels of bracket nesting, gets HTTP 422.

The database for retrieval, set up once:

```shell
docker compose up -d db         # Postgres 16 with pgvector on 127.0.0.1:5432
docker compose cp db/schema.sql db:/tmp/schema.sql
docker compose exec -T db psql -U postgres -v ON_ERROR_STOP=1 -f /tmp/schema.sql
```

`python -m ingest` loads `kb/notes/*.md`, `kb/scripts/*.pine` and `data/signatures.json` into that database. It reads `DATABASE_URL`, `GEMINI_API_KEY`, `EMBED_MODEL`, `EMBED_DIM` and `KB_DIR` from the shell environment (see `.env.example`; a `.env` file is not loaded). It embeds only new or changed chunks, so it calls the Gemini API, which can cost money, only when the files have changed.

The checks CI runs, with a database service:

```shell
ruff check .
pytest -q --require-db
python -m eval.freeze --check --public
```

The database tests only run against a local server. Each test run creates its own database, `pine_v6_copilot_test_` followed by a random suffix, and drops only that database when it ends, so no existing database is dropped. A test process that is killed can leave its database behind. Without a server the tests are skipped; `--require-db` makes them fail instead. To run them locally:

```shell
docker compose up -d db
$env:DATABASE_URL = "postgresql://postgres:postgres@127.0.0.1:5432/postgres"   # macOS/Linux: export DATABASE_URL=...
pytest -q
```

On Windows, use `127.0.0.1` rather than `localhost` in `DATABASE_URL`: in testing, each connection through `localhost` waited for the full connection timeout before falling back to IPv4.

## License

MIT, see [LICENSE](LICENSE). Dependencies keep their own licenses. pynescript (LGPL-3.0-or-later) and psycopg (LGPL-3.0-only) are installed from PyPI and used unmodified.

## Notice

This project is not affiliated with, endorsed by or sponsored by TradingView. Pine Script® and TradingView® are trademarks of TradingView, Inc.

## Benchmark methodology and limitations

The benchmark contains 70 AI-drafted, owner-approved Pine Script tasks:
30 development tasks and 40 held-out tasks.

| Split | Tasks | Drafting model | Date |
| --- | ---: | --- | --- |
| Development | 30 | Claude Opus 5.5 | 2026-11-26 |
| Held-out | 40 | GPT-6.2 High (user-selected) | 2026-11-27 |

The held-out authoring prompt is recorded at commit `71a5bae`
in `eval/heldout_authoring_prompt.md`.

### Dataset verification

- 70 manual TradingView Pine Editor compiler checks.
- 60 successful compilations and 10 intentional compiler failures.
- Zero unresolved unexpected compiler outcomes.
- 1,980 automated near-duplicate comparisons, with four flagged
  pairs reviewed and retained.
- All 70 task hashes recorded in `eval/golden.lock`.
- Full and public-mode integrity checks passed locally.
- Owner approval and dataset freeze: 2026-11-27.

### Limitations

Neither split is a human-written or independently constructed benchmark.
The development split was drafted with repository access.
The held-out split was drafted in a separate ChatGPT conversation,
but memory and session isolation were not verified.
Its drafts were subsequently shared with the development conversation
and temporarily stored inside the local repository before relocation.

The starter knowledge base and prompts predate benchmark construction.
Some tasks across the two splits test related concepts.
Automated duplicate detection cannot rule out semantic overlap.

Compilation establishes compiler acceptance or rejection, not full
functional, factual or trading-strategy correctness.
Behavioural and factual verification was not exhaustive.

The benchmark preparation results are not Copilot accuracy results.
Model performance has not yet been measured.

### Reproducibility and privacy

The 30 development tasks are public.
The 40 held-out tasks, raw drafts and private compiler records remain
unpublished. The owner retains a private backup.

The public integrity check validates the lock and available tasks.
It cannot verify unpublished task contents when they are absent.

GPT-6.2 and Claude Opus 5.5 are benchmark drafting models;
GPT-6.2 is excluded from the evaluated writers and judge.
