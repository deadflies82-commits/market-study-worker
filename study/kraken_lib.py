"""Clean, zero-lookahead Kraken public OHLCV + multi-timeframe feature library."""
import time
import urllib.parse
import numpy as np
from .common import http_json

STABLES = {
    "USDT","USDC","DAI","PYUSD","USDE","USDS","TUSD","BUSD","EUR","EURC",
    "GBP","AUD","CAD","CHF","JPY","PAXG","XAUT","RLUSD","USD1","USDG",
    "FDUSD","UST","USDD","FRAX","CRVUSD","GHO","LUSD","SUSD","EURT","AEUR",
    "ZUSD","ZEUR","USDP","EURR","USDR","TBTC","WBTC","WETH","STETH","CBETH",
    "RETH","MSOL","JITOSOL","BNSOL","WEETH","WSTETH","SNXXB"
}
RESTRICTED = {"GRASS", "GENIUS", "KMNO", "YB", "PONS", "PIEVERSE"}

LEGACY_MAP = {
    "XXBT": "BTC", "XBT": "BTC", "XETH": "ETH", "XLTC": "LTC", "XXRP": "XRP",
    "XXLM": "XLM", "XXMR": "XMR", "XZEC": "ZEC", "XREP": "REP", "XETC": "ETC",
    "XXDG": "DOGE", "XDG": "DOGE", "XDAO": "DAO", "XICN": "ICN", "XMLN": "MLN",
    "XNMC": "NMC", "XXVN": "XVN"
}


def pair_to_sym(pair: str) -> str:
    p = pair
    if p.endswith("ZUSD"):
        p = p[:-4]
    elif p.endswith("USD"):
        p = p[:-3]
    return LEGACY_MAP.get(p, p)


