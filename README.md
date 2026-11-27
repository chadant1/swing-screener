# Swing Screener

A free screener for long swing trades that you hold for weeks or months. It runs on its own every weeknight, scans every **S&P 500 and Nasdaq-100** stock, and shows the results in an app you can install on your **phone and desktop**.

Each stock is graded **A+ to D**. It earns an A+ only when everything lines up:

| # | Check | What it looks for |
|---|-------|-------------------|
| 1 | **Market** | S&P 500 & Nasdaq 100 above rising 50/200-day averages, healthy breadth, ≤ 4 distribution days, VIX falling (8+ of 10 checks = *confirmed uptrend*) |
| 2 | **Group** | Sector ETF in the top 4 of 11 by relative strength vs. the S&P 500, or the industry's median RS ≥ 75 |
| 3 | **Stage 2 trend** | Price > 50 > 150 > 200-day, 200-day rising ≥ 1 month, ≥ 30% above 52-wk low, within 25% of 52-wk high, RS ≥ 70 |
| 4 | **Leadership** | RS rating ≥ 80 and RS line within 3% of its 52-week high |
| 5 | **Fundamentals** | Latest quarter EPS ≥ +20% and revenue ≥ +10% YoY (bonus for acceleration and a recent power gap) |
| 6 | **Setup** | Breakout from a sound base on ≥ 1.4× volume and ≤ 5% past the pivot, **or** a reversal off a rising 21-day EMA / 50-day SMA, with a logical stop ≤ 8% away |
| 7 | **Earnings** | No report due in the next 10 days |

For every setup the app gives an **entry, stop, 2R/3R targets and a position size** based on your account size and how much you risk per trade.

## The app

**Open it:** `https://<your-username>.github.io/swing-screener/`

The app has five tabs:
- **Buy now** — stocks that are actionable today (fresh breakouts and confirmed pullback bounces).
- **Watchlist** — tight bases just below a pivot, and pullbacks reaching support. Set alerts at the entry price.
- **Ranked** — every stock by score. Search any ticker to see which checks it passes and fails.
- **★ Saved** — stocks you starred.
- **Sectors** — sector leadership table.

**Install it on your phone:**
- **iPhone/iPad (Safari):** Share button → *Add to Home Screen*
- **Android (Chrome):** ⋮ menu → *Install app* (or *Add to Home screen*)
- **Desktop (Chrome/Edge):** install icon at the right end of the address bar

Settings (⚙) hold your account size, risk per trade and max position size. They're saved on that device only.

## How it runs

```
GitHub Actions (weeknights 22:17 UTC)
  └─ python -m scanner.scan  → downloads 2 years of daily prices (Yahoo Finance via yfinance)
                               → writes docs/data/scan.json + charts.json
  └─ commits the results and deploys docs/ to GitHub Pages
```

- **Run a scan now:** *Actions* tab → **Nightly scan** → **Run workflow**. A link to this is also in the app's footer.
- A full scan takes about 5–15 minutes. Fundamentals are cached for 5 days, and refresh right after a company reports.
- GitHub turns off scheduled workflows in a repo with no activity for 60 days. The nightly commits usually count as activity. If the scans stop, open the Actions tab and re-enable the workflow.

## Run it on your computer

```bash
pip install -r requirements.txt
python -m scanner.scan            # real scan
python -m scanner.scan --limit 50 # quick test on 50 tickers
python -m scanner.scan --sample   # offline demo with invented tickers
python -m http.server -d docs 8000   # then open http://localhost:8000
```

## Customize

- **Thresholds and scoring:** `score_stock()` and `market_regime()` in `scanner/scan.py`.
- **Setup detection** (base, pivot, pullback rules): `scanner/analysis.py`.
- **Universe:** `scanner/universe.py`. The S&P 500 list refreshes from Wikipedia on each run. Wikipedia no longer has a Nasdaq-100 member table, so that list comes from `scanner/universe_cache.json`. Edit that file when the index changes (it rebalances each December).
- **Schedule:** the `cron` line in `.github/workflows/scan.yml`.

## Limitations

- Yahoo Finance data is free and unofficial. It can be delayed or have gaps, or stop working if Yahoo changes its site. The last good scan stays in place if a download fails.
- Fundamentals come from Yahoo's quarterly statements. Some companies are missing data, which shows as "?" in the checklist.
- Pattern detection is rule-based. Always look at the chart yourself before trading.

**This is an educational tool, not financial advice.** Even A+ setups fail often. What makes money over time is keeping losses small at the stop and letting winners run.
