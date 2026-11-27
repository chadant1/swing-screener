"""Synthetic market data for offline demos and tests (python -m scanner.scan --sample).
Tickers are invented so sample output can never be mistaken for a real signal."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

SECTORS = ["Information Technology", "Financials", "Health Care", "Consumer Discretionary",
           "Consumer Staples", "Energy", "Industrials", "Materials", "Utilities",
           "Real Estate", "Communication Services"]
ETFS = ["XLK", "XLF", "XLV", "XLY", "XLP", "XLE", "XLI", "XLB", "XLU", "XLRE", "XLC"]
N = 504


def _dates():
    return pd.bdate_range(end=pd.Timestamp.today().normalize() - pd.Timedelta(days=1), periods=N)


def _ohlcv(close: np.ndarray, rng, vol_base=2e6, spread=0.012, vol=None, cap=None):
    n = len(close)
    prev = np.r_[close[0], close[:-1]]
    o = prev * (1 + rng.normal(0, spread / 3, n))
    hi = np.maximum(o, close) * (1 + np.abs(rng.normal(0, spread / 2, n)))
    lo = np.minimum(o, close) * (1 - np.abs(rng.normal(0, spread / 2, n)))
    if cap is not None:
        m = ~np.isnan(cap)
        hi[m] = np.minimum(hi[m], cap[m])
        o[m] = np.minimum(o[m], cap[m])
        close[m] = np.minimum(close[m], cap[m])
        lo = np.minimum(lo, np.minimum(o, close))
    v = vol if vol is not None else vol_base * rng.lognormal(0, 0.25, n)
    return pd.DataFrame({"Open": o, "High": hi, "Low": lo, "Close": close, "Volume": v}, index=_dates())


def _walk(rng, n, drift, sigma, start=50.0):
    return start * np.exp(np.cumsum(rng.normal(drift, sigma, n)))


def _waypoints(start, pts, rng, noise=0.004):
    """Piecewise-linear path through (bars, multiple-of-start) waypoints."""
    out, cur = [], start
    for bars, mult in pts:
        tgt = start * mult
        seg = np.linspace(cur, tgt, bars + 1)[1:]
        seg = seg * (1 + rng.normal(0, noise, bars))
        out.append(seg)
        cur = tgt
    return np.concatenate(out)


def _leader_with_base(rng, final: str):
    up = _walk(rng, N - 45, 0.0026, 0.009)
    up[-40:] = np.maximum.accumulate(up[-40:])
    peak = up[-1]
    base = _waypoints(peak, [(8, 0.84), (8, 0.975), (7, 0.90), (7, 0.98), (6, 0.945), (9, 0.985)], rng, 0.003)
    close = np.r_[up, base]
    cap = np.full(N, np.nan)
    cap[len(up):] = peak * 0.997
    vol = 2e6 * rng.lognormal(0, 0.2, N)
    vol[-12:] *= 0.55  # volume dries up on the right side of the base
    if final == "breakout":
        close[-1] = peak * 1.025
        cap[-1] = np.nan
        vol[-1] = 2e6 * 2.6
    elif final == "setting_up":
        close[-1] = peak * 0.98
    df = _ohlcv(close, rng, vol=vol, cap=cap, spread=0.008)
    df.iloc[len(up) - 1, df.columns.get_loc("High")] = peak * 1.004  # the pivot
    if final == "breakout":
        df.iloc[-1, df.columns.get_loc("Open")] = peak * 0.996
        df.iloc[-1, df.columns.get_loc("High")] = peak * 1.03
        df.iloc[-1, df.columns.get_loc("Low")] = peak * 0.99
    return df


def _leader_pullback(rng):
    up = _walk(rng, N - 6, 0.0028, 0.008)
    up[-30:] = np.maximum.accumulate(up[-30:])
    pb = _waypoints(up[-1], [(6, 0.925)], rng, 0.002)
    close = np.r_[up, pb]
    df = _ohlcv(close, rng, spread=0.008)
    e21 = df["Close"].ewm(span=21, adjust=False).mean()
    ma = float(e21.iat[-2])
    vol = df["Volume"].to_numpy().copy()
    vol[-6:-1] *= 0.6
    df["Volume"] = vol
    df.iloc[-2, df.columns.get_loc("Low")] = ma * 1.002
    df.iloc[-1, df.columns.get_loc("Open")] = df["Close"].iat[-2] * 0.997
    df.iloc[-1, df.columns.get_loc("Low")] = ma * 1.004
    df.iloc[-1, df.columns.get_loc("Close")] = df["Close"].iat[-2] * 1.022
    df.iloc[-1, df.columns.get_loc("High")] = df["Close"].iat[-1] * 1.002
    df.iloc[-1, df.columns.get_loc("Volume")] = vol[-2] * 1.8
    return df


def make_sample():
    rng = np.random.default_rng(7)
    # Benchmarks: an index that corrected and has just reclaimed its 50-day (early uptrend)
    first = _walk(rng, 380, 0.0005, 0.008, 480)
    spy_c = np.r_[first, _waypoints(first[-1], [(79, 1.08), (31, 1.01), (14, 1.075)], rng, 0.003)]
    bench = {"SPY": _ohlcv(spy_c, rng, vol_base=8e7, spread=0.006)}
    bench["QQQ"] = _ohlcv(spy_c * 0.9 * (1 + np.linspace(0, 0.05, N)), rng, vol_base=5e7, spread=0.007)
    vix = 18 + 4 * np.sin(np.linspace(0, 6, N)); vix[-40:] = np.linspace(26, 15, 40)
    bench["^VIX"] = _ohlcv(vix, rng, vol_base=0, spread=0.02)
    for i, etf in enumerate(ETFS):
        tilt = (0.0011 - i * 0.00012)
        bench[etf] = _ohlcv(spy_c * np.exp(np.cumsum(rng.normal(tilt - 0.0005, 0.004, N))), rng, vol_base=1e7)

    kinds = (["breakout"] * 6 + ["setting_up"] * 8 + ["pullback"] * 6 + ["extended"] * 8
             + ["uptrend"] * 22 + ["sideways"] * 25 + ["downtrend"] * 25)
    members, frames, funds = [], {}, {}
    today = date.today()
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    for i, kind in enumerate(kinds):
        sym = "Z" + letters[i % 26] + letters[(i * 7 + 3) % 26] + str(i % 10)
        sector = SECTORS[(i * 3) % 4] if kind in ("breakout", "setting_up", "pullback") else SECTORS[i % 11]
        members.append({"symbol": sym, "name": f"Sample Company {i+1}", "sector": sector,
                        "industry": f"Sample Industry {(i % 9) + 1}", "index": ["SP500"] if i % 3 else ["NDX", "SP500"]})
        if kind in ("breakout", "setting_up"):
            df = _leader_with_base(rng, kind)
        elif kind == "pullback":
            df = _leader_pullback(rng)
        elif kind == "extended":
            df = _ohlcv(_walk(rng, N, 0.0035, 0.012), rng)
        elif kind == "uptrend":
            df = _ohlcv(_walk(rng, N, 0.0012, 0.016), rng)
        elif kind == "sideways":
            df = _ohlcv(_walk(rng, N, 0.0, 0.015), rng)
        else:
            df = _ohlcv(_walk(rng, N, -0.0015, 0.017), rng)
        frames[sym] = df
        strong = kind in ("breakout", "setting_up", "pullback", "extended")
        eps = float(rng.uniform(22, 80) if strong else rng.uniform(-30, 25))
        rev = float(rng.uniform(12, 45) if strong else rng.uniform(-10, 15))
        days = int(rng.integers(4, 70)) if i % 5 else 6
        funds[sym] = {"eps_g": eps, "eps_g_prev": eps - float(rng.uniform(-15, 20)),
                      "rev_g": rev, "rev_g_prev": rev - float(rng.uniform(-8, 10)),
                      "next_earnings": (today + timedelta(days=days)).isoformat()}
    return members, frames, bench, funds