def resample_ohlcv(arr: np.ndarray, tf_sec: int) -> np.ndarray:
    """Resample OHLCV array [t, o, h, l, c, dv, ...] to tf_sec bars aligned to UTC epoch."""
    if arr is None or len(arr) == 0:
        return np.empty((0, 7), dtype=np.float64)
    t = arr[:, 0].astype(np.int64)
    if tf_sec == 7 * 86400:
        buckets = ((t - 3 * 86400) // tf_sec) * tf_sec + 3 * 86400
    else:
        buckets = (t // tf_sec) * tf_sec
    uniq, idx = np.unique(buckets, return_index=True)
    n = len(uniq)
    out = np.empty((n, 7), dtype=np.float64)
    o, h, l, c, dv = arr[:, 1], arr[:, 2], arr[:, 3], arr[:, 4], arr[:, 5]
    for i in range(n):
        s = idx[i]
        e = idx[i + 1] if i + 1 < n else len(arr)
        out[i, 0] = uniq[i]
        out[i, 1] = o[s]
        out[i, 2] = np.max(h[s:e])
        out[i, 3] = np.min(l[s:e])
        out[i, 4] = c[e - 1]
        out[i, 5] = np.sum(dv[s:e])
        out[i, 6] = uniq[i] + tf_sec
    return out


def fetch_kraken_ticker_and_pairs(min_dv_24h: float = 50_000.0):
    """Return (eligible_list, all_online_usd_pairs_dict) from Kraken public REST API."""
    ap = http_json("https://api.kraken.com/0/public/AssetPairs", timeout=25)
    tk = http_json("https://api.kraken.com/0/public/Ticker", timeout=25)
    if not ap or ap.get("error") or not tk or tk.get("error"):
        return [], {}
    pairs_res = ap["result"]
    tick_res = tk["result"]
    eligible = []
    all_usd = {}
    for p, meta in pairs_res.items():
        if not (p.endswith("USD") or p.endswith("ZUSD")):
            continue
        if p.startswith("Z") or meta.get("status", "online") != "online":
            continue
        sym = pair_to_sym(p)
        if sym in STABLES or sym in RESTRICTED:
            continue
        tinfo = tick_res.get(p)
        if not tinfo:
            continue
        try:
            last_px = float(tinfo["c"][0])
            open_24h = float(tinfo["o"])
            vol_24h = float(tinfo["v"][1])
            high_24h = float(tinfo["h"][1])
            low_24h = float(tinfo["l"][1])
            dv_24h = last_px * vol_24h
            chg_24h = (last_px / open_24h - 1.0) * 100.0 if open_24h > 0 else 0.0
            row = {
                "pair": p, "sym": sym, "last_px": last_px, "open_24h": open_24h,
                "high_24h": high_24h, "low_24h": low_24h, "dv_24h": dv_24h, "chg_24h_pct": chg_24h
            }
            all_usd[p] = row
            if dv_24h >= min_dv_24h:
                eligible.append(row)
        except Exception:
            continue
    eligible.sort(key=lambda x: -x["dv_24h"])
    return eligible, all_usd


def fetch_kraken_ohlc(pair: str, interval: int, cache: dict | None = None):
    """Fetch strictly closed OHLC bars [t, o, h, l, c, dv] from Kraken public API."""
    ck = (pair, interval)
    if cache is not None and ck in cache:
        return cache[ck]
    url = f"https://api.kraken.com/0/public/OHLC?pair={urllib.parse.quote(pair)}&interval={interval}"
    j = http_json(url, timeout=15, tries=2)
    if not j or j.get("error"):
        if cache is not None:
            cache[ck] = None
        return None
    r = j["result"]
    key = [k for k in r if k != "last"][0]
    rows = r[key]
    if not rows:
        if cache is not None:
            cache[ck] = None
        return None
    now = time.time()
    step = interval * 60
    a = np.array(
        [[float(x[0]), float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[6]) * float(x[4])] for x in rows],
        dtype=np.float64,
    )
    a = a[a[:, 0] + step <= now]
    res = a if len(a) > 0 else None
    if cache is not None:
        cache[ck] = res
    return res


"""Zero-lookahead market structure, pattern, and multi-timeframe feature engine."""

def compute_tf_features(arr: np.ndarray, k_swing: int = 3):
    """Compute causal (zero-lookahead) structure & candle features on an OHLCV array [t,o,h,l,c,dv].
    Every feature at index i uses ONLY bars 0..i.
    Swing highs/lows at bar (i - k_swing) are confirmed ONLY at bar i.
    """
    n = len(arr)
    t = arr[:, 0]
    o = arr[:, 1]
    h = arr[:, 2]
    l = arr[:, 3]
    c = arr[:, 4]
    dv = arr[:, 5]

    # Outputs
    up_struct = np.zeros(n, dtype=np.int8)      # HH + HL
    falling_struct = np.zeros(n, dtype=np.int8) # LH + below last SH + bearish bias
    bull_bos = np.zeros(n, dtype=np.int8)       # close broke above last confirmed SH
    bars_since_bos = np.full(n, 9999, dtype=np.int32)
    bos_level = np.full(n, np.nan, dtype=np.float64)
    hh_after_bos = np.zeros(n, dtype=np.int8)
    pullback_retest = np.zeros(n, dtype=np.int8)
    liq_sweep = np.zeros(n, dtype=np.int8)      # sell-side sweep & reclaim in last 3 bars
    last_sl_arr = np.full(n, np.nan, dtype=np.float64)
    last_sh_arr = np.full(n, np.nan, dtype=np.float64)

    # Candle patterns (causal)
    rng = np.maximum(h - l, 1e-12)
    body = np.abs(c - o)
    body_ratio = body / rng
    is_green = (c > o).astype(np.int8)
    is_red = (c < o).astype(np.int8)

    doji_strict = (body_ratio <= 0.18).astype(np.int8)
    doji_prac = (body_ratio <= 0.30).astype(np.int8)

    bull_engulf = np.zeros(n, dtype=np.int8)
    doji_engulf_strict = np.zeros(n, dtype=np.int8)
    doji_engulf_prac = np.zeros(n, dtype=np.int8)
    for i in range(1, n):
        prev_hi_body = max(o[i-1], c[i-1])
        prev_lo_body = min(o[i-1], c[i-1])
        if c[i] > o[i] and body_ratio[i] >= 0.45 and c[i] > prev_hi_body and o[i] <= prev_lo_body * 1.005:
            bull_engulf[i] = 1
            if doji_strict[i-1]:
                doji_engulf_strict[i] = 1
            if doji_prac[i-1]:
                doji_engulf_prac[i] = 1

    # Volume expansion & rolling stats (causal)
    vol_ratio_20 = np.ones(n, dtype=np.float64)
    vol_ratio_90 = np.ones(n, dtype=np.float64)
    dist_from_low_60 = np.zeros(n, dtype=np.float64)
    dd_from_high_90 = np.zeros(n, dtype=np.float64)
    ema20 = np.empty(n, dtype=np.float64)
    ema50 = np.empty(n, dtype=np.float64)
    atr14 = np.empty(n, dtype=np.float64)

    a20, a50 = 2.0 / 21.0, 2.0 / 51.0
    ema20[0] = c[0]
    ema50[0] = c[0]
    tr = np.empty(n, dtype=np.float64)
    tr[0] = h[0] - l[0]
    for i in range(1, n):
        ema20[i] = a20 * c[i] + (1 - a20) * ema20[i-1]
        ema50[i] = a50 * c[i] + (1 - a50) * ema50[i-1]
        tr[i] = max(h[i] - l[i], abs(h[i] - c[i-1]), abs(l[i] - c[i-1]))
    atr14[0] = tr[0]
    for i in range(1, n):
        atr14[i] = (atr14[i-1] * 13.0 + tr[i]) / 14.0

    for i in range(n):
        w20 = dv[max(0, i-20):i]
        if len(w20) >= 5:
            m20 = np.median(w20)
            vol_ratio_20[i] = dv[i] / m20 if m20 > 0 else 1.0
        w90 = dv[max(0, i-90):i]
        if len(w90) >= 10:
            m90 = np.median(w90)
            vol_ratio_90[i] = dv[i] / m90 if m90 > 0 else 1.0
        lo60 = np.min(l[max(0, i-60):i+1])
        dist_from_low_60[i] = (c[i] - lo60) / lo60 if lo60 > 0 else 0.0
        hi90 = np.max(h[max(0, i-90):i+1])
        dd_from_high_90[i] = (hi90 - c[i]) / hi90 if hi90 > 0 else 0.0

    # Causal swing detection & BOS / HH / pullback / sweep tracking
    sh_vals = []
    sl_vals = []
    cur_bos_lvl = np.nan
    cur_bos_bar = -9999
    post_bos_hi = -1.0
    had_hh = False
    sweep_bar = -9999

    for i in range(n):
        # Confirm swing at p = i - k_swing
        p = i - k_swing
        if p >= k_swing:
            # Swing high: h[p] strictly >= neighbors in [p-k, p+k] and > at least one side
            win_h = h[p - k_swing : p + k_swing + 1]
            if h[p] == np.max(win_h) and h[p] > h[p - 1]:
                sh_vals.append((p, h[p]))
            win_l = l[p - k_swing : p + k_swing + 1]
            if l[p] == np.min(win_l) and l[p] < l[p - 1]:
                sl_vals.append((p, l[p]))

        last_sh = sh_vals[-1][1] if sh_vals else np.nan
        prev_sh = sh_vals[-2][1] if len(sh_vals) >= 2 else np.nan
        last_sl = sl_vals[-1][1] if sl_vals else np.nan
        prev_sl = sl_vals[-2][1] if len(sl_vals) >= 2 else np.nan
        last_sh_arr[i] = last_sh
        last_sl_arr[i] = last_sl

        # Structure classification
        if not np.isnan(prev_sh) and not np.isnan(prev_sl):
            if last_sh > prev_sh and last_sl > prev_sl:
                up_struct[i] = 1
            # Falling structure (ZAMA rule): lower high AND (lower low OR close below ema20 and below last_sh)
            if last_sh < prev_sh and c[i] < last_sh:
                # Also check recent red-candle dominance or lower low
                recent_red = np.sum(is_red[max(0, i-4):i+1])
                if (last_sl < prev_sl) or (c[i] < ema20[i] and recent_red >= 3):
                    falling_struct[i] = 1
        elif not np.isnan(last_sh) and c[i] < ema20[i] and np.sum(is_red[max(0, i-4):i+1]) >= 4:
            falling_struct[i] = 1

        # Sell-side liquidity sweep & reclaim
        if not np.isnan(last_sl):
            if l[i] < last_sl and c[i] > last_sl:
                sweep_bar = i
        elif i >= 20:
            lo20 = np.min(l[i-20:i])
            if l[i] < lo20 and c[i] > lo20:
                sweep_bar = i
        if i - sweep_bar <= 3:
            liq_sweep[i] = 1

        # Bullish BOS: close breaks above last confirmed swing high (fresh break)
        if not np.isnan(last_sh) and c[i] > last_sh and (np.isnan(cur_bos_lvl) or last_sh != cur_bos_lvl):
            bull_bos[i] = 1
            cur_bos_lvl = last_sh
            cur_bos_bar = i
            post_bos_hi = h[i]
            had_hh = False

        if cur_bos_bar >= 0:
            age_bos = i - cur_bos_bar
            bars_since_bos[i] = age_bos
            bos_level[i] = cur_bos_lvl
            if h[i] > post_bos_hi * 1.005:
                post_bos_hi = h[i]
                if age_bos >= 1:
                    had_hh = True
            # Invalidate BOS if price breaks decisively below prior swing low
            if not np.isnan(last_sl) and c[i] < last_sl * 0.98:
                cur_bos_bar = -9999
                cur_bos_lvl = np.nan
                had_hh = False
            else:
                if had_hh:
                    hh_after_bos[i] = 1
                    # Pullback / retest: price came down from post_bos_hi and tested near cur_bos_lvl or ema20
                    near_bos = (l[i] <= cur_bos_lvl * 1.05) and (c[i] >= cur_bos_lvl * 0.95)
                    near_ema = (l[i] <= ema20[i] * 1.02) and (c[i] >= ema20[i] * 0.96)
                    pulled_back = c[i] < post_bos_hi * 0.97
                    if (near_bos or near_ema) and pulled_back and age_bos <= 40:
                        pullback_retest[i] = 1

    return {
        "t": t, "o": o, "h": h, "l": l, "c": c, "dv": dv,
        "up_struct": up_struct,
        "falling_struct": falling_struct,
        "bull_bos": bull_bos,
        "bars_since_bos": bars_since_bos,
        "bos_level": bos_level,
        "hh_after_bos": hh_after_bos,
        "pullback_retest": pullback_retest,
        "liq_sweep": liq_sweep,
        "doji_strict": doji_strict,
        "doji_prac": doji_prac,
        "bull_engulf": bull_engulf,
        "doji_engulf_strict": doji_engulf_strict,
        "doji_engulf_prac": doji_engulf_prac,
        "vol_ratio_20": vol_ratio_20,
        "vol_ratio_90": vol_ratio_90,
        "dist_from_low_60": dist_from_low_60,
        "dd_from_high_90": dd_from_high_90,
        "ema20": ema20,
        "ema50": ema50,
        "atr14": atr14,
        "last_sl": last_sl_arr,
        "last_sh": last_sh_arr,
    }

def align_htf_to_ltf(htf_arr: np.ndarray, htf_feat: dict, ltf_t_close: np.ndarray):
    """Strictly causal alignment: for each LTF bar closing at ltf_t_close[i],
    find the latest HTF bar whose close timestamp <= ltf_t_close[i].
    Returns index array into htf_feat (-1 if no closed HTF bar yet).
    """
    htf_t_close = htf_arr[:, 6]
    idx = np.searchsorted(htf_t_close, ltf_t_close, side="right") - 1
    return idx
