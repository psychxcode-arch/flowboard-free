# FlowScript — apna Pine-style strategy DSL (free)

TradingView Pine Script ka free alternative jo is app ke andar chalta hai.
Ye Pine nahi hai (proprietary language hai) — lekin style aur soch waisi hi hai:
conditions banao, entry/exit define karo, backtest result dekho.

**Safety:** sirf paper simulator hai. Real orders kabhi nahi jate, koi broker connect nahi hota.
Backtest past candles pe delayed/free data se hai — future returns ki guarantee nahi.

## Minimal example

```
strategy("Mera VWAP plan")
longCondition = close > vwap and rsi < 75
shortCondition = close < vwap and rsi > 25

if longCondition
    strategy.entry("Long", strategy.long, qty=50, sl=0.01, tp=0.02)

if shortCondition
    strategy.entry("Short", strategy.short, qty=50, sl=0.01, tp=0.02)

if close < ema20
    strategy.close("Long")
```

## Syntax

- **Indicators (series):** `open high low close volume vwap ema9 ema20 ema50 rsi atr macd macd_signal macd_hist daypct change`
- **Operators:** `> < >= <= == != + - * / %` · `and or not` · parentheses
- **Functions:** `cross(a, b)` (a neeche se upar cross), `crossunder(a, b)`, `abs(x)`, `min/max(a, b)`, `nz(x, fallback)`
- **Assignments:** `myVar = close > ema20` — baad me `if myVar` use karo; variables series hote hain
- **Entry:** `strategy.entry("ID", strategy.long|strategy.short, qty=50, sl=0.01, tp=0.02)`
  - `sl`/`tp` fraction hain: `0.01` = 1%, `0.02` = 2%
  - Condition 3rd positional arg bhi de sakte ho: `strategy.entry("Buy", strategy.long, close > vwap)`
  - Ya `if` block ke andar rakho (sabse saaf tarika)
- **Exit:** `strategy.close("Long")` · `strategy.close("Long", when=close < ema20)`
- **SL/Target alag se:** `strategy.exit("SLTP", from_entry="Long", stop=0.01, limit=0.02)`
- **Comments:** `//` line ke end tak

## Execution model (backtest + auto paper signal)

- Condition bar **close** pe evaluate hoti hai, entry **next bar open** pe fill hoti hai (no lookahead)
- Ek time pe ek hi position (saari strategies ke liye) — realistic single-position assumption
- SL/Target dono ek hi candle me touch hon to **SL pehle** mana jata hai (pessimistic)
- Har trade pe cost model lagu hota hai (default 0.10% round-trip + slippage)
- End of data pe open position mark-to-market dikhta hai — yehi **auto paper signal** hai jab
  "Auto paper signal" on ho: har scan refresh pe latest candles pe strategy dobara chalti hai
  aur open paper position badge me dikhta hai (entry, qty, current P&L)

## No-code builder

Strategy Lab me condition rows banao (indicator + operator + number/indicator) →
side/qty/SL/TP set karo → **Builder → Script** dabao. Wahi script textarea me aa jayegi,
use edit karke custom bhi kar sakte ho.

## Save karna

- **Demo account login:** strategies server pe save hoti hain — phone/laptop/dusre browser me bhi milengi
- **Guest mode:** strategies is browser ke localStorage me save hoti hain

## Limitations

- Ek symbol + ek timeframe per run (5m/15m/daily)
- No pyramiding/add-ons, no bracket-OCO beyond SL/TP, no trailing stop (abhi)
- Daily TF pe `vwap` session-wise nahi hota (daily candles pe vwap = usi din ka cumulative, isliye
  intraday TF strategies ke liye sahi hai)
- Indicators standard definitions hain (Wilder RSI/ATR) — broker chart se 1–2 point farak normal hai
