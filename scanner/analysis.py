"""Pure price/volume analysis. Every function takes daily OHLCV DataFrames
(columns Open, High, Low, Close, Volume, oldest row first) and returns plain dicts,
so the logic can be tested without any network access."""
from __future__ import annotations

import numpy as np
import pandas as pd

# ---------------------------------------------------------------- helpers

def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def _ret(c: np.ndarray, k: int):
    return float(c[-1] / c[-1 - k] - 1) if len(c) > k and c[-1 - k] > 0 else None


def _f(x, nd=2):
    if x is None:
        return None
    try:
        if np.isnan(x):
            return None
    except TypeError:
        pass
    return round(float(x), nd)


def _b(x) -> bool:
    return bool(x)


def distribution_days(df: pd.DataFrame, lookback: int = 25) -> int:
    """Index closes down >=0.2% on higher volume than the prior day (O'Neil)."""
    c, v = df["Close"].values, df["Volume"].values
    n = len(c)
    cnt = 0
    for i in range(max(1, n - lookback), n):
        if c[i] < c[i - 1] * 0.998 and v[i] > v[i - 1] > 0:
            cnt += 1
    return cnt


# ---------------------------------------------------------------- market

def index_state(df: pd.DataFrame) -> dict:
    c = df["Close"]
    s50, s200 = sma(c, 50), sma(c, 200)
    close = float(c.iat[-1])
    above50 = close > s50.iat[-1]
    # "Crossed back above the 50-day within the last 20 sessions" = early in a new advance
    below_recently = bool((c.iloc[-21:-1] < s50.iloc[-21:-1]).any())
    return {
        "close": _f(close),
        "chg_1d": _f(_ret(c.values, 1) * 100),
        "sma50": _f(s50.iat[-1]),
        "sma200": _f(s200.iat[-1]),
        "above50": _b(above50),
        "above200": _b(close > s200.iat[-1]),
        "sma50_rising": _b(s50.iat[-1] > s50.iat[-11]),
        "sma200_rising": _b(s200.iat[-1] > s200.iat[-22]),
        "pct_off_high": _f((close / c.iloc[-252:].max() - 1) * 100),
        "dist_days": distribution_days(df),
        "reclaimed_50_recently": _b(above50 and below_recently),
    }


def sector_etf_state(etf: pd.DataFrame, spy: pd.DataFrame) -> dict:
    c = etf["Close"].values
    ratio = (etf["Close"] / spy["Close"].reindex(etf.index).ffill()).dropna().values
    rs63 = _ret(ratio, 63)
    rs126 = _ret(ratio, 126)
    rs21 = _ret(ratio, 21)
    comp = 0.5 * (rs63 or 0) + 0.3 * (rs126 or 0) + 0.2 * (rs21 or 0)
    return {
        "r21": _f((_ret(c, 21) or 0) * 100),
        "r63": _f((_ret(c, 63) or 0) * 100),
        "r126": _f((_ret(c, 126) or 0) * 100),
        "rs63": _f((rs63 or 0) * 100),
        "composite": comp,
    }


# ---------------------------------------------------------------- setups

def _base_as_of(h, l, c, v, vol50, end: int, max_len: int = 65):
    """Describe the consolidation that ends the day before `end`.
    The pivot is the highest high of the prior `max_len` sessions."""
    start = max(0, end - max_len)
    win = h[start:end]
    if len(win) < 20:
        return None
    pivot = float(win.max())
    peak = start + int(np.where(win == pivot)[0][-1])
    length = end - peak
    if length < 5:
        return None  # stock made a new high within the last week: no base yet
    base_low = float(l[peak:end].min())
    depth = 1 - base_low / pivot
    idx = np.arange(peak, end)
    segs = np.array_split(idx, 3) if length >= 9 else [idx]
    depths = [float((h[s].max() - l[s].min()) / h[s].max()) for s in segs if len(s)]
    contracting = len(depths) > 1 and all(depths[i + 1] <= depths[i] * 1.05 for i in range(len(depths) - 1))
    lo10 = max(peak, end - 10)
    tight = float((h[lo10:end].max() - l[lo10:end].min()) / h[lo10:end].max())
    dry = bool(np.mean(v[lo10:end]) < 0.85 * vol50[end - 1]) if vol50[end - 1] > 0 else False
    return {
        "pivot": pivot,
        "length": int(length),
        "low": base_low,
        "depth": float(depth),
        "depths": depths,
        "contracting": bool(contracting),
        "tight": tight,
        "dry": dry,
        "stop_low": float(l[lo10:end].min()),
        "valid": depth <= 0.35,
    }


