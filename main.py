"""Hourly Solana bars bot: 6h mean-reversion rotation.

Every 12 bars (first at seq 6, once 6h of history exists) rank the 7 symbols
by their 6-hour return, most negative first. Hold the 3 biggest dippers at
24% of equity each (under the 25% weight cap); sell anything that falls out
of the top 3. Only buy a symbol that actually dipped over 6h (score > 0),
so a broad rally leaves cash idle instead of chasing. Deterministic: no
clock, no randomness, integer quote units throughout.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

LOOKBACK = 6        # bars of history for the dip score
REBALANCE = 12      # bars between rotations
TOP_K = 3           # positions held
WEIGHT_BPS = 2400   # 24% of equity per position (cap is 2500)
SLIPPAGE_BPS = 300  # fills land next bar open; allow a 3% move

history = {}


def on_batch(state, batch):
    for bar in batch["bars"]:
        history.setdefault(bar["symbol"], []).append(int(bar["c"]))
    seq = state.seq
    if state.warming_up or seq < LOOKBACK or (seq - LOOKBACK) % REBALANCE != 0:
        return []
    scores = {}
    for symbol, closes in history.items():
        if len(closes) > LOOKBACK and closes[-1 - LOOKBACK] > 0:
            # dip score in bps: positive when price fell over the lookback
            scores[symbol] = (closes[-1 - LOOKBACK] - closes[-1]) * 10000 // closes[-1 - LOOKBACK]
    ranked = sorted(scores, key=lambda s: (-scores[s], s))
    want = [s for s in ranked[:TOP_K] if scores[s] > 0]
    orders = []
    for symbol, holding in sorted(state.positions.items()):
        if symbol not in want and holding.qty > 0:
            orders.append({"side": "sell", "symbol": symbol, "qty": holding.qty,
                           "max_slippage_bps": SLIPPAGE_BPS})
    target = state.equity * WEIGHT_BPS // 10000
    cash = state.cash
    for symbol in want:
        held = state.positions.get(symbol)
        current = state.value(symbol, held.qty) if held else 0
        room = state.weight_room(symbol)
        amount = min(target - current, room, cash)
        impact = state.impact_bps(symbol, amount) if amount > 0 else None
        if impact is not None and impact > 150:
            continue  # pool too thin for this size; skip rather than pay impact
        if amount > target // 4 and amount >= 1_000_000:
            orders.append({"side": "buy", "symbol": symbol,
                           "notional_quote_units": amount,
                           "max_slippage_bps": SLIPPAGE_BPS})
            cash -= amount
    return orders[:16]


if __name__ == "__main__":
    makefun_bars.run(on_batch)
