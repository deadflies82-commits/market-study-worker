"""Study 1: Kraken R5c (plus R5a & R3) forward signal observer."""
import time
import numpy as np
from .common import make_signal
from .kraken_lib import compute_tf_features, resample_ohlcv, fetch_kraken_ohlc

MIN_RISK = 0.06
MAX_RISK = 0.25


def run_study(eligible_pairs: list[dict], ohlc_cache: dict, max_pairs: int = 80) -> list[dict]:
    signals = []
    for item in eligible_pairs[:max_pairs]:
        pair = item["pair"]
        sym = item["sym"]
        dv_24h = item["dv_24h"]

        d1 = fetch_kraken_ohlc(pair, 1440, ohlc_cache)
        if d1 is None or len(d1) < 35:
            continue
        h4 = fetch_kraken_ohlc(pair, 240, ohlc_cache)
        if h4 is None or len(h4) < 60:
            continue
        h1 = fetch_kraken_ohlc(pair, 60, ohlc_cache)
        if h1 is None or len(h1) < 60:
            continue

        w1 = resample_ohlcv(d1, 7 * 86400)
        h2 = resample_ohlcv(h1, 2 * 3600)
        if len(w1) < 6 or len(h2) < 20:
            continue

        d1_res = np.column_stack([d1, d1[:, 0] + 86400])
        h4_res = np.column_stack([h4, h4[:, 0] + 4 * 3600])

        fw = compute_tf_features(w1[:, :6], k_swing=2)
        fd = compute_tf_features(d1, k_swing=3)
        f4 = compute_tf_features(h4, k_swing=3)
        f2 = compute_tf_features(h2[:, :6], k_swing=4)
        f1 = compute_tf_features(h1, k_swing=5)

        j = len(h4) - 1
        t4_close = h4_res[j, 6]
        iw = int(np.searchsorted(w1[:, 6], t4_close, side="right") - 1)
        id_ = int(np.searchsorted(d1_res[:, 6], t4_close, side="right") - 1)
        i2 = int(np.searchsorted(h2[:, 6], t4_close, side="right") - 1)
        i1 = len(h1) - 1
        if iw < 4 or id_ < 15 or i2 < 10 or i1 < 24:
            continue

        entry_px = float(h1[i1, 4])
        sl4 = f4["last_sl"][j]
        lo4 = float(np.min(h4[max(0, j - 4):j + 1, 3]))
        stop_px = float(min(sl4, lo4) * 0.995 if not np.isnan(sl4) else lo4 * 0.995)
        if stop_px <= 0 or stop_px >= entry_px:
            continue
        risk_pct = (entry_px - stop_px) / entry_px
        if not (MIN_RISK <= risk_pct <= MAX_RISK):
            continue

        w_ok = (fw["falling_struct"][iw] == 0)
        d_ok = (fd["falling_struct"][id_] == 0)
        d_ema = (fd["c"][id_] > fd["ema20"][id_])
        d_bos = (fd["bars_since_bos"][id_] <= 5)
        h4_nf = (f4["falling_struct"][j] == 0)
        h2_ok = (f2["bars_since_bos"][i2] <= 16 or f2["up_struct"][i2] == 1)
        h1_ok = (f1["bars_since_bos"][i1] <= 24 or f1["c"][i1] > f1["ema20"][i1])

        score = float(min(f4["vol_ratio_20"][j], 20.0) + min(fd["vol_ratio_20"][id_], 20.0) + 2.0 * fd["dd_from_high_90"][id_])
        meta = {
            "dv_24h": round(dv_24h, 1),
            "w_falling": int(fw["falling_struct"][iw]),
            "d_above_ema20": int(d_ema),
            "h4_vol_ratio": round(float(f4["vol_ratio_20"][j]), 2),
            "d_dd_90": round(float(fd["dd_from_high_90"][id_]), 3),
        }
        bar_ts = int(h4[j, 0])

        w_adapt = w_ok or (d_bos and d_ema and f4["vol_ratio_20"][j] >= 3.0)
        if w_adapt and d_ema and h4_nf and f4["bull_bos"][j] == 1 and f4["vol_ratio_20"][j] >= 2.5 and fd["dd_from_high_90"][id_] >= 0.35 and h1_ok:
            signals.append(make_signal("S1_Kraken_R5c", "R5c_AdaptiveW_4H", "kraken", sym, pair, bar_ts, entry_px, stop_px, risk_pct, score, meta))

        if w_ok and d_ema and h4_nf and f4["bull_bos"][j] == 1 and f4["vol_ratio_20"][j] >= 2.5 and fd["dd_from_high_90"][id_] >= 0.35 and h1_ok:
            signals.append(make_signal("S1_Kraken_R5c", "R5a_StrictW_4H", "kraken", sym, pair, bar_ts, entry_px, stop_px, risk_pct, score, meta))

        if w_ok and d_ok and (d_ema or d_bos) and h4_nf and h2_ok and h1_ok:
            if f4["pullback_retest"][j] == 1 and f4["doji_engulf_prac"][j] == 1:
                signals.append(make_signal("S1_Kraken_R5c", "R3_Practical_4H", "kraken", sym, pair, bar_ts, entry_px, stop_px, risk_pct, score, meta))

        time.sleep(0.18)
    return signals