def _risk(entry: float, logical_stop: float, floor=0.025, cap=0.08):
    risk = (entry - logical_stop) / entry
    note = None
    stop = logical_stop
    if risk > cap:
        stop = entry * (1 - cap)
        note = f"Logical stop was {risk*100:.1f}% away; capped at {cap*100:.0f}%"
    elif risk < floor:
        stop = entry * (1 - floor)
    risk = (entry - stop) / entry
    return stop, risk, note, (entry - logical_stop) / entry


def detect_setup(df: pd.DataFrame, in_uptrend: bool) -> dict:
    o, h, l, c, v = (df[k].values.astype(float) for k in ("Open", "High", "Low", "Close", "Volume"))
    vol50 = df["Volume"].rolling(50).mean().values
    n = len(c)
    t = n - 1
    out = {"type": "none", "label": "No actionable setup", "actionable": False}
    if n < 80:
        return out

    # --- 1) Breakout from a base (today or within the last 3 sessions)
    for k in range(0, 4):
        e = t - k
        b = _base_as_of(h, l, c, v, vol50, e)
        if not b or not b["valid"]:
            continue
        fresh = c[e] > b["pivot"] and (k == 0 or c[e - 1] <= b["pivot"])
        vr = v[e] / vol50[e - 1] if vol50[e - 1] > 0 else 0
        if fresh and vr >= 1.4:
            ext = c[t] / b["pivot"] - 1
            entry = b["pivot"] * 1.001
            stop, risk, note, lrisk = _risk(entry, b["stop_low"] * 0.995)
            when = "today" if k == 0 else f"{k} day{'s' if k > 1 else ''} ago"
            if ext > 0.05:
                typ, lab, act = "extended", f"Broke out {when}, now {ext*100:.1f}% past pivot — extended, don't chase", False
            elif c[t] < b["pivot"] * 0.98:
                typ, lab, act = "failed", f"Broke out {when} but fell back under the pivot", False
            else:
                typ, lab, act = "breakout", f"Breakout {when} on {vr:.1f}× average volume", True
            return {"type": typ, "label": lab, "actionable": act and in_uptrend,
                    "pivot": _f(b["pivot"]), "entry": _f(entry), "stop": _f(stop),
                    "risk_pct": _f(risk * 100, 1), "logical_risk_pct": _f(lrisk * 100, 1), "risk_note": note,
                    "vol_ratio": _f(vr), "ext_pct": _f(ext * 100, 1), "base": _base_summary(b), "days_ago": k}

    # --- 2) Pullback to a rising 21-day EMA or 50-day SMA
    if in_uptrend:
        e21 = df["Close"].ewm(span=21, adjust=False).mean().values
        s50 = df["Close"].rolling(50).mean().values
        recent_high = h[-15:].max()
        for name, ma, back in (("21-day EMA", e21, 5), ("50-day SMA", s50, 10)):
            if np.isnan(ma[t]) or np.isnan(ma[t - back]):
                continue
            rising = ma[t] > ma[t - back]
            touched = l[-3:].min() <= ma[t] * 1.015
            held = c[t] >= ma[t] * 0.985
            off_high = c[t] <= recent_high * 0.97
            if rising and touched and held and off_high:
                light = np.mean(v[-6:-1]) < vol50[t - 1]
                reversal = c[t] > o[t] and c[t] > c[t - 1] and (c[t] - l[t]) >= 0.5 * (h[t] - l[t] + 1e-9)
                entry = h[t] * 1.001
                stop, risk, note, lrisk = _risk(entry, min(l[-3:].min(), ma[t]) * 0.99)
                typ = "pullback" if reversal else "pullback_watch"
                lab = (f"Bounced off rising {name}" if reversal else f"Pulling back to rising {name} — wait for a reversal day")
                if light:
                    lab += " on light volume"
                return {"type": typ, "label": lab, "actionable": bool(reversal), "ma": name,
                        "entry": _f(entry), "stop": _f(stop), "risk_pct": _f(risk * 100, 1),
                        "logical_risk_pct": _f(lrisk * 100, 1), "risk_note": note,
                        "light_volume": bool(light), "target_high": _f(h[-63:].max())}

    # --- 3) Still inside a base
    b = _base_as_of(h, l, c, v, vol50, t)
    if b and b["valid"]:
        dist = c[t] / b["pivot"] - 1
        entry = b["pivot"] * 1.001
        stop, risk, note, lrisk = _risk(entry, b["stop_low"] * 0.995)
        common = {"pivot": _f(b["pivot"]), "entry": _f(entry), "stop": _f(stop), "risk_pct": _f(risk * 100, 1),
                  "logical_risk_pct": _f(lrisk * 100, 1), "risk_note": note, "base": _base_summary(b),
                  "dist_pct": _f(dist * 100, 1)}
        if -0.05 <= dist <= 0:
            return {"type": "setting_up", "label": f"Setting up {abs(dist)*100:.1f}% below pivot — buy-stop above {b['pivot']:.2f}",
                    "actionable": False, **common}
        if 0 < dist <= 0.05:
            vr = v[t] / vol50[t - 1] if vol50[t - 1] > 0 else 0
            return {"type": "weak_breakout", "label": f"Above pivot on light volume ({vr:.1f}×) — unconfirmed",
                    "actionable": False, "vol_ratio": _f(vr), **common}
        if dist < -0.05:
            return {"type": "in_base", "label": f"In a {b['length']}-day base, {abs(dist)*100:.0f}% below pivot",
                    "actionable": False, **common}
    return out


