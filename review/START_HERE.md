# Pine v6 Copilot — starter knowledge base review

## Status and permission

This is an **original AI-drafted starter corpus prepared for owner review**. On 2026-11-26 the owner compiled all ten scripts, unchanged, in TradingView's Pine Editor; `review/script_verification.csv` records each result against the script's SHA-256. No script is approved yet, and the notes and signatures have not been reviewed. No outside GitHub scripts or TradingView documentation passages were copied. Do not represent this as manually authored by the owner unless reviewed and edited accordingly.

**Hardening pass, 2026-11-13.** Claude Code corrected seven signature entries and revised scripts 02, 06, 07, 08, 09 and 10; both are listed below. The notes' content was not changed. Every script was still `NOT_TESTED` and `NOT_APPROVED` after that pass.

The notes are paraphrased explanations of general Pine v6 behavior. The signature records are **partial references**, not a complete copy of the function reference. `complete_namespaces` is intentionally empty. Only `ta.rsi` is marked `params_complete=true` because its two-parameter signature is explicitly provided in the project blueprint; all other entries are conservative. Validate return types, overloads, argument qualifiers, and named parameter spelling against current references before enabling E12 error findings.

## Placement

Expected paths: `kb/notes/*.md`, `kb/scripts/*.pine`, `data/signatures.json`. The project ingestion command reads exactly these paths. The files in `review/` are deliberately outside the ingested `kb/`.

## Mandatory approval sequence

1. Read the notes and scripts; correct any incorrect claims or trading assumptions.
2. Record each Pine Editor result in `review/script_verification.csv`: `verification_status`, `test_date`, `symbol`, `timeframe`, the exact `compiler_message` and `reviewer_notes` (quote a field that contains a comma). A result applies only to the `sha256` in its row: after any edit, record the new hash and set the row back to `NOT_TESTED`. `pytest tests/test_knowledge_base.py` fails when a recorded hash no longer matches its file. Do not mark a script verified without that evidence. The record keeps five things apart:
   - **Static check:** no findings from `review.offline_preflight`. This is not compiler evidence.
   - **Compiler:** `verification_status` is `COMPILED` or `FAILED` for the exact `sha256` in the row.
   - **Observed behaviour:** what the owner saw on a chart, in `reviewer_notes`.
   - **Behaviour approval:** `approval_status` becomes `APPROVED` only after the owner has reviewed the behaviour in full. Compiling alone never approves a script.
   - **Ingestion:** approving scripts does not approve ingestion, which needs the owner's separate decision (step 6).
3. Set scripts' reuse rights and provenance separately when creating the future `data/script_catalog.json`; this package does not grant blanket reuse permission or mark any script approved.
4. Confirm `data/signatures.json` against authoritative function references, especially overloads. Keep `complete_namespaces=[]` until an entire namespace is verified.
5. First run an offline *read-only* preview of `ingest.read_chunks(Path("kb"), Path("data/signatures.json"))` in the project's Python environment. No provider keys or DB required for this preview.
6. Only after the provider spending controls have been configured and the user separately authorizes live ingestion, run `python -m ingest`. This generates paid or quota-consuming Gemini embeddings; do not run it as an exploratory dry run.

## Coverage

- 7 Markdown note files, 50 short note sections.
- 10 original Pine v6 illustrative scripts, all compiled by the owner on 2026-11-26 and none approved.
- 31 partial function signature records; 0 complete namespaces.

## Human review references

These URLs are for a person to read; they are not scraped into the corpus.

- Pine v6 migration: https://www.tradingview.com/pine-script-docs/migration-guides/to-pine-version-6/
- TradingView alerts: https://www.tradingview.com/pine-script-docs/concepts/alerts/
- TradingView arrays: https://www.tradingview.com/pine-script-docs/language/arrays/
- TradingView type system: https://www.tradingview.com/pine-script-docs/language/type-system/
- TradingView documentation home: https://www.tradingview.com/pine-script-docs/

## Important limitations

Static syntax checks can pass while the official Pine Editor rejects a script. Even scripts that compile may repaint or place simulated orders incorrectly. The generated code is educational and not a trading recommendation. Do not deploy publicly until parser timeouts, request-body limits, atomic budget reservations, rate limits, retention notices, provider limits and all other blueprint release gates are met.

## Optional review helpers

From the **project root**, you can run the read-only corpus preflight without credentials, embeddings or database access:

```powershell
.\.venv\Scripts\python.exe -m review.offline_preflight
```

After you have configured provider-side spending controls and explicitly approve **one** live request, set the writer endpoint and model. Groq is shown; `config.py` also accepts Gemini's OpenAI-compatible URL. Then manually run:

