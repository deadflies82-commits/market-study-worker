"""Free public data sources (no keys): Jupiter tokens v2 + swap quote, DexScreener, GeckoTerminal, RugCheck."""
import time, logging, requests

SOL_MINT = "So11111111111111111111111111111111111111112"
log = logging.getLogger("scanner.sources")


class Http:
    def __init__(self, base, min_interval):
        self.base = base.rstrip("/")
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
        self.min_interval = min_interval
        self.last = 0.0
        self.calls = 0
        self.errors = 0
        self.streak_429 = 0

    def get(self, path, params=None, retries=2):
        if self.streak_429 >= 3:
            return None
        for a in range(retries):
            wait = self.min_interval - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.time()
            self.calls += 1
            try:
                r = self.s.get(self.base + path, params=params, timeout=20)
                if r.status_code == 429:
                    self.streak_429 += 1
                    time.sleep(3 * (a + 1))
                    continue
                self.streak_429 = 0
                if r.status_code in (400, 404):
                    return None
                r.raise_for_status()
                return r.json()
            except Exception as e:
                self.errors += 1
                log.warning("GET %s%s failed: %s", self.base, path, str(e)[:160])
                time.sleep(2 * (a + 1))
        return None


class JupiterTokens(Http):
    def __init__(self):
        super().__init__("https://lite-api.jup.ag/tokens/v2", 1.1)

    def category(self, cat, interval, limit=100):
        j = self.get(f"/{cat}/{interval}", {"limit": limit})
        return j if isinstance(j, list) else []

    def recent(self):
        j = self.get("/recent")
        return j if isinstance(j, list) else []

    def search(self, mints):
        out = []
        mints = list(mints)
        for i in range(0, len(mints), 50):
            j = self.get("/search", {"query": ",".join(mints[i:i + 50])})
            if isinstance(j, list):
                out.extend(j)
        return out


class JupiterQuote(Http):
    def __init__(self):
        super().__init__("https://lite-api.jup.ag/swap/v1", 1.1)

    def quote(self, inp, out, amount, slippage_bps=300):
        return self.get("/quote", {"inputMint": inp, "outputMint": out, "amount": int(amount),
                                   "slippageBps": slippage_bps})


class DexScreener(Http):
    def __init__(self):
        super().__init__("https://api.dexscreener.com", 0.3)

    def discovery_mints(self):
        out = set()
        for p in ("/token-boosts/top/v1", "/token-boosts/latest/v1", "/token-profiles/latest/v1"):
            for x in self.get(p) or []:
                if isinstance(x, dict) and x.get("chainId") == "solana" and x.get("tokenAddress"):
                    out.add(x["tokenAddress"])
        return out

    def pairs(self, mints):
        """All pairs for up to 30 mints per call -> {mint: [pairs where mint is base]}."""
        res = {}
        mints = list(mints)
        want = set(mints)
        for i in range(0, len(mints), 30):
            for p in self.get("/tokens/v1/solana/" + ",".join(mints[i:i + 30])) or []:
                m = (p.get("baseToken") or {}).get("address")
                if m in want:
                    res.setdefault(m, []).append(p)
        return res

    def sol_usd(self):
        for p in self.get("/tokens/v1/solana/" + SOL_MINT) or []:
            if (p.get("quoteToken") or {}).get("symbol") == "USDC":
                try:
                    return float(p.get("priceUsd"))
                except Exception:
                    pass
        return None


class GeckoTerminal(Http):
    def __init__(self):
        super().__init__("https://api.geckoterminal.com/api/v2", 2.5)

    def pools(self, kind, page=1):
        j = self.get(f"/networks/solana/{kind}", {"page": page}) or {}
        out = []
        for p in j.get("data", []):
            mint = (((p.get("relationships") or {}).get("base_token") or {}).get("data") or {}).get("id", "")
            if mint.startswith("solana_"):
                out.append(mint[7:])
        return out

    def ohlcv(self, pool, aggregate=5, limit=320):
        j = self.get(f"/networks/solana/pools/{pool}/ohlcv/minute",
                     {"aggregate": aggregate, "limit": limit, "currency": "usd"}) or {}
        rows = ((j.get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []
        return sorted(rows)


class RugCheck(Http):
    def __init__(self):
        super().__init__("https://api.rugcheck.xyz/v1", 0.6)

    def report(self, mint):
        return self.get(f"/tokens/{mint}/report")


def rug_verdict(rep, max_top10=35.0, min_lp_locked=80.0):
    """(ok, reasons, info). Fails closed if the report is missing."""
    if not rep:
        return False, ["no_rugcheck"], {}
    why = []
    if rep.get("mintAuthority"):
        why.append("mint_authority")
    if rep.get("freezeAuthority"):
        why.append("freeze_authority")
    if rep.get("rugged"):
        why.append("rugged")
    if (rep.get("transferFee") or {}).get("pct"):
        why.append("transfer_fee")
    pool_accts = set()
    for m in rep.get("markets") or []:
        for k in ("pubkey", "liquidityA", "liquidityB", "liquidityAAccount", "liquidityBAccount"):
            v = m.get(k)
            if isinstance(v, str) and v:
                pool_accts.add(v)
    known = rep.get("knownAccounts") or {}
    holders = [h for h in rep.get("topHolders") or []
               if h.get("address") not in pool_accts and h.get("owner") not in pool_accts
               and (known.get(h.get("owner") or "", {}) or {}).get("type") not in ("AMM", "LOCKER")]
    top10 = sum(float(h.get("pct") or 0) for h in holders[:10])
    top1 = float(holders[0].get("pct") or 0) if holders else None
    if not rep.get("topHolders"):
        why.append("no_holder_data")
    elif top10 > max_top10:
        why.append(f"top10_{top10:.0f}pct")
    markets = rep.get("markets") or []
    best = max(markets, key=lambda m: (m.get("lp") or {}).get("quoteUSD", 0) or 0, default=None)
    lp_locked = float(((best or {}).get("lp") or {}).get("lpLockedPct") or 0)
    mtype = (best or {}).get("marketType")
    if best is None:
        why.append("no_market")
    elif lp_locked < min_lp_locked:
        why.append(f"lp_locked_{lp_locked:.0f}pct")
    for r in rep.get("risks") or []:
        if r.get("level") == "danger" and r.get("name") not in ("Low Liquidity",):
            why.append("danger:" + str(r.get("name", "?")))
    insiders = rep.get("graphInsidersDetected") or 0
    info = dict(top10=round(top10, 1), top1=top1, lp_locked=round(lp_locked, 1), market=mtype,
                holders=rep.get("totalHolders"), score=rep.get("score_normalised"), insiders=insiders)
    return (not why), why, info
