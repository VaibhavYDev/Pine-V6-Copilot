# Basic strategy construction

## Strategy versus indicator
Use `strategy(...)` to produce order simulations; use `indicator(...)` for visual studies. A strategy can plot indicators too, but an indicator must not call strategy-only order functions.

## Entering on an event
Declare a Boolean signal such as `goLong = ta.crossover(fast, slow)` on every bar. Use `if goLong` followed by a call to `strategy.entry(...)` to request a simulated order.

## Exiting with stop and limit
`strategy.exit(...)` can define stop and limit prices for a named entry. Explicitly distinguish price levels from tick distances. Validate that the exit identifiers refer to intended entries.

## ATR-based protective levels
`strategy.position_avg_price` is `na` while no position is open and gets a value only once an entry fills. With the default settings an entry sent on a bar fills at the next bar's open, so a stop such as `strategy.position_avg_price - atrMultiple * atrValue` is still `na` on the signal bar, and an exit built from it may not be in place on the bar where the entry fills. `strategy()` settings change this timing: `process_orders_on_close` lets an order fill at the close of the bar that sent it, and `calc_on_order_fills` runs the script again after a fill, so later code on that bar can use the new average price. Tick distances passed to `strategy.exit()` as `loss` and `profit` are measured from the entry's fill price instead. Say whether the levels are fixed at entry or follow a moving ATR.

## Order quantity assumptions
Do not guess quantity, leverage, commissions, slippage, stop distances, or execution assumptions from a vague user request. Ask for material missing inputs or disclose the assumptions clearly.

## Backtests are simulations
TradingView backtests depend on bar data, fill assumptions, fees, lookahead, instrument specifications, and history. A strategy compiling successfully does not validate profitability or practical execution quality.

## v6 strategy defaults and limits
Two v6 behaviours change backtests without any compiler error. `margin_long` and `margin_short` default to 100 percent, which can trigger simulated margin calls when equity no longer covers the position; set them explicitly when other margin is intended. A strategy that would exceed 9,000 orders no longer stops with an error: the oldest trades are trimmed from its history, and reading their data returns `na`.

## Absolute and relative exit levels
`strategy.exit()` takes price levels (`limit`, `stop`) and tick distances (`profit`, `loss`). When one exit is given both kinds for the same side, v6 uses whichever level price reaches first; v5 combined them differently, so a migrated strategy can exit at a different price. Give one kind per side unless both are intended.
