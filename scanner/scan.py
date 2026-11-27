"""Nightly swing-trade screener.

    python -m scanner.scan            # real scan with Yahoo Finance data
    python -m scanner.scan --sample   # offline demo with synthetic data
    python -m scanner.scan --limit 50 # quick test on the first 50 tickers

Writes docs/data/scan.json (all results) and docs/data/charts.json (price history
for the candidates), which the web app in docs/ reads.
"""
from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .analysis import chart_series, index_state, sector_etf_state, sma, stock_metrics
from .universe import load_universe, save_universe

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "data"
FUND_CACHE = Path(__file__).with_name("fundamentals_cache.json")

SECTOR_ETF = {
    "Information Technology": "XLK", "Financials": "XLF", "Health Care": "XLV",
    "Consumer Discretionary": "XLY", "Consumer Staples": "XLP", "Energy": "XLE",
    "Industrials": "XLI", "Materials": "XLB", "Utilities": "XLU",
    "Real Estate": "XLRE", "Communication Services": "XLC",
}
YAHOO_SECTOR = {
    "Technology": "Information Technology", "Consumer Cyclical": "Consumer Discretionary",
    "Consumer Defensive": "Consumer Staples", "Healthcare": "Health Care",
    "Financial Services": "Financials", "Basic Materials": "Materials",
    "Communication Services": "Communication Services", "Energy": "Energy",
    "Industrials": "Industrials", "Utilities": "Utilities", "Real Estate": "Real Estate",
}
EARNINGS_WINDOW_DAYS = 10


# ------------------------------------------------------------------ data

def download(tickers: list[str], period: str = "2y") -> dict[str, pd.DataFrame]:
    import yfinance as yf

    frames: dict[str, pd.DataFrame] = {}

    def grab(chunk):
        for attempt in range(3):
            try:
                data = yf.download(chunk, period=period, interval="1d", auto_adjust=True,
                                   group_by="ticker", threads=True, progress=False)
                if data is not None and not data.empty:
                    return data
            except Exception as e:  # noqa: BLE001
                print(f"[download] attempt {attempt+1} failed: {e}")
            time.sleep(5 * (attempt + 1))
        return None

    def take(data, chunk):
        for t in chunk:
            try:
                df = data[t] if isinstance(data.columns, pd.MultiIndex) else data
                df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
                if len(df) >= 60:
                    df.index = pd.to_datetime(df.index).tz_localize(None)
                    frames[t] = df
            except KeyError:
                pass

    for i in range(0, len(tickers), 100):
        chunk = tickers[i:i + 100]
        data = grab(chunk)
        if data is not None:
            take(data, chunk)
        time.sleep(1)
    missing = [t for t in tickers if t not in frames]
    if missing:
        print(f"[download] retrying {len(missing)} missing tickers")
        for i in range(0, len(missing), 50):
            chunk = missing[i:i + 50]
            data = grab(chunk)
            if data is not None:
                take(data, chunk)
    print(f"[download] got {len(frames)}/{len(tickers)}")
    return frames


def _yoy(series: pd.Series):
    """Year-over-year growth for the latest and previous quarter from a
    newest-first quarterly series."""
    s = series.dropna()
    out = []
    for i in (0, 1):
        if len(s) > i + 4 and s.iloc[i + 4] != 0:
            cur, prev = float(s.iloc[i]), float(s.iloc[i + 4])
            out.append((cur - prev) / abs(prev) * 100)
        else:
            out.append(None)
    return out


