# Pine v6 language migration

## Version annotation
Use `//@version=6` when the requested output targets Pine v6, and keep the annotation near the beginning of the script. A script without a version annotation is compiled as Pine version 1, not as the newest version, so code written for v6 must declare it.

## Script declarations
A complete standalone indicator begins with `indicator(...)`, a strategy with `strategy(...)`, or a library with `library(...)`. One valid global declaration describes the script. `study(...)` is a legacy form, not the v6 declaration to generate.

## Boolean conditions
Conditions in v6 require Boolean expressions. For example, write `if bar_index > 0` rather than relying on an integer to behave as a Boolean. This applies to entry guards and alert logic.

## Boolean `na` migration
In v6 a Boolean is not `na`. Code that previously treated `na`, `true`, and `false` as three Boolean states should represent the third state explicitly with an integer or another type instead.

## Removed strategy `when` parameter
Do not pass `when=` to `strategy.entry(...)` or the other applicable v6 order functions. Calculate a Boolean condition and place the order call inside an `if` block.

## Removed `transp` parameter
The former `transp=` parameter has been removed. Use `color.new(baseColor, transparency)` for a color with transparency, for example `plot(close, color=color.new(color.blue, 50))`.

## Duplicate function arguments
Pine v6 rejects a function call that supplies more than one argument for the same parameter. Pass each parameter once, either by position or by name.

## Constant integer division
In v6, dividing one integer constant by another can give a fractional result: `7 / 2` is `3.5`, while the same constant division in v5 gave an integer. The change can alter results without any compiler error, so review calculations that relied on the old result, and convert or round explicitly only when an integer is intended.

## Timeframe strings
The `timeframe.period` value now includes a multiplier, for example `"1D"` rather than `"D"`. Compare timeframe strings carefully; a false comparison may produce no compiler error.

## Lazy `and` and `or`
In v6, `and` and `or` stop as soon as the result is known: if the left operand of `and` is false, or the left operand of `or` is true, the right operand is not evaluated on that bar. A right operand that calls a function relying on its own history, such as `ta.crossover()` or `ta.sma()`, is then skipped on some bars, and its results become inconsistent. Compute such calls on their own line first, then combine the stored results with `and` or `or`.

## History references on literals and fields
Pine v6 does not accept the history-referencing operator `[]` on a literal value, such as `10[1]`; apply it to a series instead, such as `close[1]`. For an object of a user-defined type, take the object's history first and then read the field, as in `(pivot[1]).price`, rather than indexing the field itself.

## `for` loop boundaries
In v6, a `for` loop reads its end value again before each iteration, so an end value that changes while the loop runs, such as the size of an array the loop removes elements from, changes how many times the loop runs. Review any loop whose end value can change inside its body.

## Older function names
Pine v6 does not accept several older names: write `indicator()` instead of `study()`, `request.security()` instead of `security()`, `str.tostring()` instead of `tostring()`, `str.tonumber()` instead of `tonumber()`, and the `?:` operator instead of `iff()`.
