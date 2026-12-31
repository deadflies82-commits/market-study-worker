"""Study 6: TradingView Method Approximation (CLOSED-SOURCE INDICATORS - APPROXIMATION).

Documented approximation of two closed-source TradingView indicators across W / D / 4H / 2H / 1H:
1. AlgoAlpha Trend Volume Profile (inputs: 33, 21, hlc3, 48, 30, 5, 20, 40):
   - Trend backbone: EMA(21) vs EMA(33) on hlc3 = (H + L + C) / 3.
   - Rolling 48-bar Volume Profile across 30 price bins:
     - Point of Control (POC): price bin with highest cumulative volume.
     - Value Area (VAH/VAL): contiguous bins around POC holding 70% of window volume.
     - High/Low volume node quantiles informed by 5/20/40 thresholds.
2. Smart Liquidity Zones PRO (inputs: 5, 30, 30, 0.15, 0.1):
   - Swing pivots with left/right length = 5 over lookback = 30 bars (up to 30 tracked zones).
   - Zone thickness = 0.15 * ATR(14); sweep/touch tolerance = 0.10 * ATR(14).
   - Detects sell-side liquidity sweeps (wick below swing-low zone + close back above) and bullish BOS.

Multi-timeframe gate (W / D / 4H / 2H / 1H):
- Weekly: not in falling structure (w_falling == 0).
- Daily: bullish TVP trend (hlc3 > EMA21 > EMA33) OR close > Daily POC.
- 4H / 2H / 1H: sell-side liquidity zone sweep or POC/VAL retest + bullish BOS + close > POC.
"""
import time
import numpy as np
from .common import make_signal
from .kraken_lib import fetch_kraken_ohlc, resample_ohlcv, compute_tf_features

def _ema(x: np.ndarray, span: int) -> np.ndarray:
    out = np.empty_like(x, dtype=np.float64)
    alpha = 2.0 / (span + 1.0)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = alpha * x[i] + (1.0 - alpha) * out[i - 1]
    return out


def _atr(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int = 14) -> np.ndarray:
    tr = np.empty(len(c), dtype=np.float64)
    tr[0] = h[0] - l[0]
    for i in range(1, len(c)):
        tr[i] = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
    return _ema(tr, period)



def trend_volume_profile_approx(arr: np.ndarray, slow: int = 33, fast: int = 21,
                                vp_len: int = 48, bins: int = 30):
    """Approximate AlgoAlpha Trend Volume Profile on OHLCV array [t,o,h,l,c,dv]."""
    h, l, c, dv = arr[:, 2], arr[:, 3], arr[:, 4], arr[:, 5]
    hlc3 = (h + l + c) / 3.0
    ema_fast = _ema(hlc3, fast)
    ema_slow = _ema(hlc3, slow)
    trend_up = (ema_fast[-1] > ema_slow[-1]) and (hlc3[-1] > ema_fast[-1])

    win = arr[-vp_len:] if len(arr) >= vp_len else arr
    lo = float(np.min(win[:, 3]))
    hi = float(np.max(win[:, 2]))
    if hi <= lo:
        return {"trend_up": trend_up, "poc": float(c[-1]), "vah": float(c[-1]), "val": float(c[-1])}

    edges = np.linspace(lo, hi, bins + 1)
    vols = np.zeros(bins, dtype=np.float64)
    mids = (win[:, 2] + win[:, 3] + win[:, 4]) / 3.0
    idx = np.clip(np.searchsorted(edges, mids, side="right") - 1, 0, bins - 1)
    for k in range(len(win)):
        vols[idx[k]] += float(win[k, 5])

    poc_bin = int(np.argmax(vols))
    poc = float(0.5 * (edges[poc_bin] + edges[poc_bin + 1]))

    # Expand 70% value area around POC
    total_v = float(np.sum(vols))
    cum = float(vols[poc_bin])
    left = right = poc_bin
    while total_v > 0 and cum < 0.70 * total_v and (left > 0 or right < bins - 1):
        lv = vols[left - 1] if left > 0 else -1.0
        rv = vols[right + 1] if right < bins - 1 else -1.0
        if lv >= rv and left > 0:
            left -= 1
            cum += float(vols[left])
        elif right < bins - 1:
            right += 1
            cum += float(vols[right])
        else:
            break
    val = float(edges[left])
    vah = float(edges[right + 1])
    return {"trend_up": bool(trend_up), "poc": poc, "vah": vah, "val": val}