def fetch_fundamentals(symbols: list[str]) -> dict[str, dict]:
    import yfinance as yf

    cache = json.loads(FUND_CACHE.read_text()) if FUND_CACHE.exists() else {}
    today = date.today()

    def fresh(rec):
        try:
            fetched = date.fromisoformat(rec["fetched"])
        except Exception:  # noqa: BLE001
            return False
        if (today - fetched).days > 5:
            return False
        ne = rec.get("next_earnings")
        return not (ne and fetched <= date.fromisoformat(ne) < today)  # earnings happened since

    def one(sym):
        rec: dict = {"fetched": today.isoformat()}
        try:
            tk = yf.Ticker(sym)
            try:
                q = tk.quarterly_income_stmt
                if q is not None and not q.empty:
                    q = q[sorted(q.columns, reverse=True)]
                    for key, names in (("eps", ("Diluted EPS", "Basic EPS")),
                                       ("rev", ("Total Revenue", "Operating Revenue"))):
                        for nm in names:
                            if nm in q.index:
                                g0, g1 = _yoy(q.loc[nm])
                                rec[f"{key}_g"], rec[f"{key}_g_prev"] = g0, g1
                                rec[f"{key}_last"] = float(q.loc[nm].dropna().iloc[0]) if q.loc[nm].notna().any() else None
                                break
            except Exception as e:  # noqa: BLE001
                rec["stmt_error"] = str(e)[:100]
            info = {}
            try:
                info = tk.info or {}
            except Exception as e:  # noqa: BLE001
                rec["info_error"] = str(e)[:100]
            if rec.get("eps_g") is None and info.get("earningsQuarterlyGrowth") is not None:
                rec["eps_g"] = info["earningsQuarterlyGrowth"] * 100
            if rec.get("rev_g") is None and info.get("revenueGrowth") is not None:
                rec["rev_g"] = info["revenueGrowth"] * 100
            rec["sector"] = YAHOO_SECTOR.get(info.get("sector", ""), "")
            rec["industry"] = info.get("industry", "")
            rec["name"] = info.get("shortName") or info.get("longName")
            ne = None
            for k in ("earningsTimestampStart", "earningsTimestamp"):
                ts = info.get(k)
                if ts:
                    d = datetime.fromtimestamp(ts, tz=timezone.utc).date()
                    if d >= today:
                        ne = d
                        break
            if ne is None:
                try:
                    cal = tk.calendar or {}
                    ds = cal.get("Earnings Date") if isinstance(cal, dict) else None
                    ds = [d for d in (ds or []) if d >= today]
                    ne = min(ds) if ds else None
                except Exception:  # noqa: BLE001
                    pass
            rec["next_earnings"] = ne.isoformat() if ne else None
        except Exception as e:  # noqa: BLE001
            rec["error"] = str(e)[:120]
        return sym, rec

    todo = [s for s in symbols if not (s in cache and fresh(cache[s]))]
    print(f"[fundamentals] {len(symbols) - len(todo)} cached, fetching {len(todo)}")
    with ThreadPoolExecutor(max_workers=4) as ex:
        for sym, rec in ex.map(one, todo):
            cache[sym] = rec
    FUND_CACHE.write_text(json.dumps(cache, indent=0, default=str))
    return {s: cache.get(s, {}) for s in symbols}


# ------------------------------------------------------------------ logic

def market_regime(bench: dict, metrics: dict) -> dict:
    spy = index_state(bench["SPY"])
    qqq = index_state(bench["QQQ"]) if "QQQ" in bench else None
    vix = None
    if "^VIX" in bench:
        vc = bench["^VIX"]["Close"]
        v50 = sma(vc, 50).iat[-1]
        vix = {"close": round(float(vc.iat[-1]), 2), "sma50": round(float(v50), 2),
               "falling": bool(vc.iat[-1] < v50)}
    ms = list(metrics.values())
    n = max(1, len(ms))
    breadth = {
        "above50": round(100 * sum(m["above50"] for m in ms) / n, 1),
        "above200": round(100 * sum(m["above200"] for m in ms) / n, 1),
        "above50_10d_ago": round(100 * sum(m["above50_10d"] for m in ms) / n, 1),
        "new_highs": sum(m["new_high"] for m in ms),
        "new_lows": sum(m["new_low"] for m in ms),
        "in_uptrend": sum(m["in_uptrend"] for m in ms),
        "count": len(ms),
    }
    checks = [
        ("S&P 500 above its 50-day", spy["above50"]),
        ("S&P 500 above its 200-day", spy["above200"]),
        ("S&P 500 200-day rising", spy["sma200_rising"]),
        ("Nasdaq 100 above its 50-day", bool(qqq and qqq["above50"])),
        ("Nasdaq 100 above its 200-day", bool(qqq and qqq["above200"])),
        (f"Over half of stocks above 50-day ({breadth['above50']}%)", breadth["above50"] >= 50),
        (f"Over half of stocks above 200-day ({breadth['above200']}%)", breadth["above200"] >= 50),
        (f"New highs ≥ new lows ({breadth['new_highs']} vs {breadth['new_lows']})", breadth["new_highs"] >= breadth["new_lows"]),
        (f"S&P distribution days ≤ 4 ({spy['dist_days']} in 25 sessions)", spy["dist_days"] <= 4),
        ("VIX below its 50-day (fear falling)", bool(vix and vix["falling"])),
    ]
    score = sum(ok for _, ok in checks)
    if score >= 8 and spy["above200"]:
        status = "Confirmed uptrend"
    elif score >= 5:
        status = "Uptrend under pressure"
    else:
        status = "Correction"
    early = bool(status == "Confirmed uptrend" and spy["reclaimed_50_recently"]
                 and breadth["above50"] - breadth["above50_10d_ago"] >= 10)
    notes = {
        "Confirmed uptrend": "Conditions favor new long positions in leading stocks.",
        "Uptrend under pressure": "Be selective: smaller positions, only the best setups, tighter stops.",
        "Correction": "Most breakouts fail in corrections. Favor cash and build a watchlist.",
    }[status]
    if early:
        notes = "Early in a new advance — historically the most rewarding window to buy breakouts in leaders."
    return {"status": status, "score": score, "max": len(checks), "early_uptrend": early,
            "note": notes, "checks": [{"label": l, "pass": bool(ok)} for l, ok in checks],
            "spy": spy, "qqq": qqq, "vix": vix, "breadth": breadth}


