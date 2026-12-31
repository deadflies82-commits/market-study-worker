"""Study 5: Copy-Trade Study (Top-10 Solana wallets via Kolscan public leaderboard + Solana public RPC).

Note on data limits:
- GMGN and Solscan return Cloudflare 403 to headless HTTP; Birdeye requires a paid API key.
- Kolscan public leaderboard (kolscan.io/leaderboard) serves top Solana wallets in public HTML.
- Wallet buy detection uses Solana public mainnet RPC (api.mainnet-beta.solana.com) getSignaturesForAddress + getTransaction.
- Simulated copy entry models a 1-5 minute delay (using 3-minute midpoint / DexScreener price at detection).
"""
import os
import re
import time
from .common import http_text, http_json, make_signal, load_json, save_json, utc_now
from .solana_lib import DexScreener

SOL_RPC = "https://api.mainnet-beta.solana.com"
IGNORE_MINTS = {
    "So11111111111111111111111111111111111111112",   # WSOL
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", # USDC
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB", # USDT
}


def fetch_top_wallets(limit: int = 10) -> tuple[list[dict], str]:
    """Fetch top Solana wallets from Kolscan public leaderboard."""
    for url, tf_label in [
        ("https://kolscan.io/leaderboard?timeframe=30", "30d_requested"),
        ("https://kolscan.io/leaderboard", "default"),
    ]:
        html = http_text(url, timeout=15, tries=2)
        if not html:
            continue
        pattern = re.compile(r'href="/account/([1-9A-HJ-NP-Za-km-z]{32,44})?timeframe=(\d+)"([\s\S]{0,900})')
        wallets = []
        seen = set()
        for m in pattern.finditer(html):
            addr = m.group(1)
            tf_seen = m.group(2)
            if addr in seen:
                continue
            seen.add(addr)
            chunk = re.sub(r"<[^>]+>", " ", m.group(3))
            chunk = re.sub(r"\s+", " ", chunk).strip()
            name = chunk.split(" ")[0][:24] if chunk else addr[:6]
            sol_m = re.search(r"([+-]?[\d,.]+)\s*Sol", chunk, re.I)
            wl_m = re.search(r"(\d+)\s*/\s*(\d+)", chunk)
            wallets.append({
                "address": addr,
                "label": name,
                "reported_tf_days": int(tf_seen),
                "wins": int(wl_m.group(1)) if wl_m else None,
                "losses": int(wl_m.group(2)) if wl_m else None,
                "pnl_sol": sol_m.group(1) if sol_m else "",
            })
            if len(wallets) >= limit:
                break
        if wallets:
            return wallets, f"kolscan:{tf_label}(page_tf={wallets[0]['reported_tf_days']}d)"
    return [], "unavailable"


def rpc_call(method: str, params: list):
    return http_json(SOL_RPC, timeout=12, tries=2, post_data={
        "jsonrpc": "2.0", "id": 1, "method": method, "params": params
    })


def detect_recent_buys(wallet_addr: str, seen_sigs: set, max_sigs: int = 4) -> list[dict]:
    """Detect SPL token buys from recent confirmed transactions on Solana public RPC."""
    res = rpc_call("getSignaturesForAddress", [wallet_addr, {"limit": max_sigs}])
    if not res or "result" not in res:
        return []
    buys = []
    now = utc_now()
    for item in res["result"]:
        sig = item.get("signature")
        bt = item.get("blockTime") or 0
        if not sig or sig in seen_sigs or item.get("err") is not None:
            continue
        seen_sigs.add(sig)
        # Only care about buys within last 2 hours so 1-5m delay simulation is fresh
        if bt and (now - bt) > 7200:
            continue
        time.sleep(0.35)
        tx = rpc_call("getTransaction", [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0}])
        if not tx or not tx.get("result"):
            continue
        meta = tx["result"].get("meta") or {}
        pre = {}
        for b in meta.get("preTokenBalances") or []:
            if b.get("owner") == wallet_addr:
                pre[b.get("mint")] = float((b.get("uiTokenAmount") or {}).get("uiAmount") or 0)
        for b in meta.get("postTokenBalances") or []:
            if b.get("owner") == wallet_addr:
                mint = b.get("mint")
                if not mint or mint in IGNORE_MINTS:
                    continue
                post_amt = float((b.get("uiTokenAmount") or {}).get("uiAmount") or 0)
                pre_amt = pre.get(mint, 0.0)
                if post_amt > pre_amt and post_amt > 0:
                    buys.append({
                        "wallet": wallet_addr,
                        "mint": mint,
                        "sig": sig,
                        "block_time": bt or now,
                        "delta_tokens": round(post_amt - pre_amt, 4),
                    })
                    break
    return buys


def run_study(state_dir: str, max_wallets: int = 8) -> tuple[list[dict], dict]:
    state_path = os.path.join(state_dir, "copy_trade_state.json")
    state = load_json(state_path, {"wallets": [], "seen_sigs": [], "source": "", "updated_at": 0})
    now = utc_now()

    # Refresh leaderboard every 6 hours
    if not state.get("wallets") or (now - int(state.get("updated_at", 0))) > 6 * 3600:
        wallets, src = fetch_top_wallets(limit=10)
        if wallets:
            state["wallets"] = wallets
            state["source"] = src
            state["updated_at"] = now

    wallets = state.get("wallets") or []
    seen_sigs = set(state.get("seen_sigs") or [])
    raw_buys = []
    rpc_ok = 0

    for w in wallets[:max_wallets]:
        buys = detect_recent_buys(w["address"], seen_sigs, max_sigs=3)
        if buys is not None:
            rpc_ok += 1
        for b in buys:
            b["wallet_label"] = w.get("label", "")
            raw_buys.append(b)
        time.sleep(0.4)

    # Cap stored seen_sigs to last 500
    state["seen_sigs"] = list(seen_sigs)[-500:]
    save_json(state_path, state)

    signals = []
    if raw_buys:
        dex = DexScreener()
        mints = list({b["mint"] for b in raw_buys})
        pairs_by_mint = dex.pairs(mints)
        for b in raw_buys:
            plist = pairs_by_mint.get(b["mint"]) or []
            best = max(plist, key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0), default=None)
            if not best:
                continue
            px = float(best.get("priceUsd") or 0)
            liq = float((best.get("liquidity") or {}).get("usd") or 0)
            if px <= 0 or liq < 10_000:
                continue
            sym = (best.get("baseToken") or {}).get("symbol") or b["mint"][:6]
            delay_s = max(60, min(300, now - b["block_time"]))
            meta = {
                "wallet": b["wallet"],
                "wallet_label": b.get("wallet_label", ""),
                "tx_sig": b["sig"][:16],
                "sim_delay_sec": delay_s,
                "pool": best.get("pairAddress"),
                "liq_usd": round(liq, 1),
                "leaderboard_source": state.get("source", ""),
            }
            signals.append(make_signal(
                "S5_Copy_Trade", "Solana_Top10_Copy_1to5m", "solana", sym, b["mint"],
                b["block_time"], px, px * 0.80, 0.20, round(liq / 10000.0, 2), meta
            ))

    return signals, {
        "wallets_tracked": len(wallets),
        "source": state.get("source", "none"),
        "rpc_checked": rpc_ok,
        "buys_detected": len(raw_buys),
        "signals_logged": len(signals),
    }