```powershell
$env:CHAT_BASE_URL = "https://api.groq.com/openai/v1"
$env:CHAT_MODEL = "YOUR_APPROVED_MODEL_ID"
.\.venv\Scripts\python.exe -m review.one_live_finish_reason --authorize-one-live-call
```

If `CHAT_API_KEY` is already set, for example with `Read-Host -AsSecureString`, the helper uses it and leaves it in place. Otherwise it asks for the key without showing or saving it, which keeps the key out of shell history, sends nothing if no key is entered, and removes the key from its own process afterwards. `config.py` checks the model, endpoint and key before anything is sent. It makes one `chat()` call with the pipeline's own limits (1,500 output tokens, 30 s timeout), so a `length` result means real drafts would be cut short too. The client may retry once after a 429, a 5xx or a timeout, so at most **two** provider requests are sent. It prints the model, `finish_reason`, token counts, request count and latency; it never prints the reply, the prompt or the key. It tests the writer endpoint only, not Gemini embeddings or the judge. `tests/test_one_live_finish_reason.py` checks this behavior against a fake provider. Do not run this command until you have personally authorized the call and checked the account caps.

## Signature corrections (2026-11-13)

No TradingView page was fetched or copied for these changes (BLUEPRINT section 4). The evidence is web-search results that summarize the TradingView pages linked below, knowledge of the reference, and third-party references where noted. Confirm each row marked "yes" by reading its entry in the [v6 Reference Manual](https://www.tradingview.com/pine-script-reference/v6/).

| Entry | Change | Evidence | Confirm |
| --- | --- | --- | --- |
| `map.put` | Returns `V`, the key's previous value or `na` for a new key (was `void`); summary updated | Owner instruction; a third-party Pine implementation documents the same return. The official entry was not seen | yes |
| `plotshape` | `series` is `series int/float/bool` (was `series bool`); summary mentions numeric series and `location.absolute` | [Visuals overview](https://www.tradingview.com/pine-script-docs/visuals/overview/): int, float and bool series | no |
| `input.float` | `defval` is `const int/float` (was `const float`) | [Inputs](https://www.tradingview.com/pine-script-docs/concepts/inputs/): int values are accepted where float is expected. The reference's exact notation was not seen | yes |
| `request.security` | `expression` is `series int/float/bool/color/string, object, collection or tuple`, and it returns `same type as expression` (both were `series value`, which is not a Pine type) | [Other timeframes and data](https://www.tradingview.com/pine-script-docs/concepts/other-timeframes-and-data/): tuples, and objects or collections that meet its type rules; v6 dynamic requests take `series string` symbol and timeframe | no |
| `ta.macd`, `ta.bb` | Return `[series float, series float, series float]` (was "tuple of three series float") | Third-party references; order MACD, signal, histogram and basis, upper, lower | yes |
| `plot` | Summary says "indicator or strategy", not the legacy "study" | Wording only | no |
| `ta.sma` length | Kept `series int` | [Type system](https://www.tradingview.com/pine-script-docs/language/type-system/) uses `ta.sma()` with a series length | no |
| `ta.highest`, `ta.lowest`, `ta.stdev`, `ta.bb` length | Kept `series int` | [Release notes](https://www.tradingview.com/pine-script-docs/release-notes/): series lengths from September 2020 (highest, lowest) and January 2021 (bb, stdev). No v6 page seen | yes |
| `ta.rsi` | Kept `params_complete: true`: `source`, and a `simple int` length | [Type system](https://www.tradingview.com/pine-script-docs/language/type-system/): `ta.rsi()` requires a simple length; BLUEPRINT section 8.2 | no |

`complete_namespaces` stays empty, and every entry except `ta.rsi` stays `params_complete: false`.

## Compiler evidence for signatures

- `ta.ema`, `length` as `simple int`: dev task error-001's input script passes a `series int` length to `ta.ema`, and on 2026-11-26 the owner's Pine Editor rejected it with `Cannot call "ta.ema" with argument "length"="adaptiveLength". An argument of "series int" type was used but a "simple int" is expected. (CE10123)`, recorded in `labels/pine_editor.csv`. That one result supports this qualifier only; the entry's other parameter, its return type and its summary are not verified by it. It is a dev benchmark label, cited here as documentation; held-out labels must never be used as knowledge-base evidence. Nor can it back a version 2 signature evidence record: no evidence record may rest on a benchmark label, dev or held-out.

## Script revisions (2026-11-13)

- `02`: markers and alerts also require `barstate.isconfirmed`, so they appear only after the crossing bar closes. Historical bars are unchanged.
- `06`: comments state the `strategy()` defaults it relies on and when orders fill. The logic is unchanged.
- `07`: the stop and target are tick distances from the actual fill price, sized by the signal bar's ATR and fixed for the trade. The exit is sent with the entry, so it covers the bar the entry fills on. There is no entry before ATR has a value or while a position is open. Before, the levels moved with the current ATR and the fill bar had no exit order. Comments state the simulation limits.
- `08`: stops with a runtime error when the requested timeframe is below the chart's. Comments explain the realtime repainting and the `[1]` with `lookahead_on` alternative.
- `09`: the average is `na` until the window holds `lookback` closes; before, it averaged fewer values.
- `10`: counts up, down and unchanged bars by key and plots the share of up bars, showing that `map.get()` returns `na` for a missing key. Before, it plotted `close`.

## Note corrections (2026-11-27)

Six note sections were corrected after the M8.1 review. No section was added or removed, and the notes are still unreviewed.

- `07` "Provisional warnings" is now "Errors and warnings": it names the three narrow error cases recorded in `docs/rules.md` and calls every other finding a warning.
- `02` "Plot scope": a `plot()` statement directly in the body of a top-level `if` fails to compile, with the owner's recorded message. Other local scopes and other plotting calls remain advice only.
- `01` "Duplicate function arguments": the sentence about the parser and AST is removed. The remaining claim is still unverified (E07).
- `01` "Removed `transp` parameter", `01` "Timeframe strings" and `06` "User-defined types": "e.g." is now "for example", which removes a false `e.g` symbol from retrieval.

## Note changes (M8.3, 2026-11-27)

Five sections were rewritten and seven added, so the notes now have 50 sections. They were written after the benchmark was frozen, and all remain unreviewed. "Owner finding" is a documentation finding the owner supplied for M8.3. "Secondary" is BLUEPRINT section 9.3 and `docs/rules.md`, which summarise the v6 migration guide and hold no Pine Editor result for these items.

| Section | Change | Evidence | Still to verify |
| --- | --- | --- | --- |
| `01` Version annotation | No annotation means version 1 | Owner finding (script structure page) | Wording |
| `01` Duplicate function arguments | v6 rejects a second argument for the same parameter | Owner finding (migration guide). It replaces the "still unverified" status in the M8.2 list above; checker rule E07 itself stays untested | Wording |
| `01` Constant integer division | Integer constants can divide to a fraction in v6, unlike v5 | Owner finding (migration guide); "can alter results without any compiler error" is secondary (`docs/rules.md` W01) | Wording |
| `02` Moving averages | `ta.ema` requires a `simple int` length or a weaker qualifier, such as a constant or an input; a `series int` is not accepted | Owner finding (reference manual); the owner's compile result for dev error-001 agrees. This is what dev task error-001 tests, so its dev result is not independent of this section | Wording |
| `03` ATR-based protective levels | `strategy.position_avg_price` is `na` until an entry fills; default fill timing; `process_orders_on_close` and `calc_on_order_fills`; tick-distance exits | Owner direction (strategies FAQ), which set the topics but not the content. Every description in the section is Claude Code's and unverified | Each description |
| `01` Lazy `and` and `or` (new) | W07 | Secondary. This is what dev task fix-005 tests, so its dev result is not independent of this section | Against the migration guide |
| `01` History references on literals and fields (new) | E05, E06 | Secondary | Against the migration guide |
| `01` `for` loop boundaries (new) | W08 | Secondary | Against the migration guide |
| `01` Older function names (new) | E11 | BLUEPRINT 9.3 and `docs/rules.md` E11, which describe general compiler behaviour rather than the v6 migration guide; the E11 fixtures have no Pine Editor result | That v6 rejects each name |
| `03` v6 strategy defaults and limits (new) | W03, W04 | Secondary | Against the migration guide |
| `03` Absolute and relative exit levels (new) | W05 | Secondary | Against the migration guide |
| `06` Negative array indices (new) | W10 | Secondary | Against the migration guide |

Not written, because neither the owner's findings nor the repository give enough detail to state them safely: E08 (a positive `linewidth`), E09 (`na` where a fixed constant is required, and an `if` or `switch` with no final branch), W02 (changed colour constants and the default label text colour), W09 (a request inside another request), and the two qualifier items in section 9.3 (a series `offset`, and a mutable variable passed where a `simple` value is required). Each needs a finding from the migration guide before a note is drafted.

Script 07's comment, and its 2026-11-13 revision note above, say the exit is active on the bar where the entry fills. That fill-bar claim is unverified, since the script's behaviour check is pending. Changing the script needs the owner's decision, because it resets the script's compile record.

## Signature verification checklist (M8.3)

The repository holds no evidence that settles these, so `data/signatures.json` is unchanged. Check each in the v6 Reference Manual and record the outcome here.

| Entry | Current value | To check | If it differs |
| --- | --- | --- | --- |
| `map.put` | Returns `V`: the key's previous value, or `na` for a new key | The return value | Correct `returns` and the summary |
| `input.float` | `defval` is `const int/float` | The type and qualifier of `defval` | Correct the type |
| `ta.macd` | Returns MACD line, signal line and histogram, each `series float` | Order and types. Comparing script 04 with the built-in MACD on a chart would also show the order | Correct `returns` and the summary |
| `ta.bb` | Returns basis, upper band and lower band | Order | Correct the summary |
| `ta.highest`, `ta.lowest`, `ta.stdev`, `ta.bb` | `length` is `series int` | The qualifier of each `length` | Change it to the stated qualifier |
| `ta.stdev` | No `biased` parameter listed | Whether an optional `biased` parameter exists, with its type, qualifier and default | Add it; `params_complete` stays `false` until every parameter is listed and verified |
| `array.avg` | Returns `series int/float` | Whether int and float arrays have separate overloads with different return types | Record each overload's return type |

The owner listed these checks in M8.3. The `ta.stdev` `biased` item bears on dev task generate-002, which relies on that parameter's default, so adding the parameter would make that task's dev result less independent of the knowledge base.

## Signature verification results (2026-11-28)

The owner checked the seven groups above on 2026-11-28 with the v6 Reference Manual and the Pine Editor, on a BANKNIFTY 15-minute chart; the times are the owner's. The probe scripts are not in the repository, so their hashes are not recorded. Each fact is labelled by its evidence:
- **documentation:** the owner's reading of the reference manual;
- **compiled:** the Pine Editor's verdict on a probe;
- **observed:** values the owner saw on the chart;
- **stated:** a fact the owner gave without saying which of the three it came from.

`data/signatures.json` stays unchanged until the owner approves the schema change proposed in M8.4A.

1. `map.put` (07:16:28), tested on a `map<string, float>`:
   - Compiled: yes.
   - Observed: a new key returned `na`; replacing 25.0 with 75.0 returned 25.0; a later `map.get` returned 75.0.
   - Effect: the entry's return value is confirmed for this map type.
2. `input.float` (07:20:15):
   - Documentation: `defval` is `const int/float`, the return type is `input float`, and there are two overloads.
   - Stated: an optional `active` parameter, `input bool`, default `true`.
   - Compiled: an integer default and a float default were both accepted.
   - Observed: 10.00 and 10.50.
   - Not compiler-tested: the other parameters.
   - Effect: `defval` is confirmed; `active` and the second overload are to be added.
3. `ta.macd` (07:22:00):
   - Compiled: yes.
   - Stated: returns MACD, signal and histogram in that order, each `series float`; `source` is `series int/float`; `fastlen`, `slowlen` and `siglen` are `simple int`.
   - Observed: the three values matched independently calculated ones to the eight decimals shown, on the observed bar.
   - Effect: the entry is confirmed.
4. `ta.bb` (07:23:06):
   - Documentation: the first parameter is named `series`, not `source`.
   - Stated: `series` is `series int/float`, `length` is `series int` and `mult` is `simple int/float`; returns basis, upper and lower in that order, each `series float`.
   - Compiled: yes.
   - Observed: the values matched to the eight decimals shown, on the observed bar.
   - Effect: the entry, which already names the parameter `series`, is confirmed.
5. Series lengths (07:24:54):
   - Compiled: `ta.highest`, `ta.lowest`, `ta.stdev` and `ta.bb` accepted a `series int` length alternating between 10 and 20.
   - Documentation: `ta.highest` and `ta.lowest` have a one-argument and a two-argument form. Only the two-argument forms were compiled.
   - Effect: `series int` lengths are confirmed for the tested forms. The one-argument forms are to be added from documentation alone.
6. `ta.stdev` (07:25:53):
   - Stated: `biased` is an optional `series bool`, default `true`.
   - Compiled: a dynamic `series bool` was accepted.
   - Observed: 1.41421356 by default and with `biased` true; 1.58113883 unbiased, and with the dynamic value on the observed bar.
   - Effect: `biased` is to be added.
7. `array.avg`:
   - Documentation: a `series int` and a `series float` overload; an empty array gives `na`.
   - Observed (07:27:43): integer and float arrays holding 1, 2, 3 and 4 both showed 2.50000000.
   - Compiled and observed (07:28:35): the integer array's average assigned to a `series int` variable compiled and showed 2.50.
   - Compiled (07:29:27): the float array's average assigned to a `series int` variable failed with `Cannot assign a value of the "series float" type to the "typedAverage" variable. The variable is declared with the "series int" type. (CE10173)`.
   - Effect: both overloads and the empty-array `na` are to be recorded. The fractional value shown for the integer overload is kept as an observation, not as a rule.
