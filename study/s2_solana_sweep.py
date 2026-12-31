"""Study 2: Solana Sweep -> Reclaim -> BOS forward scanner (DexScreener + GeckoTerminal + RugCheck)."""
import time
from .common import make_signal
from .solana_lib import DexScreener, GeckoTerminal, JupiterTokens, RugCheck, rug_verdict
from .solana_strategy import Params, signal_at

MIN_LIQ_USD = 20_000.0
MIN_VOL24_USD = 50_000.0


def pick_best_pool(pairs: list[dict]):
    best = None
    best_liq = 0.0
    for p in pairs:
        liq = float((p.get("liquidity") or {}).get("usd") or 0)
        vol = float((p.get("volume") or {}).get("h24") or 0)
        if liq >= MIN_LIQ_USD and vol >= MIN_VOL24_USD and liq > best_liq:
            best_liq = liq
            best = p
    return best


def run_study(max_tokens: int = 18) -> tuple[list[dict], dict]:
    dex = DexScreener()
    gecko = GeckoTerminal()
    jup = JupiterTokens()
    rc = RugCheck()

    mints = set(dex.discovery_mints())
    for cat in ("toptrending", "toptraded"):
        for item in (jup.category(cat, "24h", limit=25) or []):
            if isinstance(item, dict) and item.get("id"):
                mints.add(item["id"])

    pairs_by_mint = dex.pairs(list(mints)[:60])
    candidates = []
    for mint, plist in pairs_by_mint.items():
        bp = pick_best_pool(plist)
        if bp:
            candidates.append((mint, bp))
    candidates.sort(key=lambda x: -float((x[1].get("volume") or {}).get("h24") or 0))

    p = Params()
    signals = []
    checked = 0
    gecko_ok = 0

    for mint, bp in candidates[:max_tokens]:
        pool_addr = bp.get("pairAddress")
        sym = (bp.get("baseToken") or {}).get("symbol") or mint[:6]
        if not pool_addr:
            continue
        checked += 1
        rows = gecko.ohlcv(pool_addr, aggregate=5, limit=180)
        if not rows or len(rows) < p.min_bars + 2:
            continue
        gecko_ok += 1
        # Strictly closed bars (drop newest bar)
        bars = rows[:-1]
        # Check last 3 closed bars for fresh signal
        for idx in range(max(p.min_bars, len(bars) - 3), len(bars)):
            sig = signal_at(bars, idx, p)
            if sig:
                rep = rc.report(mint)
                ok_rug, reasons, rinfo = rug_verdict(rep)
                meta = {
                    "pool": pool_addr,
                    "liq_usd": round(float((bp.get("liquidity") or {}).get("usd") or 0), 1),
                    "vol_24h": round(float((bp.get("volume") or {}).get("h24") or 0), 1),
                    "rug_ok": ok_rug,
                    "rug_reasons": reasons[:4],
                    "vol_ratio": sig["vol_ratio"],
                }
                rule_name = "SolSweep_BOS_5m_RugOK" if ok_rug else "SolSweep_BOS_5m_Raw"
                signals.append(make_signal(
                    "S2_Solana_SweepBOS", rule_name, "solana", sym, mint,
                    sig["ts"], sig["entry"], sig["stop"], sig["stop_pct"],
                    sig["vol_ratio"], meta
                ))
                break

    stats = {"candidates": len(candidates), "checked": checked, "gecko_ohlcv_ok": gecko_ok, "signals": len(signals)}
    return signals, stats