def smart_liquidity_zones_approx(arr: np.ndarray, pivot_len: int = 5, lookback: int = 30,
                                 zone_atr_mult: float = 0.15, sweep_tol_atr: float = 0.10):
    """Approximate Smart Liquidity Zones PRO (5, 30, 30, 0.15, 0.1)."""
    n = len(arr)
    if n < lookback + pivot_len + 2:
        return {"ssl_sweep": False, "bos_up": False, "stop_px": 0.0}
    h, l, c = arr[:, 2], arr[:, 3], arr[:, 4]
    atr = _atr(h, l, c, 14)
    cur_atr = float(atr[-1]) if not np.isnan(atr[-1]) else float(np.mean(h[-14:] - l[-14:]))
    zone_w = zone_atr_mult * cur_atr
    tol = sweep_tol_atr * cur_atr

    start = max(pivot_len, n - lookback - pivot_len)
    end = n - pivot_len - 1
    swing_lows = []
    swing_highs = []
    for k in range(start, end):
        if l[k] == np.min(l[k - pivot_len:k + pivot_len + 1]):
            swing_lows.append((k, float(l[k])))
        if h[k] == np.max(h[k - pivot_len:k + pivot_len + 1]):
            swing_highs.append((k, float(h[k])))

    # Check if any of the last 4 bars swept a sell-side liquidity zone and reclaimed it
    ssl_sweep = False
    sweep_low = float(np.min(l[-4:]))
    for _, sl in swing_lows[-6:]:
        zone_top = sl + zone_w
        zone_bot = sl - tol
        recent_l = float(np.min(l[-4:]))
        if recent_l <= zone_top and recent_l >= zone_bot - 2.0 * cur_atr and c[-1] > sl:
            ssl_sweep = True
            sweep_low = min(sweep_low, recent_l)
            break

    # Bullish BOS: current close breaks above most recent swing high
    bos_up = False
    if swing_highs:
        last_sh = swing_highs[-1][1]
        if c[-1] > last_sh and c[-2] <= last_sh * 1.005:
            bos_up = True

    return {"ssl_sweep": ssl_sweep, "bos_up": bos_up, "stop_px": sweep_low * 0.995}


def run_study(eligible_pairs: list[dict], ohlc_cache: dict, max_pairs: int = 60) -> list[dict]:
    signals = []
    for item in eligible_pairs[:max_pairs]:
        pair = item["pair"]
        sym = item["sym"]

        d1 = fetch_kraken_ohlc(pair, 1440, ohlc_cache)
        if d1 is None or len(d1) < 55:
            continue
        h4 = fetch_kraken_ohlc(pair, 240, ohlc_cache)
        if h4 is None or len(h4) < 60:
            continue
        h1 = fetch_kraken_ohlc(pair, 60, ohlc_cache)
        if h1 is None or len(h1) < 60:
            continue

        w1 = resample_ohlcv(d1, 7 * 86400)
        h2 = resample_ohlcv(h1, 2 * 3600)
        if len(w1) < 6 or len(h2) < 40:
            continue

        fw = compute_tf_features(w1[:, :6], k_swing=2)
        if fw["falling_struct"][-1] != 0:
            continue  # Never buy a falling weekly structure

        tvp_d = trend_volume_profile_approx(d1)
        if not (tvp_d["trend_up"] or float(d1[-1, 4]) > tvp_d["poc"]):
            continue

        tvp_4h = trend_volume_profile_approx(h4)
        slz_4h = smart_liquidity_zones_approx(h4)
        slz_2h = smart_liquidity_zones_approx(h2[:, :6])
        slz_1h = smart_liquidity_zones_approx(h1)

        entry_px = float(h1[-1, 4])
        above_poc = entry_px >= tvp_4h["poc"] * 0.995
        sweep_any = slz_4h["ssl_sweep"] or slz_2h["ssl_sweep"] or slz_1h["ssl_sweep"]
        bos_any = slz_4h["bos_up"] or slz_2h["bos_up"] or slz_1h["bos_up"]

        if above_poc and sweep_any and bos_any:
            stop_px = slz_4h["stop_px"] if slz_4h["stop_px"] > 0 else slz_1h["stop_px"]
            if stop_px <= 0 or stop_px >= entry_px:
                continue
            risk_pct = (entry_px - stop_px) / entry_px
            if not (0.04 <= risk_pct <= 0.25):
                continue
            meta = {
                "approx_note": "Approximation of closed-source AlgoAlpha TVP + Smart Liquidity Zones PRO",
                "d_trend_up": tvp_d["trend_up"],
                "h4_poc": round(tvp_4h["poc"], 8),
                "h4_vah": round(tvp_4h["vah"], 8),
                "h4_val": round(tvp_4h["val"], 8),
                "sweep_tfs": [tf for tf, s in [("4H", slz_4h), ("2H", slz_2h), ("1H", slz_1h)] if s["ssl_sweep"]],
                "bos_tfs": [tf for tf, s in [("4H", slz_4h), ("2H", slz_2h), ("1H", slz_1h)] if s["bos_up"]],
            }
            signals.append(make_signal(
                "S6_TV_Indicators_Approx", "TVP_SLZ_MTF_Approx", "kraken", sym, pair,
                int(h4[-1, 0]), entry_px, stop_px, risk_pct,
                round(1.0 + len(meta["sweep_tfs"]) + len(meta["bos_tfs"]), 2), meta
            ))
        time.sleep(0.10)
    return signals
