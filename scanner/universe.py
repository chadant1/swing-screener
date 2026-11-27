"""Builds the list of stocks to scan: S&P 500 + Nasdaq-100.

Order of preference:
  1. Live constituent tables from Wikipedia
  2. The datasets/s-and-p-500-companies CSV on GitHub (S&P 500 only)
  3. The cached list in universe_cache.json (refreshed on every successful run)
"""
from __future__ import annotations

import io
import json
from datetime import date
from pathlib import Path

import pandas as pd
import requests

CACHE = Path(__file__).with_name("universe_cache.json")
UA = {"User-Agent": "Mozilla/5.0 (swing-screener; +https://github.com)"}

SP500_WIKI = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
NDX_WIKI = "https://en.wikipedia.org/wiki/Nasdaq-100"
SP500_CSV = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"


def _yahoo(sym: str) -> str:
    return str(sym).strip().upper().replace(".", "-")


def _tables(url: str) -> list[pd.DataFrame]:
    html = requests.get(url, headers=UA, timeout=30).text
    tables = pd.read_html(io.StringIO(html))
    for t in tables:  # flatten multi-row headers
        if isinstance(t.columns, pd.MultiIndex):
            t.columns = [str(c[-1]) for c in t.columns]
    return tables


def _pick(df: pd.DataFrame, *names: str):
    for n in names:
        for c in df.columns:
            if str(c).strip().lower() == n.lower():
                return c
    return None


def _from_table(df: pd.DataFrame, index_name: str) -> list[dict]:
    sym = _pick(df, "Symbol", "Ticker")
    name = _pick(df, "Security", "Company")
    sector = _pick(df, "GICS Sector")
    ind = _pick(df, "GICS Sub-Industry")
    out = []
    for _, r in df.iterrows():
        out.append({
            "symbol": _yahoo(r[sym]),
            "name": str(r[name]) if name else _yahoo(r[sym]),
            "sector": str(r[sector]) if sector else "",
            "industry": str(r[ind]) if ind else "",
            "index": [index_name],
        })
    return out


def _sp500() -> list[dict]:
    try:
        for t in _tables(SP500_WIKI):
            if _pick(t, "Symbol") and _pick(t, "GICS Sector") and len(t) > 400:
                return _from_table(t, "SP500")
        print("[universe] S&P 500 table not found on Wikipedia")
    except Exception as e:  # noqa: BLE001
        print(f"[universe] Wikipedia S&P 500 failed: {e}")
    try:
        df = pd.read_csv(io.StringIO(requests.get(SP500_CSV, timeout=30).text))
        return _from_table(df, "SP500")
    except Exception as e:  # noqa: BLE001
        print(f"[universe] GitHub S&P 500 CSV failed: {e}")
    return []


def _ndx() -> list[dict]:
    try:
        tables = _tables(NDX_WIKI)
        for t in tables:
            if _pick(t, "Ticker", "Symbol") and 90 <= len(t) <= 130:
                return _from_table(t, "NDX")
        print("[universe] Nasdaq-100 table not found; tables seen:",
              [(len(t), [str(c) for c in t.columns][:5]) for t in tables])
    except Exception as e:  # noqa: BLE001
        print(f"[universe] Wikipedia Nasdaq-100 failed: {e}")
    return []


def load_universe() -> tuple[list[dict], str]:
    cache = json.loads(CACHE.read_text())
    cached = {m["symbol"]: m for m in cache["members"]}

    sp, ndx = _sp500(), _ndx()
    source = "live" if (sp and ndx) else "partly cached" if (sp or ndx) else "cached"
    if not sp:
        sp = [m for m in cached.values() if "SP500" in m["index"]]
    if not ndx:
        ndx = [m for m in cached.values() if "NDX" in m["index"]]

    merged: dict[str, dict] = {}
    for m in sp + ndx:
        cur = merged.get(m["symbol"])
        if cur is None:
            merged[m["symbol"]] = {**m, "index": list(m["index"])}
        else:
            cur["index"] = sorted(set(cur["index"]) | set(m["index"]))
            for k in ("sector", "industry"):
                if not cur.get(k) and m.get(k):
                    cur[k] = m[k]
            if cur["name"] == cur["symbol"]:
                cur["name"] = m["name"]
    # Fill blanks from the cache (keeps sectors looked up on earlier runs)
    for s, m in merged.items():
        old = cached.get(s, {})
        for k in ("sector", "industry"):
            if not m.get(k) and old.get(k):
                m[k] = old[k]

    members = sorted(merged.values(), key=lambda d: d["symbol"])
    return members, source


def save_universe(members: list[dict]) -> None:
    CACHE.write_text(json.dumps({
        "source": "last successful scan",
        "updated": date.today().isoformat(),
        "members": members,
    }, indent=0))