def sector_board(bench: dict, stocks: list[dict]) -> list[dict]:
    rows = []
    for name, etf in SECTOR_ETF.items():
        if etf not in bench:
            continue
        st = sector_etf_state(bench[etf], bench["SPY"])
        members = [s for s in stocks if s.get("sector") == name]
        rs = [s["rs_rating"] for s in members if s.get("rs_rating")]
        rows.append({"name": name, "etf": etf, **st, "members": len(members),
                     "uptrend_count": sum(s["in_uptrend"] for s in members),
                     "median_rs": int(np.median(rs)) if rs else None})
    rows.sort(key=lambda r: r["composite"], reverse=True)
    for i, r in enumerate(rows, 1):
        r["rank"] = i
        r.pop("composite")
    return rows


def industry_strength(stocks: list[dict]) -> dict[str, dict]:
    groups: dict[str, list[int]] = {}
    for s in stocks:
        if s.get("industry") and s.get("rs_rating"):
            groups.setdefault(s["industry"], []).append(s["rs_rating"])
    return {k: {"median_rs": int(np.median(v)), "members": len(v)} for k, v in groups.items()}


def score_stock(s: dict, regime: dict, sector_rank: dict, industries: dict) -> None:
    today = date.today()
    f = s.get("fundamentals") or {}
    setup = s["setup"]
    rs = s.get("rs_rating") or 0
    pts = {}

    pts["market"] = {"Confirmed uptrend": 15, "Uptrend under pressure": 7}.get(regime["status"], 0)

    rank = sector_rank.get(s.get("sector"))
    ind = industries.get(s.get("industry"), {})
    ind_strong = ind.get("members", 0) >= 3 and ind.get("median_rs", 0) >= 75
    g = 10 if rank and rank <= 3 else 7 if rank and rank <= 5 else 4 if rank and rank <= 7 else 0
    if ind_strong:
        g = max(g, 8)
    pts["group"] = g

    tchecks = list(s["trend"].values())
    pts["trend"] = 3 * sum(tchecks)

    r = 12 if rs >= 90 else 10 if rs >= 80 else 7 if rs >= 70 else 3 if rs >= 60 else 0
    r += 3 if s["rs_line_high"] else 1.5 if s["rs_line_near"] else 0
    pts["rs"] = r

    eps, rev = f.get("eps_g"), f.get("rev_g")
    fp = 0
    if eps is not None:
        fp += 6 if eps >= 25 else 4 if eps >= 20 else 1 if eps > 0 else 0
    if rev is not None:
        fp += 4 if rev >= 15 else 2 if rev >= 10 else 0
    accel = any(
        f.get(f"{k}_g") is not None and f.get(f"{k}_g_prev") is not None and f[f"{k}_g"] > f[f"{k}_g_prev"]
        for k in ("eps", "rev"))
    fp += 2 if accel else 0
    pg = s.get("power_gap")
    fp += 2 if pg and pg["holding"] else 0
    pts["fundamentals"] = fp

    t = setup["type"]
    sp = {"breakout": 25, "pullback": 22, "pullback_watch": 14, "weak_breakout": 10,
          "in_base": 6, "extended": 3}.get(t, 0)
    if t == "setting_up":
        b = setup.get("base", {})
        sp = 12 + (3 if (b.get("tight_pct") or 99) <= 10 else 0) + (3 if b.get("volume_dry") else 0) \
            + (2 if b.get("contracting") else 0)
    if (setup.get("logical_risk_pct") or 0) > 8:
        sp -= 6
    pts["setup"] = max(sp, 0)

    penalties = []
    ne = f.get("next_earnings")
    days_to_earn = (date.fromisoformat(ne) - today).days if ne else None
    if days_to_earn is not None and 0 <= days_to_earn <= EARNINGS_WINDOW_DAYS:
        penalties.append(("Earnings in %d days" % days_to_earn, 10))
    if (s.get("ext_50_pct") or 0) > 25:
        penalties.append(("More than 25% above 50-day (extended)", 5))
    if (s.get("dollar_vol_m") or 0) < 20:
        penalties.append(("Thin trading (< $20M/day)", 5))

    score = sum(pts.values()) - sum(p for _, p in penalties)
    s["score"] = int(round(max(0, min(100, score))))
    s["score_parts"] = {k: round(v, 1) for k, v in pts.items()}
    s["penalties"] = [lbl for lbl, _ in penalties]
    s["days_to_earnings"] = days_to_earn

    # ---- the A+ checklist from the strategy
    def fmt(x):
        return "n/a" if x is None else f"{x:+.0f}%"
    fund_pass = None if eps is None and rev is None else bool((eps or 0) >= 20 and (rev or 0) >= 10)
    setup_pass = bool(setup["actionable"] and (setup.get("logical_risk_pct") or 99) <= 8)
    earn_pass = None if ne is None else not (days_to_earn is not None and 0 <= days_to_earn <= EARNINGS_WINDOW_DAYS)
    s["checklist"] = [
        {"key": "market", "label": "Market in a confirmed uptrend", "pass": regime["status"] == "Confirmed uptrend",
         "detail": regime["status"] + (" (early stage)" if regime["early_uptrend"] else "")},
        {"key": "group", "label": "Sector or industry group is leading",
         "pass": bool((rank and rank <= 4) or ind_strong),
         "detail": (f"Sector rank {rank}/11" if rank else "Sector unknown")
         + (f"; industry median RS {ind['median_rs']}" if ind.get("members", 0) >= 3 else "")},
        {"key": "trend", "label": "Stage 2 uptrend (trend template)", "pass": bool(s["in_uptrend"] and rs >= 70),
         "detail": f"{sum(tchecks)}/7 price checks, RS {rs}"},
        {"key": "leader", "label": "Relative strength leader (RS ≥ 80, RS line near high)",
         "pass": bool(rs >= 80 and s["rs_line_near"]),
         "detail": f"RS {rs}; RS line {'at new high' if s['rs_line_high'] else 'near high' if s['rs_line_near'] else 'lagging'}"},
        {"key": "fundamentals", "label": "EPS ≥ 20% and revenue ≥ 10% growth", "pass": fund_pass,
         "detail": f"EPS {fmt(eps)}, revenue {fmt(rev)} YoY" + (" — accelerating" if accel else "")},
        {"key": "setup", "label": "Actionable entry with stop ≤ 8%", "pass": setup_pass, "detail": setup["label"]},
        {"key": "earnings", "label": f"No earnings in the next {EARNINGS_WINDOW_DAYS} days", "pass": earn_pass,
         "detail": f"Next report {ne}" if ne else "Date unknown"},
    ]
    all_pass = all(c["pass"] is True for c in s["checklist"])
    if all_pass:
        grade = "A+"
    elif s["score"] >= 75 and s["in_uptrend"]:
        grade = "A"
    elif s["score"] >= 60:
        grade = "B"
    elif s["score"] >= 45:
        grade = "C"
    else:
        grade = "D"
    s["grade"] = grade
    s["watch"] = bool(t in ("setting_up", "pullback_watch") and s["in_uptrend"] and rs >= 70)
    s["accelerating"] = accel

    if setup.get("entry") and setup.get("stop"):
        e, st = setup["entry"], setup["stop"]
        setup["target_2r"] = round(e + 2 * (e - st), 2)
        setup["target_3r"] = round(e + 3 * (e - st), 2)


