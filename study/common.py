"""Shared utilities: HTTP, CSV/JSON state, fee constants, and 24h/72h/7d outcome scoring."""
import csv
import json
import os
import time
import urllib.request
import urllib.parse
from datetime import datetime, timezone

KRAKEN_FEE_SIDE = 0.008      # 0.8% per side -> 1.6% round-trip
SOLANA_FEE_SIDE = 0.015      # 1.5% per side -> 3.0% round-trip

KRAKEN_RT_FEE_PCT = KRAKEN_FEE_SIDE * 2.0 * 100.0   # 1.6%
SOLANA_RT_FEE_PCT = SOLANA_FEE_SIDE * 2.0 * 100.0   # 3.0%

SIGNAL_FIELDS = [
    "signal_id", "study", "rule", "venue", "symbol", "pair_or_mint",
    "ts_utc", "entry_px", "stop_px", "risk_pct", "score", "meta_json"
]

OUTCOME_FIELDS = [
    "signal_id", "study", "rule", "venue", "symbol", "pair_or_mint",
    "ts_utc", "entry_px", "stop_px", "risk_pct", "rt_fee_pct",
    "ret_24h_net_pct", "max_gain_24h_pct", "max_dd_24h_pct", "net_r_24h",
    "ret_72h_net_pct", "max_gain_72h_pct", "max_dd_72h_pct", "net_r_72h",
    "ret_7d_net_pct", "max_gain_7d_pct", "max_dd_7d_pct", "net_r_7d",
    "status", "scored_at_utc"
]


def utc_now() -> int:
    return int(time.time())


def utc_iso(ts: int | None = None) -> str:
    if ts is None:
        ts = utc_now()
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def http_json(url: str, timeout: int = 20, tries: int = 3, headers: dict | None = None, post_data: dict | None = None):
    hdrs = {"User-Agent": "market-study-worker/1.0", "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    data = None
    if post_data is not None:
        data = json.dumps(post_data).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    for i in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            time.sleep(1.5 * (i + 1))
    return None


def http_text(url: str, timeout: int = 20, tries: int = 2, headers: dict | None = None):
    hdrs = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
    if headers:
        hdrs.update(headers)
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception:
            time.sleep(1.5 * (i + 1))
    return None


def ensure_dir(path: str):
    os.makedirs(path, exist_ok=True)


def load_json(path: str, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path: str, obj):
    ensure_dir(os.path.dirname(path) or ".")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, sort_keys=True)


def load_csv(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, "r", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def append_signals(out_dir: str, new_signals: list[dict]) -> int:
    ensure_dir(out_dir)
    sig_path = os.path.join(out_dir, "signals.csv")
    existing = load_csv(sig_path)
    seen = {r["signal_id"] for r in existing}
    to_add = [s for s in new_signals if s["signal_id"] not in seen]
    if not os.path.exists(sig_path):
        with open(sig_path, "w", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=SIGNAL_FIELDS).writeheader()
    if to_add:
        with open(sig_path, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=SIGNAL_FIELDS)
            for s in to_add:
                row = {k: s.get(k, "") for k in SIGNAL_FIELDS}
                w.writerow(row)
    return len(to_add)


def save_outcomes(out_dir: str, outcomes_by_id: dict[str, dict]):
    ensure_dir(out_dir)
    out_path = os.path.join(out_dir, "outcomes.csv")
    rows = sorted(outcomes_by_id.values(), key=lambda x: (int(x.get("ts_utc", 0)), x.get("signal_id", "")))
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=OUTCOME_FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in OUTCOME_FIELDS})


def compute_window_metrics(bars, ts0: int, entry_px: float, risk_pct: float, rt_fee_pct: float, hours: int, age_h: float):
    """Compute (ret_net_pct, max_gain_pct, max_dd_pct, net_r) from OHLC bars [[ts,o,h,l,c,...]]."""
    if age_h < hours or entry_px <= 0:
        return "", "", "", ""
    sub = [b for b in bars if ts0 <= b[0] <= ts0 + hours * 3600]
    if not sub:
        return "", "", "", ""
    max_h = max(b[2] for b in sub)
    min_l = min(b[3] for b in sub)
    close_px = sub[-1][4]
    raw_ret = (close_px / entry_px - 1.0) * 100.0
    net_ret = raw_ret - rt_fee_pct
    mg = (max_h / entry_px - 1.0) * 100.0
    md = (min_l / entry_px - 1.0) * 100.0
    denom = risk_pct * 100.0 if risk_pct and risk_pct > 0 else 10.0
    net_r = net_ret / denom
    return round(net_ret, 2), round(mg, 2), round(md, 2), round(net_r, 3)


def make_signal(study: str, rule: str, venue: str, symbol: str, pair_or_mint: str,
                bar_ts: int, entry_px: float, stop_px: float = 0.0, risk_pct: float = 0.0,
                score: float = 0.0, meta: dict | None = None, ts_utc: int | None = None) -> dict:
    ts = ts_utc if ts_utc is not None else utc_now()
    sid = f"{study}_{rule}_{pair_or_mint}_{bar_ts}"
    return {
        "signal_id": sid,
        "study": study,
        "rule": rule,
        "venue": venue,
        "symbol": symbol,
        "pair_or_mint": pair_or_mint,
        "ts_utc": ts,
        "entry_px": round(float(entry_px), 10),
        "stop_px": round(float(stop_px), 10) if stop_px else "",
        "risk_pct": round(float(risk_pct), 4) if risk_pct else "",
        "score": round(float(score), 3),
        "meta_json": json.dumps(meta or {}, separators=(",", ":")),
    }
