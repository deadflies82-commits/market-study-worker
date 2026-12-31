"""CLI entrypoint for the 24/7 public-data Market Study Worker."""
import argparse
import os
import traceback
from .common import ensure_dir, append_signals, save_json, utc_iso, utc_now
from .kraken_lib import fetch_kraken_ticker_and_pairs
from . import (
    s1_kraken_r5c,
    s2_solana_sweep,
    s3_new_launches,
    s4_top_movers,
    s5_copy_trade,
    s6_tv_indicators,
    scorer,
    report,
)


def safe_run(name, fn):
    try:
        return fn(), None
    except Exception as e:
        print(f"[WARN] {name} failed: {e}")
        traceback.print_exc()
        return None, str(e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["hourly", "fast", "report"], default="hourly")
    ap.add_argument("--out-dir", default="results_out")
    ap.add_argument("--max-kraken", type=int, default=60)
    args = ap.parse_args()

    out_dir = args.out_dir
    state_dir = os.path.join(out_dir, "state")
    ensure_dir(out_dir)
    ensure_dir(state_dir)

    all_new_signals = []
    details = {}
    ohlc_cache = {}

    if args.mode in ("hourly", "fast"):
        res3s, err3s = safe_run("S3_Solana_Launches", lambda: s3_new_launches.run_solana_launches(max_check=20))
        if res3s:
            sigs, st = res3s
            all_new_signals.extend(sigs)
            details["S3_Solana_Launches"] = st
        else:
            details["S3_Solana_Launches"] = {"error": err3s}

        res5, err5 = safe_run("S5_Copy_Trade", lambda: s5_copy_trade.run_study(state_dir, max_wallets=8))
        if res5:
            sigs, st = res5
            all_new_signals.extend(sigs)
            details["S5_Copy_Trade"] = st
        else:
            details["S5_Copy_Trade"] = {"error": err5}

    if args.mode == "hourly":
        eligible_k, all_usd_k = fetch_kraken_ticker_and_pairs(min_dv_24h=50_000.0)
        details["kraken_universe"] = {"eligible_dv50k": len(eligible_k), "all_online_usd": len(all_usd_k)}

        res3k, err3k = safe_run("S3_Kraken_New", lambda: s3_new_launches.run_kraken_new_listings(all_usd_k, state_dir))
        if res3k:
            sigs, st = res3k
            all_new_signals.extend(sigs)
            details["S3_Kraken_New"] = st
        else:
            details["S3_Kraken_New"] = {"error": err3k}

        res1, err1 = safe_run("S1_Kraken_R5c", lambda: s1_kraken_r5c.run_study(eligible_k, ohlc_cache, max_pairs=args.max_kraken))
        if res1 is not None:
            all_new_signals.extend(res1)
            details["S1_Kraken_R5c"] = {"signals": len(res1), "pairs_scanned": min(len(eligible_k), args.max_kraken)}
        else:
            details["S1_Kraken_R5c"] = {"error": err1}

        res4, err4 = safe_run("S4_Top_Movers", lambda: s4_top_movers.run_study(eligible_k, ohlc_cache))
        if res4:
            sigs, st = res4
            all_new_signals.extend(sigs)
            details["S4_Top_Movers"] = st
        else:
            details["S4_Top_Movers"] = {"error": err4}

        res6, err6 = safe_run("S6_TV_Indicators_Approx", lambda: s6_tv_indicators.run_study(eligible_k, ohlc_cache, max_pairs=args.max_kraken))
        if res6 is not None:
            all_new_signals.extend(res6)
            details["S6_TV_Indicators_Approx"] = {"signals": len(res6), "pairs_scanned": min(len(eligible_k), args.max_kraken)}
        else:
            details["S6_TV_Indicators_Approx"] = {"error": err6}

        res2, err2 = safe_run("S2_Solana_SweepBOS", lambda: s2_solana_sweep.run_study(max_tokens=15))
        if res2:
            sigs, st = res2
            all_new_signals.extend(sigs)
            details["S2_Solana_SweepBOS"] = st
        else:
            details["S2_Solana_SweepBOS"] = {"error": err2}

        res_sc, err_sc = safe_run("Scorer", lambda: scorer.score_all_outcomes(out_dir, ohlc_cache))
        details["Scorer"] = res_sc if res_sc is not None else {"error": err_sc}

    added = append_signals(out_dir, all_new_signals)
    details["new_signals_appended"] = added

    save_json(os.path.join(out_dir, "last_run.json"), {
        "mode": args.mode,
        "ts_utc": utc_now(),
        "ts_iso": utc_iso(),
        "details": details,
    })

    report.generate_report(out_dir)
    print(f"[DONE] mode={args.mode} new_signals={added} details={details}")


if __name__ == "__main__":
    main()
