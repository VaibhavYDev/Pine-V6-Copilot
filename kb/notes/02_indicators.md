# Common indicator patterns

## Moving averages
`ta.sma(source, length)` smooths values with equal weighting; `ta.ema(source, length)` gives more weight to recent observations. `ta.ema` requires its `length` to be a `simple int` or a weaker-qualified value, such as a constant or an input; a `series int` length is not accepted. Keep length inputs positive and label plots clearly.

## EMA crossover signal
Compute both moving averages on every bar. A crossover signal can be expressed as `ta.crossover(fast, slow)`, while `ta.crossunder(fast, slow)` detects the opposite transition. These signal conditions should be evaluated consistently on each bar.

## RSI oscillator
`ta.rsi(close, length)` is a momentum measure, not a guarantee of reversal. It may lack meaningful values on early bars. A compact RSI pane uses `overlay=false` and threshold guides.

## MACD tuple
`ta.macd(close, fastLength, slowLength, signalLength)` returns a MACD line, signal line, and histogram. Destructure all three outputs before plotting or deriving signals.

## ATR volatility
`ta.atr(length)` measures recent trading ranges. It has price units, not percentage units. Multiplying ATR by a user-selected factor can set a volatility-distance estimate; it does not establish suitable risk for every instrument.

## Plot scope
A `plot()` statement directly in the body of a top-level `if` does not compile: the Pine Editor rejects it with `Cannot use "plot" in local scope` (CE10188). Keep `plot()` out of other local scopes too, such as an `else` branch, a nested block or a function, and keep `plotshape()` and other plotting calls out of every local scope, including an `if` body. Calculate the value or Boolean condition in local logic as needed, then call the plot function at global scope, for example `plot(close > open ? close : na, color=color.green)`.

## Transparency and backgrounds
For conditional shading, use a global `bgcolor(condition ? color.new(color.green, 90) : na)` call. Avoid obsolete `transp=` arguments.