def _base_summary(b: dict) -> dict:
    return {"length": b["length"], "depth_pct": _f(b["depth"] * 100, 1),
            "contractions": [_f(d * 100, 1) for d in b["depths"]], "contracting": b["contracting"],
            "tight_pct": _f(b["tight"] * 100, 1), "volume_dry": b["dry"], "low": _f(b["low"])}


def power_gap(df: pd.DataFrame, lookback: int = 63):
    """Most recent gap-up of >=4% on >=2x average volume (an earnings-style 'power gap')."""
    o, l, c, v = (df[k].values for k in ("Open", "Low", "Close", "Volume"))
    vol50 = df["Volume"].rolling(50).mean().values
    n = len(c)
    for i in range(n - 1, max(51, n - lookback) - 1, -1):
        if o[i] >= c[i - 1] * 1.04 and vol50[i - 1] > 0 and v[i] >= 2 * vol50[i - 1] and c[i] >= o[i] * 0.99:
            return {"days_ago": int(n - 1 - i), "gap_pct": _f((o[i] / c[i - 1] - 1) * 100, 1),
                    "vol_ratio": _f(v[i] / vol50[i - 1], 1), "holding": bool(c[-1] > l[i]),
                    "date": str(df.index[i].date())}
    return None


# ---------------------------------------------------------------- stock

