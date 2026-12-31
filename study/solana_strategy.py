"""Entry / exit rules shared by the live scanner and the backtest.

Candles: list of [ts, open, high, low, close, volume] (ts = bar open, seconds), sorted ascending,
only CLOSED bars. Timeframe is a parameter (default 5m).

Setup (sweep -> reclaim -> break of structure, liquidity read):
  1. A sell-side swing low L formed in the lookback window.
  2. Within the last sweep_window bars price traded below L (liquidity sweep) ...
  3. ... and a later bar closed back above L (reclaim).
  4. The signal bar CLOSES above the last swing high H formed before the sweep (bullish BOS),
     and the previous close was at or below H (fresh break, not a late chase).
  5. Volume expansion: signal-bar volume >= vol_mult x median volume of the prior 20 bars.
  6. Early, not late: close no more than max_ext_from_low above the sweep low, and the coin is
     not already up more than max_run_24h over the last 24h unless it pulled back >= pullback_min
     from its 24h high and is reclaiming structure.
Stop = sweep low (minus a small buffer).  Target = entry + target_r * (entry - stop).
"""
from dataclasses import dataclass, asdict


@dataclass
class Params:
    tf_min: int = 5
    swing_lr: int = 2
    lookback: int = 36
    sweep_window: int = 8
    vol_mult: float = 1.5
    max_ext_from_low: float = 0.35
    max_run_24h: float = 1.00
    pullback_min: float = 0.25
    min_stop_pct: float = 0.03
    max_stop_pct: float = 0.18
    stop_buffer: float = 0.005
    target_r: float = 3.0
    min_bars: int = 30
    require_green: bool = True
    exit_mode: str = "trail"
    trail_start_r: float = 1.5
    trail_pct: float = 0.20
    max_hold_bars: int = 288
    no_promise_bars: int = 12
    no_promise_r: float = 0.5

    def to_dict(self):
        return asdict(self)


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    if n == 0:
        return 0.0
    return xs[n // 2] if n % 2 else 0.5 * (xs[n // 2 - 1] + xs[n // 2])


def swing_lows(c, a, b, lr):
    out = []
    for j in range(max(a, lr), min(b, len(c) - lr)):
        lo = c[j][3]
        if all(lo <= c[k][3] for k in range(j - lr, j + lr + 1) if k != j):
            out.append(j)
    return out


def swing_highs(c, a, b, lr):
    out = []
    for j in range(max(a, lr), min(b, len(c) - lr)):
        hi = c[j][2]
        if all(hi >= c[k][2] for k in range(j - lr, j + lr + 1) if k != j):
            out.append(j)
    return out


def signal_at(c, i, p):
    """Evaluate the CLOSED bar i. Returns a signal dict or None."""
    if i < p.min_bars or i >= len(c):
        return None
    o, h, l, cl, v = c[i][1], c[i][2], c[i][3], c[i][4], c[i][5]
    if cl <= 0:
        return None
    if p.require_green and cl <= o:
        return None
    a = max(0, i - p.lookback)
    prior = [x[5] for x in c[max(0, i - 20):i]]
    med = _median(prior)
    if med <= 0 or v < p.vol_mult * med:
        return None
    lows = swing_lows(c, a, i, p.swing_lr)
    best = None
    for lj in reversed(lows):
        L = c[lj][3]
        sweep_j = None
        for j in range(max(lj + 1, i - p.sweep_window), i + 1):
            if c[j][3] < L:
                sweep_j = j
                break
        if sweep_j is None:
            continue
        sweep_low = min(c[j][3] for j in range(sweep_j, i + 1))
        reclaimed = any(c[k][4] > L for k in range(sweep_j, i + 1))
        if not reclaimed or cl <= L:
            continue
        highs = [hj for hj in swing_highs(c, a, sweep_j, p.swing_lr) if hj < sweep_j]
        if highs:
            H = max(c[hj][2] for hj in highs[-3:])
        else:
            H = max(c[k][2] for k in range(lj, sweep_j)) if sweep_j > lj else None
        if H is None:
            continue
        if not (cl > H and c[i - 1][4] <= H):
            continue
        best = dict(level=L, sweep_low=sweep_low, swing_high=H, sweep_bar=sweep_j)
        break
    if not best:
        return None
    sweep_low = best["sweep_low"]
    if sweep_low <= 0 or (cl - sweep_low) / sweep_low > p.max_ext_from_low:
        return None
    bars24 = int(24 * 60 / p.tf_min)
    ref_i = i - bars24
    run = None
    if ref_i >= 0:
        ref = c[ref_i][4]
        run = cl / ref - 1 if ref > 0 else 0
        if run > p.max_run_24h:
            hh = max(x[2] for x in c[ref_i:i + 1])
            off = 1 - cl / hh if hh > 0 else 0
            if off < p.pullback_min:
                return None
    stop = sweep_low * (1 - p.stop_buffer)
    risk = cl - stop
    if risk <= 0:
        return None
    sp = risk / cl
    if sp < p.min_stop_pct or sp > p.max_stop_pct:
        return None
    return dict(i=i, ts=c[i][0], entry=cl, stop=stop, target=cl + p.target_r * risk,
                risk_pct=sp, sweep_low=sweep_low, swing_high=best["swing_high"],
                vol_ratio=v / med, run_24h=run)


def simulate_exit(c, entry_i, entry, stop, p, cost_side=0.015):
    """Walk forward from the bar AFTER entry_i (entry at close of entry_i).
    Conservative: if a bar touches both stop and target, the stop is assumed first.
    Returns dict or None if no forward bars."""
    risk = entry - stop
    target = entry + p.target_r * risk
    peak = entry
    cur_stop = stop
    trailed = False
    last = min(len(c) - 1, entry_i + p.max_hold_bars)
    for j in range(entry_i + 1, last + 1):
        o, h, l, cl = c[j][1], c[j][2], c[j][3], c[j][4]
        if l <= cur_stop:
            px = o if o < cur_stop else cur_stop
            return _res(j, px, "trail_stop" if trailed else "stop", entry, risk, peak, cost_side)
        if p.exit_mode == "fixed3r" and h >= target:
            px = o if o > target else target
            return _res(j, px, "target", entry, risk, max(peak, h), cost_side)
        peak = max(peak, h)
        peak_r = (peak - entry) / risk
        if p.exit_mode == "trail" and peak_r >= p.trail_start_r:
            be = entry * (1 + 2 * cost_side)
            new_stop = max(cur_stop, be, peak * (1 - p.trail_pct))
            if new_stop > cur_stop:
                cur_stop = new_stop
                trailed = True
        if p.no_promise_bars and j - entry_i >= p.no_promise_bars and (peak - entry) / risk < p.no_promise_r and cl < entry:
            return _res(j, cl, "no_promise", entry, risk, peak, cost_side)
    if last <= entry_i:
        return None
    reason = "time" if last == entry_i + p.max_hold_bars else "open_end"
    return _res(last, c[last][4], reason, entry, risk, peak, cost_side)


def _res(j, px, reason, entry, risk, peak, cost_side):
    net_exit = px * (1 - cost_side)
    net_entry = entry * (1 + cost_side)
    return dict(exit_i=j, exit=px, reason=reason, r_gross=(px - entry) / risk,
                r_net=(net_exit - net_entry) / risk, peak_r=(peak - entry) / risk)
