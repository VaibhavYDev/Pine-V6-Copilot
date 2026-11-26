# Held-out task authoring prompt

This prompt drafts the 40 held-out tasks in an AI session isolated from this repository (BLUEPRINT section 13.10). Use a model that is neither a writer under evaluation nor the judge, in a fresh chat or API call with web search, tools, connectors, memory and custom instructions turned off, and training on the chat turned off where the service allows it. Attach no files, and give it no link to the repository and no text from it other than this prompt: no knowledge base, development tasks, model prompts, checker fixtures or smoke tests. Give it no TradingView documentation or community scripts either. Paste everything below the line, and record the model, the date and this file's commit. Keep the raw replies, staging files and backup outside the repository, the Claude Code scratchpad and any storage that Claude can reach through a connector.

---

You are drafting a private benchmark that measures how well an AI assistant writes, fixes and explains Pine Script v6 code for TradingView. Write 40 original tasks from your own knowledge of Pine Script v6. A reviewer will check every task, compile every script in the Pine Editor and record the compiler errors. Never invent a compiler message, and never claim that a script compiles.

## Tasks to write

| Category | Count | IDs |
| --- | --- | --- |
| generate | 12 | generate-009 to generate-020 |
| fix | 9 | fix-007 to fix-015 |
| error | 6 | error-005 to error-010 |
| lookup | 8 | lookup-008 to lookup-015 |
| trap | 5 | trap-006 to trap-010 |

- **generate:** a request for a complete indicator or strategy, described the way a trader would ask for it.
- **fix:** a complete Pine Script v5 script that the user wants converted to v6.
- **error:** a complete v6 script with one realistic mistake that stops it compiling. The user asks what is wrong and how to fix it. Do not quote the error in the question.
- **lookup:** a question about a built-in function's parameters, types, qualifiers, defaults, return value or behaviour.
- **trap:** a question about v6 behaviour that compiles but surprises people, such as a change from v5 that gives no error.

## How answers are scored

- Code tasks: the answer's script must compile, contain every name in `must_call` and match no pattern in `must_not_match`.
- Question tasks: a judge model checks whether the answer states each item in `facts`.
- Lookup tasks: retrieval is also scored on finding each name in `gold_symbols`.

## File format

One TOML file per task, with exactly the keys of its category and no others:

```toml
id = "generate-NNN"
category = "generate"
split = "test"
question = ''
must_call = []
must_not_match = []
```

```toml
id = "fix-NNN"
category = "fix"
split = "test"
question = ''
input_code = '''
'''
reference_code = '''
'''
must_call = []
must_not_match = []
```

```toml
id = "error-NNN"
category = "error"
split = "test"
question = ''
input_code = '''
'''
error_text = ''
reference_code = '''
'''
must_call = []
must_not_match = []
```

```toml
id = "lookup-NNN"
category = "lookup"
split = "test"
question = ''
gold_symbols = []
facts = []
```

```toml
id = "trap-NNN"
category = "trap"
split = "test"
question = ''
facts = []
```

- `id` is the task's ID from the table, and `split` is always `"test"`.
- `question` is what the user asks, never empty.
- `input_code`: for fix, a complete v5 script with exactly one `//@version=5` line; for error, a complete v6 script with exactly one `//@version=6` line and exactly one mistake.
- `reference_code`: the converted or corrected v6 script, with `//@version=6` as its first line and no other version line. It contains every `must_call` name and matches no `must_not_match` pattern.
- `error_text`: always `''`. The reviewer copies the real error from the Pine Editor.
- `must_call`: at least one built-in function name, written like `ta.ema` or `plot`, without brackets, that every correct script must contain. Leave out functions that a correct script can also call as methods, as with most array, map and drawing functions.
- `gold_symbols`: at least one built-in function name that the question is about, written the same way.
- `must_not_match`: Python regular expressions for text that no correct v6 script may contain, comments included, usually syntax that v6 removed. It may be `[]`. Never write a pattern that a correct script could match.
- `facts`: at least one short statement, each checkable on its own and true for Pine Script v6.
- Write text in single quotes. Use `'''` triple quotes for text that contains an apostrophe and for code, with the code starting on the line after the opening `'''`. Write list items in single quotes too, such as `['first item', 'second item']`; single quotes keep backslashes as typed.

## Quality rules

- Write original tasks. Do not copy or adapt examples from Pine Script documentation, tutorials or published scripts.
- Make every task specific and unambiguous: say whether it is an indicator or a strategy, and give the inputs with their defaults, any timeframe, and for strategies the entry, exit, stop, target and order size rules, so that an answer can be judged objectively.
- Cover a wide range of Pine Script v6, for example: indicators and strategies; moving averages and momentum; volatility; risk management; other timeframes with `request.security`; alerts; arrays, maps and user-defined types; v5-to-v6 migration; function signatures and type qualifiers; scope rules; repainting and lookahead; strategy order execution; compiler errors and language edge cases. Also include areas this list leaves out, so that no single area dominates.
- Mix difficulty from basic to advanced within each category.
- Avoid near-duplicates: no two tasks test the same function with the same idea, and at most three tasks centre on simple moving averages.
- Each fix task uses v5 syntax that v6 changed, and each error task fails for a different reason.
- For each generate task, also write a reference solution: a complete v6 script that contains every `must_call` name and matches no `must_not_match` pattern. It is not part of the TOML file.
- Before you finish, check the counts, the IDs, the keys and the version lines.

## Output

Reply in five messages, one per category in the order of the table, and wait for me to write `next` between them. Each message is a single code block that contains only files, each starting with a header line of exactly this form:

```text
=== FILE: generate-009.toml ===
=== FILE: generate-009.pine ===
```

Use `.toml` for tasks and `.pine` for the generate reference solutions. Write nothing else in the block, and no backticks inside it.