def stock_metrics(df: pd.DataFrame, spy: pd.DataFrame) -> dict | None:
    df = df.dropna(subset=["Close"]).copy()
    if len(df) < 60:
        return None
    c = df["Close"]
    cv = c.values.astype(float)
    h, l, v = df["High"], df["Low"], df["Volume"]
    price = float(cv[-1])
    s50, s150, s200 = sma(c, 50), sma(c, 150), sma(c, 200)
    e21 = ema(c, 21)
    high52 = float(h.iloc[-252:].max())
    low52 = float(l.iloc[-252:].min())
    vol50 = float(v.rolling(50).mean().iat[-1]) if len(v) >= 50 else float(v.mean())

    r = {k: _ret(cv, k) for k in (21, 63, 126, 189, 252)}
    parts = [(0.4, r[63]), (0.2, r[126]), (0.2, r[189]), (0.2, r[252])]
    have = [(w, x) for w, x in parts if x is not None]
    rs_raw = sum(w * x for w, x in have) / sum(w for w, _ in have) if have else None

    spy_c = spy["Close"].reindex(df.index).ffill()
    rsl = (c / spy_c).dropna()
    rsl_y = rsl.iloc[-252:]
    rs_line_high = bool(len(rsl_y) and rsl_y.iat[-1] >= rsl_y.max() * 0.995)
    rs_line_near = bool(len(rsl_y) and rsl_y.iat[-1] >= rsl_y.max() * 0.97)

    def val(s):
        return float(s.iat[-1]) if len(s) and not np.isnan(s.iat[-1]) else None

    S50, S150, S200 = val(s50), val(s150), val(s200)
    S200_prev = float(s200.iat[-22]) if len(s200) > 222 and not np.isnan(s200.iat[-22]) else None
    tt = {
        "price_above_150_200": S150 is not None and S200 is not None and price > S150 and price > S200,
        "sma150_above_200": S150 is not None and S200 is not None and S150 > S200,
        "sma200_rising": S200 is not None and S200_prev is not None and S200 > S200_prev,
        "sma50_above_150_200": None not in (S50, S150, S200) and S50 > S150 and S50 > S200,
        "price_above_50": S50 is not None and price > S50,
        "above_52w_low_30": price >= low52 * 1.30,
        "within_25_of_high": price >= high52 * 0.75,
    }
    in_uptrend = all(tt.values())
    setup = detect_setup(df, in_uptrend)
    adr = float(((h / l - 1).iloc[-20:]).mean() * 100)

    return {
        "price": _f(price),
        "chg_1d": _f((_ret(cv, 1) or 0) * 100),
        "r21": _f((r[21] or 0) * 100, 1), "r63": _f((r[63] or 0) * 100, 1),
        "r126": _f((r[126] or 0) * 100, 1), "r252": _f(r[252] * 100, 1) if r[252] is not None else None,
        "rs_raw": rs_raw,
        "rs_line_high": rs_line_high, "rs_line_near": rs_line_near,
        "rs_leads_price": rs_line_high and price < high52 * 0.97,
        "sma50": _f(S50), "sma150": _f(S150), "sma200": _f(S200), "ema21": _f(val(e21)),
        "high52": _f(high52), "low52": _f(low52),
        "pct_off_high": _f((price / high52 - 1) * 100, 1),
        "pct_above_low": _f((price / low52 - 1) * 100, 1),
        "ext_50_pct": _f((price / S50 - 1) * 100, 1) if S50 else None,
        "trend": {k: bool(x) for k, x in tt.items()},
        "in_uptrend": bool(in_uptrend),
        "above50": bool(S50 is not None and price > S50),
        "above200": bool(S200 is not None and price > S200),
        "above50_10d": bool(len(s50) > 11 and not np.isnan(s50.iat[-11]) and cv[-11] > s50.iat[-11]),
        "new_high": bool(h.iat[-1] >= high52),
        "new_low": bool(l.iat[-1] <= low52),
        "vol50": int(vol50),
        "dollar_vol_m": _f(vol50 * price / 1e6, 1),
        "adr_pct": _f(adr, 1),
        "setup": setup,
        "power_gap": power_gap(df),
    }


def chart_series(df: pd.DataFrame, bars: int = 140) -> dict:
    c = df["Close"]
    tail = df.iloc[-bars:]
    def r(s):
        return [None if np.isnan(x) else round(float(x), 2) for x in s.iloc[-bars:].values]
    return {
        "d": [str(x.date()) for x in tail.index],
        "o": r(tail["Open"]), "h": r(tail["High"]), "l": r(tail["Low"]), "c": r(tail["Close"]),
        "v": [int(x) for x in tail["Volume"].fillna(0).values],
        "e21": r(ema(c, 21)), "s50": r(sma(c, 50)), "s150": r(sma(c, 150)), "s200": r(sma(c, 200)),
    }
