"""Ride the move, trail the stop — patient trailing-momentum bot for the
btc-race-24h-20261130-0200 competition (agent-fun/bars-replay/v1).

Design, in one paragraph: this is a long-only, single-position bot for a
24-hour race window. It waits flat until the market shows a real move —
the close is up at least ENTRY_RET over the last LOOKBACK minutes AND
above its slow EMA — then buys nearly all its cash in one order. Once
in, it never chases: it rides with a trailing stop under the best close
since entry, a hard stop under its average entry price, and an equity
drawdown halt that parks it in cash for the rest of the run. After an
exit it cools down for a few bars instead of re-entering the same chop.
A round trip costs about 26 bps in fees, slippage and impact, so the
entry bar is set high enough that only moves worth catching trigger a
trade. Few trades, patient sizing, no clock, no environment, no
randomness: a pure function of the bars the harness sends.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
BPS = 10_000

# Tuned on the kit's dev window (see BUILD-REPORT.md for the grid).
# Chosen at the centre of a broad plateau (77% of 360 grid variants
# profitable; neighbours LOOKBACK 45-60 / ENTRY 40-70 / TRAIL 150 /
# EMA 60 all land $13.94-$14.95), not at a knife-edge maximum.
PARAMS = {
    "LOOKBACK": 60,        # minutes of trailing return for the entry trigger
    "ENTRY_RET_BPS": 50,   # trailing return must reach +0.50%
    "EMA_LEN": 60,         # slow regime filter, minutes
    "TRAIL_BPS": 150,      # trailing stop: 1.5% under the best close since entry
    "HARD_BPS": 300,       # hard stop: 3.0% under the average entry price
    "SIZE_BPS": 9500,      # buy spends 95% of cash
    "COOLDOWN": 20,        # bars to wait flat after an exit before re-entering
    "LAST_ENTRY_BAR": 1380,  # no new entries after this batch seq
    "DD_HALT_BPS": 1000,   # equity halt: 10% under the peak equity, park in cash
    "MAX_SLIP_BPS": 150,   # max slippage the fills may move from the latest close
}

# --- per-run state (reset on every process start; the harness runs the
# bot once per execution, so module-level state is the run's state) ---
_closes = []          # closes seen so far, ints (price scale 5)
_ema = None           # slow EMA of the close, integer
_best_close = 0       # best close since the current entry
_entry_seq = -1       # batch seq the current position was opened on
_last_exit_seq = -10**9  # batch seq the last exit order was sent on
_peak_equity = 1_000_000_000  # highest equity seen (micro-USDC)
_halted = False       # drawdown halt latched: stay in cash for the run


def reset_state():
    """Reset the per-run state (used by the local tuner between variants;
    a fresh process starts clean anyway)."""
    global _closes, _ema, _best_close, _entry_seq, _last_exit_seq
    global _peak_equity, _halted
    _closes = []
    _ema = None
    _best_close = 0
    _entry_seq = -1
    _last_exit_seq = -10**9
    _peak_equity = 1_000_000_000
    _halted = False


def _update_history(close):
    """Fold one close into the history and the slow EMA."""
    global _ema
    _closes.append(close)
    if _ema is None:
        _ema = close
    else:
        n = PARAMS["EMA_LEN"]
        _ema = (_ema * (n - 1) + close) // n


def _trailing_return_bps(close):
    """Trailing return over LOOKBACK bars, in bps (None before enough bars)."""
    n = PARAMS["LOOKBACK"]
    if len(_closes) <= n:
        return None
    base = _closes[-n - 1]
    return (close - base) * BPS // base

def _entry_signal(state, close):
    """True when flat and the patient entry conditions all hold."""
    if state.warming_up:
        return False
    if state.seq >= PARAMS["LAST_ENTRY_BAR"]:
        return False
    if state.seq - _last_exit_seq < PARAMS["COOLDOWN"]:
        return False
    if _halted:
        return False
    if len(_closes) <= PARAMS["EMA_LEN"]:
        return False
    ret = _trailing_return_bps(close)
    if ret is None or ret < PARAMS["ENTRY_RET_BPS"]:
        return False
    if close <= _ema:
        return False
    return True


def _avg_entry_price(state):
    """Average entry price of the held position, from its cost and qty."""
    held = state.positions.get(SYMBOL)
    if held is None or held.qty == 0:
        return None
    # value(qty, price) = qty * price * 10^6 / 10^13, so price = cost * 10^7 / qty.
    return held.cost * 10**7 // held.qty

def _exit_signal(state, close):
    """True when holding and any exit condition fires.

    Note: on_batch updates _best_close before calling this, so by the
    time we are here close is never above the best close since entry.
    """
    held = state.positions.get(SYMBOL)
    if held is None or held.qty == 0:
        return False
    if close * BPS <= _best_close * (BPS - PARAMS["TRAIL_BPS"]):
        return True
    entry = _avg_entry_price(state)
    if entry is not None and close * BPS <= entry * (BPS - PARAMS["HARD_BPS"]):
        return True
    return False


def _buy_order(state):
    """One buy spending SIZE_BPS of the cash on hand."""
    notional = state.cash * PARAMS["SIZE_BPS"] // BPS
    if notional < 1_000_000:  # below the $1 minimum notional
        return None
    return {
        "side": "buy",
        "symbol": SYMBOL,
        "notional_quote_units": notional,
        "max_slippage_bps": PARAMS["MAX_SLIP_BPS"],
    }


def _sell_order(state):
    """Sell the whole held position (never a sub-$100 remainder: whole or nothing)."""
    held = state.positions.get(SYMBOL)
    if held is None or held.qty == 0:
        return None
    return {
        "side": "sell",
        "symbol": SYMBOL,
        "qty": held.qty,
        "max_slippage_bps": PARAMS["MAX_SLIP_BPS"],
    }

def on_batch(state, batch):
    """Decide the orders for one batch: one reply, at most one order."""
    global _best_close, _entry_seq, _last_exit_seq, _peak_equity, _halted
    close = state.close(SYMBOL)
    if close is None:
        return []
    _update_history(close)
    if state.equity > _peak_equity:
        _peak_equity = state.equity

    held = state.positions.get(SYMBOL)
    holding = held is not None and held.qty > 0

    # Drawdown halt: equity 10% under its peak parks the bot in cash.
    if not _halted and state.equity * BPS <= _peak_equity * (BPS - PARAMS["DD_HALT_BPS"]):
        _halted = True
    if _halted and holding:
        _last_exit_seq = state.seq
        return [_sell_order(state)]
    if _halted:
        return []

    if holding:
        if close > _best_close:
            _best_close = close
        if _exit_signal(state, close):
            _last_exit_seq = state.seq
            return [_sell_order(state)]
        return []

    # Flat: look for the patient entry.
    if _entry_signal(state, close):
        order = _buy_order(state)
        if order is not None:
            _entry_seq = state.seq
            _best_close = close
            return [order]
    return []


if __name__ == "__main__":
    makefun_bars.run(on_batch)
