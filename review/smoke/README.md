# Live smoke tests

On 2026-11-26 the owner ran the pipeline once for generation and once for repair against a live writer model, using [`live_smoke.py`](live_smoke.py) from the repository root. The runs show that both paths work end to end with this model. They do not measure accuracy and are not benchmark results: nothing here belongs to `eval/`, `labels/pine_editor.csv` or `review/script_verification.csv`.

Request counts, tokens, latency and status values are the script's output as the owner reported it. The SHA-256 hashes were recomputed from the saved files, and both scripts were checked again offline with `check()`.

## Setup

| Item | Value |
| --- | --- |
| Code | Commit `53375ea`, with uncommitted changes to documentation only |
| Script | `live_smoke.py`, SHA-256 `f73f104b9c8d2164d7fddc6c43c613b410ab1fe050d6519ade12b8e610c622b6` |
| Writer model | `openai/gpt-oss-120b` on Groq, `https://api.groq.com/openai/v1` |
| Prompts | `system_v1` for the draft; `system_v1` and `repair_v1` for the repair |
| Limits | The pipeline's own: 1,500 output tokens and 30 s per request, temperature 0.2, and one retry only after a 429, a 5xx or a timeout |

## Generation

`live_smoke.py generate` calls `answer()` with retrieval and repair off, so the request carries no reference and no repair can follow. The request:

> Write a Pine Script v6 indicator that plots the midpoint of each bar, (high + low) / 2, on the price chart. Draw the line green when the midpoint is above the previous bar's midpoint and red otherwise.

| Result | Value |
| --- | --- |
| Requests | 1 model request, 1 provider request |
| Tokens | 601 input, 441 output |
| `finish_reason` / `stop_reason` | `stop` / `repair_off` |
| Latency | 1,830 ms for the model call and 8,513 ms for the whole `answer()` call. Most of the difference is the checker's first parse in a new process: measured again on the same machine, it took 6.4 s for this script, and a second parse took milliseconds |
| Static check | `passed`: no findings and a plain `//@version=6` declaration |
| Script | [`midpoint_trend.pine`](midpoint_trend.pine), the indicator "Midpoint Trend", SHA-256 `ae3f7c4b32237aa7a4c7f65843ca605db2505ffeec86e2e8275811902fc47915`, as the run saved it |
| Pine Editor | Pasted unchanged on a BANKNIFTY daily chart: "Compiled." and "Added to chart." at 10:57:18, with no visible warnings or errors (owner) |
| Behaviour | Not reviewed yet. One point to check: `nz(midpoint[1])` compares the first bar with 0, so that bar is green although it has no previous bar |

## Controlled repair

`live_smoke.py repair --rule E01` seeds the draft with `tests/fixtures/E01_bad.pine`, which fails to compile with CE10120 because v6 removed the `when` argument of `strategy.entry()`. The test supplied this error; the model did not write it. `answer_from_draft()` then runs the usual repair loop, which allows up to two repair requests.

| Result | Value |
| --- | --- |
| Requests | 1 model request, 1 provider request |
| Tokens | 717 input, 221 output |
| Latency | 1,262 ms for the whole `answer_from_draft()` call |
| Repairs | 1, fixing `E01`; `stop_reason` `no_errors` |
| Static check | `passed`: no findings and a plain `//@version=6` declaration. The seeded draft was kept next to the repair |
| Script | Byte-identical to `tests/fixtures/E01_ok.pine`, SHA-256 `bb9fca10dd749b7f1f25b3c6bf0f12ef8ae1ecb70244659dc48d0b9bbaaf8741`: the model moved the condition into an `if` and changed nothing else. It is not stored again here |
| Pine Editor | "Compiled." and "Updated on chart." at 11:01:41, with no visible errors (owner). `labels/pine_editor.csv` has recorded this exact script as compiling since 2026-11-24, so this repeats that result rather than adding an observation |

## What the runs do not show

- How often generation or repair succeeds: each ran once.
- Retrieval: the knowledge base has not been ingested, and neither request carried a reference.
- A reply near the 1,500-token limit, the embeddings or the judge.
- Whether a strategy makes money. The figures the Pine Editor shows for the repaired strategy are a simulation on one chart.

## Rerunning

From the repository root, run the first line on its own so that nothing pasted after it is read as the key:

```powershell
$secure = Read-Host "Groq API key" -AsSecureString
```

```powershell
$env:CHAT_BASE_URL = "https://api.groq.com/openai/v1"
$env:CHAT_MODEL = "openai/gpt-oss-120b"
$env:CHAT_API_KEY = [System.Net.NetworkCredential]::new("", $secure).Password
.\.venv\Scripts\python.exe review\smoke\live_smoke.py generate --authorize-live-calls
.\.venv\Scripts\python.exe review\smoke\live_smoke.py repair --rule E01 --authorize-live-calls
Remove-Item Env:CHAT_API_KEY; Remove-Variable secure
```

Without `--authorize-live-calls` nothing is sent. `generate` sends at most 2 provider requests and `repair` at most 4, counting one retry per model request. Outputs go to `review/smoke/out/`, which git ignores. A new run is a new sample, so record it separately.
