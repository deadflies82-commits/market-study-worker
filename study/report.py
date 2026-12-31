"""Generate REPORT.md summarizing forward OOS results across all 6 studies."""
import os
from collections import defaultdict
from .common import load_csv, load_json, utc_iso

ALL_STUDIES = [
    ("S1_Kraken_R5c", "Kraken R5c / R5a / R3 Multi-Timeframe Observer"),
    ("S2_Solana_SweepBOS", "Solana Sweep -> Reclaim -> BOS (5m)"),
    ("S3_New_Launches", "New Coin Launches (Solana RugCheck + Kraken New Listings)"),
    ("S4_Top_Movers", "Top-Mover Momentum (Kraken & Solana: Immediate vs Pullback)"),
    ("S5_Copy_Trade", "Solana Top-10 Wallet Copy-Trade (1-5m Delay)"),
    ("S6_TV_Indicators_Approx", "TradingView Indicators Approx (Trend VP + Smart Liquidity Zones)"),
]

def _flt(val):
    try:
        return float(val) if val not in ("", None) else None
    except Exception:
        return None

def generate_report(out_dir: str) -> str:
    sigs = load_csv(os.path.join(out_dir, "signals.csv"))
    outs = load_csv(os.path.join(out_dir, "outcomes.csv"))
    run_meta = load_json(os.path.join(out_dir, "last_run.json"), {})
    sig_by_study = defaultdict(list)
    for s in sigs:
        sig_by_study[s["study"]].append(s)
    out_by_study = defaultdict(list)
    out_by_rule = defaultdict(list)
    for o in outs:
        out_by_study[o["study"]].append(o)
        out_by_rule[(o["study"], o["rule"])].append(o)
    flagged = []
    lines = [
        "# Market Study Worker — Forward Research Report",
        "",
        f"**Last Updated:** {utc_iso()}  ",
        f"**Total Forward Signals Logged:** {len(sigs)}  ",
        f"**Total Scored Forward Outcomes (>=24h):** {len(outs)}  ",
        "**Fee Model:** Kraken 0.8%/side (1.6% RT), Solana DEX 1.5%/side (3.0% RT). All returns below are **net of fees**.",
        "",
        "## Per-Study Forward Summary (100% Out-of-Sample)",
        "",
        "| Study | Forward Signals | Scored 24h (n) | 24h Win Rate | Avg 24h Net % | Avg 24h Net R | Scored 72h (n) | Avg 72h Net % | Flag (n>=30 & +Net) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for code, title in ALL_STUDIES:
        s_list = sig_by_study.get(code, [])
        o_list = out_by_study.get(code, [])
        r24s = [x for x in (_flt(o.get("ret_24h_net_pct")) for o in o_list) if x is not None]
        nr24s = [x for x in (_flt(o.get("net_r_24h")) for o in o_list) if x is not None]
        r72s = [x for x in (_flt(o.get("ret_72h_net_pct")) for o in o_list) if x is not None]
        n24 = len(r24s)
        n72 = len(r72s)
        wr24 = f"{(sum(1 for x in r24s if x > 0) / n24 * 100):.1f}%" if n24 else "—"
        avg24 = f"{(sum(r24s) / n24):+.2f}%" if n24 else "—"
        avgr24 = f"{(sum(nr24s) / len(nr24s)):+.3f}R" if nr24s else "—"
        avg72 = f"{(sum(r72s) / n72):+.2f}%" if n72 else "—"
        is_pos = (n24 >= 30 and (sum(r24s) / n24) > 0)
        flag_str = "**PROMOTE CANDIDATE**" if is_pos else ("collecting" if len(s_list) > 0 else "waiting")
        if is_pos:
            flagged.append((code, title, n24, sum(r24s) / n24, sum(nr24s) / len(nr24s) if nr24s else 0.0))
        lines.append(f"| `{code}` ({title}) | {len(s_list)} | {n24} | {wr24} | {avg24} | {avgr24} | {n72} | {avg72} | {flag_str} |")
    lines.append("")
    lines.append("## Flagged Positive Forward Studies (n >= 30)")
    lines.append("")
    if flagged:
        for code, title, n24, avg24, avgr in flagged:
            lines.append(f"- **`{code}`** ({title}): n={n24} forward outcomes, avg 24h net **{avg24:+.2f}%** ({avgr:+.3f}R)")
    else:
        lines.append("- None yet (requires `n >= 30` scored forward outcomes with positive average net return).")
    if out_by_rule:
        lines.append("")
        lines.append("## Per-Rule Breakdown")
        lines.append("")
        lines.append("| Study | Rule | Scored n | 24h Win Rate | Avg 24h Net % | Avg 24h Net R | Avg Max Gain 24h | Avg Max DD 24h |")
        lines.append("|---|---|---:|---:|---:|---:|---:|---:|")
        for (st, rl), rows in sorted(out_by_rule.items()):
            r24 = [x for x in (_flt(r.get("ret_24h_net_pct")) for r in rows) if x is not None]
            nr24 = [x for x in (_flt(r.get("net_r_24h")) for r in rows) if x is not None]
            mg24 = [x for x in (_flt(r.get("max_gain_24h_pct")) for r in rows) if x is not None]
            md24 = [x for x in (_flt(r.get("max_dd_24h_pct")) for r in rows) if x is not None]
            n = len(r24)
            if n == 0:
                continue
            wr = sum(1 for x in r24 if x > 0) / n * 100
            lines.append(f"| `{st}` | `{rl}` | {n} | {wr:.1f}% | {sum(r24)/n:+.2f}% | {(sum(nr24)/len(nr24) if nr24 else 0):+.3f}R | {(sum(mg24)/len(mg24) if mg24 else 0):+.2f}% | {(sum(md24)/len(md24) if md24 else 0):+.2f}% |")
    lines.append("")
    lines.append("## Latest Worker Run Telemetry")
    lines.append("")
    if run_meta:
        lines.append(f"- Mode: `{run_meta.get('mode', 'unknown')}` at `{run_meta.get('ts_iso', '')}`")
        for k, v in (run_meta.get("details") or {}).items():
            lines.append(f"- `{k}`: `{v}`")
    else:
        lines.append("- No run telemetry recorded yet.")
    lines.append("")
    lines.append("## Notes & Known Approximations")
    lines.append("")
    lines.append("- **Study 5 (Copy-Trade):** Uses public Kolscan leaderboard + Solana mainnet public RPC (`getSignaturesForAddress` / `getTransaction`) with no API keys. GMGN/Solscan block headless HTTP with Cloudflare 403 and Birdeye requires a paid key. Public Solana RPC may rate-limit under heavy bursts; failures are logged cleanly without halting other studies.")
    lines.append("- **Study 6 (TradingView Indicators):** AlgoAlpha Trend Volume Profile (`33, 21, hlc3, 48, 30, 5, 20, 40`) and Smart Liquidity Zones PRO (`5, 30, 30, 0.15, 0.1`) are closed-source TradingView indicators. This study implements a documented open-source approximation (hlc3 EMA 21/33 + rolling 48-bar 30-bin volume profile POC/VAH/VAL + 5-bar pivot liquidity zones & sweeps across W/D/4H/2H/1H).")
    lines.append("- **Strict Read-Only:** No exchange API keys are used and no orders are placed.")
    report_text = "\n".join(lines) + "\n"
    with open(os.path.join(out_dir, "REPORT.md"), "w", encoding="utf-8") as f:
        f.write(report_text)
    return report_text