# ------------------------------------------------------------------ main

def run(sample: bool = False, limit: int | None = None) -> dict:
    t0 = time.time()
    if sample:
        from .sample import make_sample
        members, frames, bench, funds = make_sample()
        source = "sample"
    else:
        members, source = load_universe()
        if limit:
            members = members[:limit]
        bench = download(["SPY", "QQQ", "^VIX", *SECTOR_ETF.values()])
        if "SPY" not in bench:
            raise SystemExit("Could not download SPY — aborting so the last good scan stays in place.")
        frames = download([m["symbol"] for m in members])
        funds = None

    spy = bench["SPY"]
    info = {m["symbol"]: m for m in members}
    metrics = {}
    for sym, df in frames.items():
        try:
            m = stock_metrics(df, spy)
        except Exception as e:  # noqa: BLE001
            print(f"[analyze] {sym}: {e}")
            continue
        if m:
            metrics[sym] = m

    raw = pd.Series({k: m["rs_raw"] for k, m in metrics.items() if m["rs_raw"] is not None})
    ratings = (raw.rank(pct=True) * 98 + 1).round().astype(int) if len(raw) else pd.Series(dtype=int)

    stocks = []
    for sym, m in metrics.items():
        mem = info.get(sym, {})
        m.pop("rs_raw", None)
        stocks.append({"symbol": sym, "name": mem.get("name", sym), "sector": mem.get("sector", ""),
                       "industry": mem.get("industry", ""), "index": mem.get("index", []),
                       "rs_rating": int(ratings.get(sym, 0)) or None, **m})

    # Fundamentals only for stocks that could plausibly qualify (keeps Yahoo calls low)
    cands = [s["symbol"] for s in stocks
             if sum(s["trend"].values()) >= 5 and (s["rs_rating"] or 0) >= 60]
    if funds is None:
        funds = fetch_fundamentals(cands)
    for s in stocks:
        f = funds.get(s["symbol"])
        if f:
            s["fundamentals"] = {k: (round(v, 1) if isinstance(v, float) else v) for k, v in f.items()
                                 if k in ("eps_g", "eps_g_prev", "rev_g", "rev_g_prev", "next_earnings")}
            if not s["sector"] and f.get("sector"):
                s["sector"] = f["sector"]
            if not s["industry"] and f.get("industry"):
                s["industry"] = f["industry"]
            if s["name"] == s["symbol"] and f.get("name"):
                s["name"] = f["name"]

    regime = market_regime(bench, metrics)
    sectors = sector_board(bench, stocks)
    srank = {r["name"]: r["rank"] for r in sectors}
    industries = industry_strength(stocks)
    for s in stocks:
        score_stock(s, regime, srank, industries)

    prev_top = set()
    prev_file = OUT / "scan.json"
    if prev_file.exists():
        try:
            prev = json.loads(prev_file.read_text())
            if prev.get("data_date") != str(spy.index[-1].date()):
                prev_top = {x["symbol"] for x in prev.get("stocks", []) if x.get("grade") in ("A+", "A")}
            else:
                prev_top = set(prev.get("prev_top", []))
        except Exception:  # noqa: BLE001
            pass
    for s in stocks:
        s["new_today"] = s["grade"] in ("A+", "A") and bool(prev_top) and s["symbol"] not in prev_top

    stocks.sort(key=lambda s: (-s["score"], s["symbol"]))
    chart_syms = [s["symbol"] for s in stocks
                  if s["grade"] in ("A+", "A", "B") or s["watch"] or s["setup"]["type"] != "none"][:250]
    charts = {sym: chart_series(frames[sym]) for sym in chart_syms}
    for s in stocks:
        s["has_chart"] = s["symbol"] in charts
    charts["SPY"] = chart_series(spy)

    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "data_date": str(spy.index[-1].date()),
        "sample": sample,
        "universe": {"members": len(members), "scanned": len(stocks), "source": source},
        "prev_top": sorted(prev_top),
        "market": regime,
        "sectors": sectors,
        "stocks": stocks,
        "runtime_s": round(time.time() - t0, 1),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "scan.json").write_text(json.dumps(out, separators=(",", ":"), default=str))
    (OUT / "charts.json").write_text(json.dumps(charts, separators=(",", ":")))
    if not sample:
        for s in stocks:
            if s["symbol"] in info:
                info[s["symbol"]].update({k: s[k] for k in ("sector", "industry", "name") if s.get(k)})
        save_universe(list(info.values()))
    g = pd.Series([s["grade"] for s in stocks]).value_counts().to_dict()
    print(f"[scan] {len(stocks)} stocks, market: {regime['status']} ({regime['score']}/{regime['max']}), grades: {g}, "
          f"{out['runtime_s']}s")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sample", action="store_true", help="use synthetic demo data (no network)")
    ap.add_argument("--limit", type=int, help="only scan the first N tickers")
    a = ap.parse_args()
    run(sample=a.sample, limit=a.limit)


if __name__ == "__main__":
    main()
