"""Deep-dip absorption bot for the solana-bars-1h replay harness.

Hourly crypto bars mean-revert far more often than they trend, so this bot
mostly waits in cash and only buys a symbol that has fallen well below its
12-hour high and is already bouncing off the low (green bar, close in the
upper part of its range). Exits are quick: a small take-profit, a stop, a
trailing give-back limit, or a time stop. When the whole basket is trending
up, the dip threshold shallows, size grows a little, and winners get more
room, so a rising tape is not missed entirely. In a falling tape size is
cut hard. Everything is deterministic: fixed thresholds, sorted candidates,
no clock, no randomness, no network.
"""

import json
import math
import statistics
import sys

# Tuned on the kit's dev window plus rolling 72-hour slices of it, and on a
# mirrored (uptrend) twin of that window; see README for the numbers.
DIP = 0.025          # buy only at least this far under the 12h high
DIP_BULL = 0.018     # shallower dips count in an uptrend
TAKE = 0.012         # take-profit
TAKE_BULL = 0.025
STOP = 0.015         # stop-loss
TRAIL = 0.020        # give-back from the best close since entry
HOLD = 8             # time stop, bars
HOLD_BULL = 12
SIZE = 0.22          # fraction of equity per position
SIZE_BULL = 0.24
BEAR_SCALE = 0.4     # size multiplier when the basket is falling
MAX_POS = 3
COOLDOWN = 3         # bars before re-buying a symbol just sold
BULL_MARKET = 0.01   # median 12h basket return that counts as an uptrend
BEAR_MARKET = -0.01
SLIPPAGE_BPS = 250


class Bot:
    def __init__(self, hello):
        self.symbols = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.warmup = hello.get("warmup_bars", 0)
        self.bars = {name: [] for name in self.symbols}
        self.held = {}      # symbol -> [entry_price, entry_seq, bull, peak_close]
        self.sold_at = {}
        self.pending_mode = {}
        self.orders_sent = 0
        self.counter = 0
        self.peak_equity = 0

    def value(self, symbol, qty, price):
        info = self.symbols[symbol]
        scale = 10 ** (info["qty_scale"] + info["price_scale"] - self.quote_scale)
        return qty * price // scale

    def ret(self, symbol, k):
        hist = self.bars[symbol]
        if len(hist) <= k:
            return None
        return hist[-1][3] / hist[-1 - k][3] - 1.0

    def decide(self, batch):
        seq = batch["seq"]
        for bar in batch["bars"]:
            hist = self.bars.setdefault(bar["symbol"], [])
            hist.append((int(bar["o"]), int(bar["h"]), int(bar["l"]), int(bar["c"])))
            del hist[:-48]
        account = batch["account"]
        cash = int(account["cash_quote_units"])
        equity = int(account["equity_quote_units"])
        positions = {p["symbol"]: int(p["qty"]) for p in account["positions"]}

        # Track entries from the first batch a position shows up in; that
        # batch's bar open is (close to) the fill price.
        for name in list(self.held):
            if name not in positions:
                del self.held[name]
        for name in positions:
            if name not in self.held and self.bars.get(name):
                opening = self.bars[name][-1][0]
                self.held[name] = [opening, seq, self.pending_mode.pop(name, False),
                                   self.bars[name][-1][3]]
        if seq < self.warmup:
            return []

        basket = [self.ret(name, 12) for name in self.symbols]
        basket = [r for r in basket if r is not None]
        market = statistics.median(basket) if basket else 0.0
        bull = market > BULL_MARKET

        orders = []
        selling = set()
        for name, qty in sorted(positions.items()):
            if name not in self.held or not self.bars.get(name):
                continue
            entry, since, was_bull, peak = self.held[name]
            close = self.bars[name][-1][3]
            peak = max(peak, close)
            self.held[name][3] = peak
            pnl = close / entry - 1.0
            age = seq - since
            take = TAKE_BULL if was_bull else TAKE
            hold = HOLD_BULL if was_bull else HOLD
            if pnl >= take or pnl <= -STOP or age >= hold or close / peak - 1.0 <= -TRAIL:
                orders.append(self.order("sell", name, qty))
                selling.add(name)
                self.sold_at[name] = seq

        self.peak_equity = max(self.peak_equity, equity)
        room = MAX_POS - (len(positions) - len(selling))
        # Drawdown brake: well before the 25% guardrail, stop opening new
        # positions and let the exits above flatten what is held.
        if room <= 0 or equity <= 0 or equity < self.peak_equity * 0.85:
            return orders
        dip_needed = DIP_BULL if bull else DIP
        # Guardrail insurance: if the tape stayed too quiet to reach the
        # minimum trade count, accept shallower dips late in the window.
        scored_bar = seq - self.warmup
        if scored_bar >= 44 and self.orders_sent < 8:
            dip_needed = min(dip_needed, 0.010)
        size = SIZE_BULL if bull else SIZE
        if market < BEAR_MARKET:
            size *= BEAR_SCALE

        candidates = []
        for name in sorted(self.symbols):
            hist = self.bars.get(name) or []
            if name in positions or len(hist) < 13:
                continue
            if seq - self.sold_at.get(name, -99) <= COOLDOWN:
                continue
            open_, high, low, close = hist[-1]
            span = high - low
            upper = (close - low) / span if span > 0 else 0.5
            high12 = max(b[1] for b in hist[-12:])
            dip = close / high12 - 1.0
            r3, r12 = self.ret(name, 3), self.ret(name, 12)
            if dip > -dip_needed or close <= open_ or upper < 0.55:
                continue
            if r12 is None or r12 <= -0.07 or r3 is None or r3 <= -0.02:
                continue
            moves = [math.log(hist[j][3] / hist[j - 1][3])
                     for j in range(len(hist) - 11, len(hist))]
            vol = statistics.pstdev(moves) if len(moves) > 1 else 0.01
            candidates.append((-dip / max(vol, 0.002), name))
        candidates.sort(key=lambda item: (-item[0], item[1]))

        budget = cash
        for _, name in candidates[:room]:
            amount = min(int(equity * size), int(budget * 0.98))
            held_value = self.value(name, positions.get(name, 0),
                                    self.bars[name][-1][3]) if name in positions else 0
            amount = min(amount, equity // 4 - held_value)  # 25% weight cap
            if amount < 1_000_000:  # harness minimum notional
                continue
            orders.append(self.order("buy", name, amount))
            self.pending_mode[name] = bull
            budget -= amount
        return orders

    def order(self, side, symbol, amount):
        self.counter += 1
        self.orders_sent += 1
        key = "notional_quote_units" if side == "buy" else "qty"
        return {"side": side, "client_id": f"d{self.counter}", "symbol": symbol,
                key: str(amount), "max_slippage_bps": SLIPPAGE_BPS}


def main():
    bot = None
    for line in sys.stdin:
        if not line.strip():
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch" and bot is not None:
            reply = {"type": "reply", "seq": msg["seq"], "orders": bot.decide(msg)}
            sys.stdout.write(json.dumps(reply, separators=(",", ":")) + "\n")
            sys.stdout.flush()
        elif kind == "done":
            return


if __name__ == "__main__":
    main()
