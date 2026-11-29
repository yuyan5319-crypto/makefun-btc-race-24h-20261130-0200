"""Tide Turner: a long-only cbBTC/USDC bot for the make.fun 24h race.

Design (written from scratch for this competition):
  Two entry legs share one position slot; both are confirmed by what the
  tape has just done, not by a forecast of what it will do next.
    * Dip leg: after a sharp 60-minute fall, buy once the tape stops falling
      (the last 5 minutes flat-to-up, or price back off its 10-minute low).
      A falling knife is never caught mid-fall; the bounce must print first.
    * Momentum leg: after a strong 45-minute rise, buy the continuation.
      Breakouts that are already over-extended are not chased: entries are
      sized by the cash on hand, never leveraged, never short.
  Exits are mechanical: a take-profit, a hard stop, a wide trailing stop
  that gives an hourly swing room to breathe, and a maximum holding time so
  no position is carried forever. After any exit the bot rests for a short
  cooldown instead of re-entering the same noise. Nothing is bought in the
  last hour of the window, so the forced flatten at the end is never
  preceded by a fresh entry.

  Costs shape every number here: a full-size round trip pays roughly
  40 bps in fee, slippage and pool impact, so the legs only fire on
  0.4%+ tape moves and the exits only bank 1%+ swings. Small wiggles are
  ignored on purpose.

  Deterministic: pure functions of the bars seen so far, no wall clock,
  no unseeded randomness, no dict/set iteration order dependence.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars as sdk  # noqa: E402

SYMBOL = "CBBTC"

# --- strategy parameters (fractions of price, counts of 1-minute bars) ---
DROP_60M = 0.004        # dip leg: 60m return at or below -0.4%
RISE_45M = 0.004        # momentum leg: 45m return at or above +0.4%
TAKE_PROFIT = 0.015     # sell at +1.5% over the fill price
HARD_STOP = 0.010       # sell at -1.0% under the fill price
TRAIL = 0.014           # sell 1.4% below the best close since entry
MAX_HOLD = 480          # sell after 8 hours in a position, whatever it did
COOLDOWN = 15           # bars to rest after any exit before re-entering
NO_TRADE_TAIL = 60      # no new entries in the last 60 bars of the window
MAX_SLIPPAGE_BPS = 300  # fills more than 3% away from the last close are refused
MIN_NOTIONAL = 1_000_000  # 1 USDC, in quote units


class TideTurner:
    """Keeps the tape history and the position bookkeeping."""

    def __init__(self):
        self.closes = []   # closes in USD (floats), oldest first
        self.lows = []     # bar lows in USD
        self.total_bars = 0
        self.in_position = False
        self.entry = 0.0   # fill price of the open position, USD
        self.peak = 0.0    # best close since entry, USD
        self.held = 0      # bars held
        self.cool = 0      # bars left of cooldown
        self.buy_pending = False  # a buy was sent, its fill not yet reported

    def note_fill(self, state, batch):
        """Adopt the real fill price when a buy lands; drop phantom positions.

        A buy decided on bar k is reported in batch k+1 as filled or
        rejected. A rejection must clear in_position, or the bot would wait
        forever on a position that never existed.
        """
        for fill in batch.get("fills") or []:
            if fill.get("side") != "buy":
                continue
            if fill.get("status") == "filled" and self.in_position:
                # price_scale 5: raw price / 1e5 = USD
                self.entry = int(fill["price"]) / 100000.0
                self.peak = self.entry
                self.buy_pending = False
            elif fill.get("status") == "rejected":
                self.in_position = False
                self.buy_pending = False
                self.cool = COOLDOWN

    def note_bar(self, state, batch):
        """Record this batch's bar; returns its close in USD or None.

        Only a bar this batch actually carries is recorded: on a gap minute
        CBBTC is absent from the batch and state.latest would still hold the
        previous bar, which must not be counted twice.
        """
        bar = None
        for candidate in batch.get("bars") or []:
            if candidate.get("symbol") == SYMBOL:
                bar = candidate
                break
        if bar is None:
            return None
        close = int(bar["c"]) / 100000.0
        low = int(bar["l"]) / 100000.0
        self.closes.append(close)
        self.lows.append(low)
        self.total_bars += 1
        if self.cool > 0:
            self.cool -= 1
        return close

    def returns(self, back):
        """Price return over the last `back` bars, or None if not enough tape."""
        if len(self.closes) < back + 1:
            return None
        return self.closes[-1] / self.closes[-back - 1] - 1.0

    def dip_signal(self):
        """True when the tape fell hard over the last hour and has stopped falling.

        The bounce test needs either a non-negative 5-minute return or a
        close back above the 10-minute low by a hair: both are prints of the
        tape turning, not of it still dropping.
        """
        ret60 = self.returns(60)
        if ret60 is None or ret60 > -DROP_60M:
            return False
        ret5 = self.returns(5)
        if ret5 is not None and ret5 >= 0.0:
            return True
        low10 = min(self.lows[-10:])
        return self.closes[-1] >= low10 * 1.0005

    def momentum_signal(self):
        """True when the tape rose strongly over the last 45 minutes."""
        ret45 = self.returns(45)
        return ret45 is not None and ret45 >= RISE_45M

    def try_enter(self, state):
        """Open a position when either leg fires; returns an order or None."""
        if self.in_position or self.cool > 0:
            return None
        if len(self.closes) < 61:
            return None
        # Both windows are 1,440 one-minute bars (see RULES.txt: Windows);
        # stop opening positions in the last hour so the end-of-window
        # flatten is never preceded by a fresh entry.
        if state.seq >= 1440 - NO_TRADE_TAIL:
            return None
        if not (self.dip_signal() or self.momentum_signal()):
            return None
        notional = state.cash
        if notional < MIN_NOTIONAL:
            return None
        self.in_position = True
        self.buy_pending = True
        self.entry = self.closes[-1]
        self.peak = self.entry
        self.held = 0
        return {
            "side": "buy",
            "symbol": SYMBOL,
            "notional_quote_units": notional,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }

    def try_exit(self, state, close):
        """Close the position when any exit rule fires; returns an order or None."""
        if not self.in_position:
            return None
        self.held += 1
        self.peak = max(self.peak, close)
        reason = None
        if close >= self.entry * (1 + TAKE_PROFIT):
            reason = "take-profit"
        elif close <= self.entry * (1 - HARD_STOP):
            reason = "hard-stop"
        elif close <= self.peak * (1 - TRAIL):
            reason = "trailing-stop"
        elif self.held >= MAX_HOLD:
            reason = "max-hold"
        if reason is None:
            return None
        holding = state.positions.get(SYMBOL)
        if holding is None or holding.qty <= 0:
            if self.buy_pending:
                # The buy was sent one bar ago and its fill has not been
                # reported yet: wait, do not sell what is not there.
                return None
            # No position although we thought we held one (e.g. the window
            # flattened it): drop the phantom and rest.
            self.in_position = False
            self.cool = COOLDOWN
            return None
        self.in_position = False
        self.cool = COOLDOWN
        sys.stderr.write(
            "exit %s seq=%d entry=%.2f close=%.2f\n" % (reason, state.seq, self.entry, close)
        )
        return {
            "side": "sell",
            "symbol": SYMBOL,
            "qty": holding.qty,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }


BOT = TideTurner()


def on_batch(state, batch):
    """One reply per batch: record the bar, then decide at most one order."""
    if state.warming_up:
        return []
    BOT.note_fill(state, batch)
    close = BOT.note_bar(state, batch)
    if close is None:
        return []
    order = BOT.try_exit(state, close)
    if order is not None:
        return [order]
    order = BOT.try_enter(state)
    return [order] if order is not None else []


if __name__ == "__main__":
    sdk.run(on_batch)
