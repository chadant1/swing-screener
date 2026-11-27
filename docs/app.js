/* Swing Screener — front end. Reads data/scan.json written by the nightly scan. */
'use strict';

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const load = (k, d) => { try { const v = localStorage.getItem('ss_' + k); return v ? JSON.parse(v) : d; } catch { return d; } };
const save = (k, v) => { try { localStorage.setItem('ss_' + k, JSON.stringify(v)); } catch { /* private mode */ } };
const fmt = (x, d = 2) => (x == null || Number.isNaN(x) ? '—' : Number(x).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d }));
const pct = (x, d = 1) => (x == null ? '—' : `${x > 0 ? '+' : ''}${Number(x).toFixed(d)}%`);
const cls = (x) => (x == null ? '' : x >= 0 ? 'up' : 'down');
const gradeCls = (g) => (g === 'A+' ? 'g-Ap' : 'g-' + g);

const state = {
  data: null,
  charts: null,
  tab: load('tab', 'buy'),
  f: Object.assign({ q: '', grades: ['A+', 'A', 'B', 'C'], minRs: 0, hideEarn: true, sort: 'score' }, load('filters', {})),
  saved: new Set(load('saved', [])),
  settings: Object.assign({ account: 25000, risk: 1, maxPos: 25 }, load('settings', {})),
};

const SETUP_NAMES = {
  breakout: 'Breakout', pullback: 'Pullback bounce', setting_up: 'Setting up', pullback_watch: 'Pullback (watch)',
  weak_breakout: 'Weak breakout', in_base: 'In base', extended: 'Extended', failed: 'Failed breakout', none: 'No setup',
};

/* ------------------------------------------------------------ data */
async function fetchJSON(url, bust) {
  const r = await fetch(url + (bust ? `?t=${Date.now()}` : ''), { cache: bust ? 'no-store' : 'default' });
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.json();
}

async function loadData(bust = false) {
  const btn = $('#btn-refresh');
  btn.classList.add('spin');
  $('#banner-error').hidden = true;
  try {
    state.data = await fetchJSON('data/scan.json', bust);
    state.charts = null;
    render();
  } catch (e) {
    const b = $('#banner-error');
    b.textContent = `Couldn't load scan results (${e.message}). If you just set this up, run the scan once from GitHub Actions.`;
    b.hidden = false;
    $('#asof').textContent = 'No data';
  } finally {
    btn.classList.remove('spin');
  }
}

async function ensureCharts() {
  if (!state.charts) {
    try { state.charts = await fetchJSON('data/charts.json'); } catch { state.charts = {}; }
  }
  return state.charts;
}

/* ------------------------------------------------------------ render */
function render() {
  const d = state.data;
  if (!d) return;
  const gen = new Date(d.generated_at);
  $('#asof').textContent = `Data as of ${d.data_date} · ${d.universe.scanned} stocks`;
  $('#banner-sample').hidden = !d.sample;
  const ageDays = (Date.now() - gen.getTime()) / 864e5;
  const stale = $('#banner-stale');
  stale.hidden = d.sample || ageDays < 4;
  stale.textContent = `These results are ${Math.floor(ageDays)} days old — the nightly scan may have stopped. Check the Actions tab on GitHub.`;
  renderMarket(d.market);
  renderTabs();
}

function statusCls(s) { return s === 'Confirmed uptrend' ? 'st-good' : s === 'Correction' ? 'st-bad' : 'st-mid'; }

function idxStat(name, x) {
  if (!x) return '';
  return `<div class="stat"><span>${name}</span><b>${fmt(x.close)} <small class="${cls(x.chg_1d)}">${pct(x.chg_1d, 2)}</small></b>
    <span>${x.above50 ? '▲' : '▼'} 50d · ${x.above200 ? '▲' : '▼'} 200d · ${x.dist_days} dist. days</span></div>`;
}

function renderMarket(m) {
  const b = m.breadth;
  $('#market').innerHTML = `
    <div class="row1">
      <div>
        <div class="status ${statusCls(m.status)}"><span class="dot" style="background:currentColor"></span>${esc(m.status)}</div>
        <div class="muted small" style="margin-top:3px">${esc(m.note)}</div>
      </div>
      <div class="${statusCls(m.status)}" title="${m.score} of ${m.max} market checks pass">
        <div class="meter">${Array.from({ length: m.max }, (_, i) => `<i class="${i < m.score ? 'on' : ''}"></i>`).join('')}</div>
        <div class="small muted" style="text-align:right;margin-top:3px">${m.score}/${m.max} checks</div>
      </div>
    </div>
    ${m.early_uptrend ? '<div class="early">🟢 Early stage of a new advance — historically the best window for breakouts.</div>' : ''}
    <div class="stats">
      ${idxStat('S&P 500 (SPY)', m.spy)}
      ${idxStat('Nasdaq 100 (QQQ)', m.qqq)}
      <div class="stat"><span>Breadth: above 50-day</span><b>${b.above50}%</b><span>10 days ago ${b.above50_10d_ago}% · 200-day ${b.above200}%</span></div>
      <div class="stat"><span>New highs / lows</span><b><span class="up">${b.new_highs}</span> / <span class="down">${b.new_lows}</span></b><span>${b.in_uptrend} stocks in Stage 2</span></div>
      ${m.vix ? `<div class="stat"><span>VIX</span><b>${fmt(m.vix.close)}</b><span>${m.vix.falling ? 'Below' : 'Above'} 50-day (${fmt(m.vix.sma50)})</span></div>` : ''}
    </div>
    <details><summary>Show all market checks</summary>
      <ul class="checks-list">${m.checks.map((c) => `<li>${c.pass ? '<span class="up">✓</span>' : '<span class="down">✗</span>'} ${esc(c.label)}</li>`).join('')}</ul>
    </details>`;
}

function earningsSoon(s) { return s.days_to_earnings != null && s.days_to_earnings >= 0 && s.days_to_earnings <= 10; }

function listFor(tab) {
  const all = state.data.stocks;
  if (tab === 'buy') return all.filter((s) => s.setup.actionable && s.in_uptrend);
  if (tab === 'watch') return all.filter((s) => s.watch);
  if (tab === 'saved') return all.filter((s) => state.saved.has(s.symbol));
  return all;
}

function applyFilters(arr) {
  const f = state.f;
  const q = f.q.trim().toLowerCase();
  let out = arr.filter((s) => {
    if (q) return s.symbol.toLowerCase().includes(q) || (s.name || '').toLowerCase().includes(q);
    if (!f.grades.includes(s.grade)) return false;
    if ((s.rs_rating || 0) < f.minRs) return false;
    if (f.hideEarn && earningsSoon(s)) return false;
    return true;
  });
  const by = {
    score: (a, b) => b.score - a.score,
    rs: (a, b) => (b.rs_rating || 0) - (a.rs_rating || 0),
    risk: (a, b) => (a.setup.risk_pct ?? 99) - (b.setup.risk_pct ?? 99),
    off: (a, b) => (b.pct_off_high ?? -99) - (a.pct_off_high ?? -99),
    sym: (a, b) => a.symbol.localeCompare(b.symbol),
  }[f.sort];
  return out.sort(by);
}

const HINTS = {
  buy: 'Actionable today: fresh breakouts (≤ 5% past the pivot on heavy volume) and confirmed bounces off a rising moving average, in Stage 2 uptrends.',
  watch: 'Not buyable yet: tight bases just under a pivot and pullbacks to support. Set alerts or buy-stops at the entry price.',
  ranked: 'Every scanned stock ranked by score. Search any ticker to see why it does or doesn\'t qualify.',
  saved: 'Stocks you starred on this device.',
  sectors: 'Sectors ranked by relative strength of their SPDR ETF against the S&P 500 (weighted 1, 3 and 6 months).',
};

function renderTabs() {
  const d = state.data;
  $$('.tabs button').forEach((b) => b.classList.toggle('active', b.dataset.tab === state.tab));
  for (const t of ['buy', 'watch', 'ranked', 'saved']) {
    $('#n-' + t).textContent = applyFilters(listFor(t)).length;
  }
  $('#tab-hint').textContent = HINTS[state.tab];
  const isSec = state.tab === 'sectors';
  $('#sectors').hidden = !isSec;
  $('#list').hidden = isSec;
  $('#filters').hidden = isSec;
  if (isSec) return renderSectors(d.sectors);

  let items = applyFilters(listFor(state.tab));
  let warn = '';
  if (state.tab === 'buy' && d.market.status !== 'Confirmed uptrend' && items.length) {
    warn = `<div class="empty" style="padding:12px">⚠️ Market is in “${esc(d.market.status)}”. Breakouts fail more often now — consider smaller size or waiting.</div>`;
  }
  const limit = state.tab === 'ranked' && !state.f.q ? 150 : 1e9;
  const shown = items.slice(0, limit);
  $('#list').innerHTML = warn + (shown.length ? shown.map(card).join('') : emptyMsg())
    + (items.length > shown.length ? `<div class="empty">Showing top ${limit} of ${items.length}. Use search or filters to narrow.</div>` : '');
}

function emptyMsg() {
  const msg = {
    buy: 'No stocks pass every filter for a buy today. That\'s normal — the best setups are rare. Check the Watchlist.',
    watch: 'Nothing is setting up right now with your filters.',
    saved: 'Tap ☆ on any stock to save it here.',
    ranked: 'No stocks match your filters.',
  }[state.tab];
  return `<div class="empty">${msg}</div>`;
}

function dots(s) {
  return `<span class="dots" title="A+ checklist">${s.checklist.map((c) => `<i class="${c.pass === true ? 'y' : c.pass === false ? 'n' : 'u'}" title="${esc(c.label)}"></i>`).join('')}</span>`;
}

function card(s) {
  const st = s.setup;
  const tags = [];
  if (s.new_today) tags.push('<span class="tag new">New today</span>');
  if (earningsSoon(s)) tags.push(`<span class="tag warn">Earnings in ${s.days_to_earnings}d</span>`);
  if (s.rs_leads_price) tags.push('<span class="tag">RS line leading</span>');
  if (s.power_gap && s.power_gap.holding) tags.push(`<span class="tag">Power gap ${s.power_gap.days_ago}d ago</span>`);
  if (s.accelerating) tags.push('<span class="tag">Growth accelerating</span>');
  (s.penalties || []).filter((p) => !p.startsWith('Earnings')).forEach((p) => tags.push(`<span class="tag warn">${esc(p)}</span>`));
  const saved = state.saved.has(s.symbol);
  return `<article class="card" data-sym="${esc(s.symbol)}" tabindex="0" role="button" aria-label="${esc(s.symbol)} details">
    <div class="c-top">
      <span class="sym">${esc(s.symbol)}</span>
      <span class="grade ${gradeCls(s.grade)}">${s.grade}</span>
      <span class="score">${s.score}</span>
      <span class="price">${fmt(s.price)} <span class="${cls(s.chg_1d)} small">${pct(s.chg_1d, 1)}</span></span>
      <button class="star ${saved ? 'on' : ''}" data-star="${esc(s.symbol)}" aria-label="${saved ? 'Unsave' : 'Save'} ${esc(s.symbol)}">${saved ? '★' : '☆'}</button>
    </div>
    <div class="name">${esc(s.name)}${s.sector ? ' · ' + esc(s.sector) : ''}</div>
    <div class="setup"><b>${SETUP_NAMES[st.type] || st.type}</b> — ${esc(st.label)}</div>
    <div class="plan">
      ${st.entry ? `<span>Entry <b>${fmt(st.entry)}</b></span><span>Stop <b>${fmt(st.stop)}</b></span><span>Risk <b>${fmt(st.risk_pct, 1)}%</b></span>` : ''}
      <span>RS <b>${s.rs_rating ?? '—'}</b></span><span>Off high <b>${pct(s.pct_off_high)}</b></span>
    </div>
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">${dots(s)}<div class="tags">${tags.join('')}</div></div>
  </article>`;
}

function renderSectors(rows) {
  const max = Math.max(...rows.map((r) => Math.abs(r.rs63)), 1);
  $('#sectors').innerHTML = `<div class="table-wrap"><table>
    <thead><tr><th>#</th><th>Sector</th><th>ETF</th><th>1M</th><th>3M</th><th>6M</th><th>RS vs SPY (3M)</th><th>Stage 2</th><th>Median RS</th></tr></thead>
    <tbody>${rows.map((r) => `<tr>
      <td>${r.rank}</td><td>${esc(r.name)}</td><td>${r.etf}</td>
      <td class="${cls(r.r21)}">${pct(r.r21)}</td><td class="${cls(r.r63)}">${pct(r.r63)}</td><td class="${cls(r.r126)}">${pct(r.r126)}</td>
      <td><span class="bar" style="width:${Math.round(Math.abs(r.rs63) / max * 60)}px;background:var(${r.rs63 >= 0 ? '--green' : '--red'})"></span><span class="${cls(r.rs63)}">${pct(r.rs63)}</span></td>
      <td>${r.uptrend_count}/${r.members}</td><td>${r.median_rs ?? '—'}</td></tr>`).join('')}</tbody></table></div>
    <p class="muted small">The top 4 sectors pass the “leading group” check. Stage 2 = stocks in the sector passing the trend template.</p>`;
}

/* ------------------------------------------------------------ detail */
async function openDetail(sym) {
  const s = state.data.stocks.find((x) => x.symbol === sym);
  if (!s) return;
  const st = s.setup;
  const f = s.fundamentals || {};
  const dlg = $('#detail');
  const saved = state.saved.has(sym);
  const icon = (p) => (p === true ? '<span class="ic up">✓</span>' : p === false ? '<span class="ic down">✗</span>' : '<span class="ic muted">?</span>');
  const partsMax = { market: 15, group: 10, trend: 21, rs: 15, fundamentals: 14, setup: 25 };
  $('#detail-body').innerHTML = `
    <div class="sheet-head">
      <div>
        <div class="title"><h2>${esc(s.symbol)}</h2><span class="grade ${gradeCls(s.grade)}">${s.grade}</span>
          <span class="muted">Score ${s.score}/100</span>
          <button class="star ${saved ? 'on' : ''}" data-star="${esc(sym)}" aria-label="Save">${saved ? '★' : '☆'}</button></div>
        <div class="muted small">${esc(s.name)} · ${esc(s.sector || 'Sector n/a')}${s.industry ? ' · ' + esc(s.industry) : ''} · ${(s.index || []).join(', ')}</div>
        <div style="margin-top:4px"><b style="font-size:18px">${fmt(s.price)}</b> <span class="${cls(s.chg_1d)}">${pct(s.chg_1d, 2)}</span></div>
      </div>
      <button class="icon-btn close" data-close aria-label="Close">✕</button>
    </div>

    <div class="chart-wrap"><canvas class="chart" id="chart"></canvas><div class="chart-read" id="chart-read"></div></div>
    <div class="legend"><span><i style="background:#f5a524"></i>21 EMA</span><span><i style="background:#4c8dff"></i>50 SMA</span>
      <span><i style="background:#a78bfa"></i>150 SMA</span><span><i style="background:#f05252"></i>200 SMA</span>
      ${st.entry ? '<span><i style="background:#22c55e"></i>Entry / target</span><span><i style="background:#f05252;opacity:.6"></i>Stop</span>' : ''}</div>

    <div class="two" style="margin-top:14px">
      <div>
        <h3 style="margin-top:0">A+ checklist</h3>
        <ul class="checklist">${s.checklist.map((c) => `<li>${icon(c.pass)}<div>${esc(c.label)}<div class="d">${esc(c.detail)}</div></div></li>`).join('')}</ul>
      </div>
      <div>
        <h3 style="margin-top:0">Trade plan</h3>
        <div class="plan-box">
          <div class="small" style="margin-bottom:8px"><b>${SETUP_NAMES[st.type] || st.type}</b> — ${esc(st.label)}</div>
          ${st.entry ? `
          <div class="plan-grid">
            <div><span>Entry (buy-stop)</span><b>${fmt(st.entry)}</b></div>
            <div><span>Stop</span><b class="down">${fmt(st.stop)}</b></div>
            <div><span>Risk</span><b>${fmt(st.risk_pct, 1)}%</b></div>
            <div><span>Target 2R</span><b class="up">${fmt(st.target_2r)}</b></div>
            <div><span>Target 3R</span><b class="up">${fmt(st.target_3r)}</b></div>
            <div><span>${st.pivot ? 'Pivot' : 'Prior high'}</span><b>${fmt(st.pivot ?? st.target_high)}</b></div>
          </div>
          ${st.risk_note ? `<p class="small" style="color:var(--amber);margin:8px 0 0">${esc(st.risk_note)}</p>` : ''}
          <div class="size" id="sizing"></div>` : '<p class="muted small" style="margin:0">No entry level right now. Wait for a proper base or a pullback to a rising moving average.</p>'}
        </div>
        <h3>Score breakdown</h3>
        <div class="parts">${Object.entries(s.score_parts).map(([k, v]) => `<div><span class="muted">${k}</span>
          <div class="track"><div class="fill" style="width:${Math.min(100, v / partsMax[k] * 100)}%"></div></div><span>${v}/${partsMax[k]}</span></div>`).join('')}
          ${(s.penalties || []).map((p) => `<div><span class="down">penalty</span><span class="small">${esc(p)}</span><span></span></div>`).join('')}</div>
      </div>
    </div>

    <h3>Key numbers</h3>
    <div class="kv">
      <div><span>RS rating</span><b>${s.rs_rating ?? '—'}</b></div>
      <div><span>RS line</span><b>${s.rs_line_high ? 'New high' : s.rs_line_near ? 'Near high' : 'Lagging'}</b></div>
      <div><span>Off 52-wk high</span><b>${pct(s.pct_off_high)}</b></div>
      <div><span>Above 52-wk low</span><b>${pct(s.pct_above_low, 0)}</b></div>
      <div><span>vs 50-day</span><b>${pct(s.ext_50_pct)}</b></div>
      <div><span>3M / 6M / 12M</span><b>${pct(s.r63, 0)} / ${pct(s.r126, 0)} / ${pct(s.r252, 0)}</b></div>
      <div><span>EPS growth (prev)</span><b>${pct(f.eps_g, 0)} <small class="muted">(${pct(f.eps_g_prev, 0)})</small></b></div>
      <div><span>Revenue growth (prev)</span><b>${pct(f.rev_g, 0)} <small class="muted">(${pct(f.rev_g_prev, 0)})</small></b></div>
      <div><span>Next earnings</span><b>${f.next_earnings || '—'}</b></div>
      <div><span>Avg daily range</span><b>${fmt(s.adr_pct, 1)}%</b></div>
      <div><span>Avg $ volume</span><b>$${fmt(s.dollar_vol_m, 0)}M</b></div>
      <div><span>Power gap</span><b>${s.power_gap ? `${pct(s.power_gap.gap_pct)} ${s.power_gap.days_ago}d ago` : '—'}</b></div>
      ${st.base ? `<div><span>Base</span><b>${st.base.length}d, ${st.base.depth_pct}% deep</b></div>
      <div><span>Contractions</span><b>${(st.base.contractions || []).map((x) => x + '%').join(' → ')}</b></div>
      <div><span>Last 10 days range</span><b>${st.base.tight_pct}%${st.base.volume_dry ? ' · vol dry' : ''}</b></div>` : ''}
    </div>

    <div class="links">
      <a href="https://www.tradingview.com/chart/?symbol=${encodeURIComponent(sym)}" target="_blank" rel="noopener">TradingView ↗</a>
      <a href="https://finance.yahoo.com/quote/${encodeURIComponent(sym)}" target="_blank" rel="noopener">Yahoo Finance ↗</a>
    </div>`;
  renderSizing(s);
  if (!dlg.open) dlg.showModal();
  dlg.querySelector('.sheet-inner').scrollTop = 0;
  const charts = await ensureCharts();
  drawChart($('#chart'), charts[sym], st, $('#chart-read'));
}

function renderSizing(s) {
  const el = $('#sizing');
  if (!el) return;
  const { account, risk, maxPos } = state.settings;
  const e = s.setup.entry, st = s.setup.stop;
  const perShare = e - st;
  let shares = perShare > 0 ? Math.floor((account * risk / 100) / perShare) : 0;
  const capShares = Math.floor((account * maxPos / 100) / e);
  const capped = shares > capShares;
  shares = Math.min(shares, capShares);
  const pos = shares * e;
  el.innerHTML = `With a <b>$${fmt(account, 0)}</b> account risking <b>${risk}%</b>: buy <b>${shares.toLocaleString()} shares</b>
    ≈ $${fmt(pos, 0)} (${fmt(pos / account * 100, 1)}% of account), losing about <b>$${fmt(shares * perShare, 0)}</b> if stopped out.
    ${capped ? `<br><span class="muted">Capped by your ${maxPos}% max position size.</span>` : ''}
    <a href="#" data-open-settings class="small" style="color:var(--blue)">Change</a>`;
}

/* ------------------------------------------------------------ chart */
function drawChart(canvas, ser, setup, readout) {
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const dpr = window.devicePixelRatio || 1;
  const W = canvas.clientWidth, H = canvas.clientHeight;
  canvas.width = W * dpr; canvas.height = H * dpr;
  ctx.scale(dpr, dpr);
  const css = getComputedStyle(document.documentElement);
  const col = (v) => css.getPropertyValue(v).trim();
  ctx.clearRect(0, 0, W, H);
  if (!ser) {
    ctx.fillStyle = col('--muted'); ctx.font = '13px system-ui';
    ctx.fillText('No chart stored for this stock (only candidates get charts). Use TradingView below.', 12, 24);
    return;
  }
  const n = ser.c.length;
  const narrow = W < 520;
  const padR = 52, padT = narrow ? 30 : 22, volH = H * 0.18, priceH = H - volH - padT - 18;
  const plotW = W - padR - 6;
  const levels = [setup.entry, setup.stop, setup.target_3r].filter((x) => x != null);
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < n; i++) { lo = Math.min(lo, ser.l[i]); hi = Math.max(hi, ser.h[i]); }
  for (const k of ['e21', 's50']) for (const v of ser[k]) if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
  for (const v of levels) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
  const pad = (hi - lo) * 0.06; lo -= pad; hi += pad;
  const x = (i) => 6 + (i + 0.5) * plotW / n;
  const y = (p) => padT + (hi - p) / (hi - lo) * priceH;
  const bw = Math.max(1, plotW / n * 0.62);

  // grid + axis labels
  ctx.strokeStyle = col('--border'); ctx.fillStyle = col('--muted'); ctx.font = '10.5px system-ui'; ctx.lineWidth = 1;
  for (let k = 0; k <= 4; k++) {
    const p = lo + (hi - lo) * k / 4, yy = y(p);
    ctx.globalAlpha = 0.5; ctx.beginPath(); ctx.moveTo(6, yy); ctx.lineTo(6 + plotW, yy); ctx.stroke(); ctx.globalAlpha = 1;
    ctx.fillText(p.toFixed(p > 100 ? 0 : 2), W - padR + 6, yy + 3);
  }
  // month labels
  let lastM = '';
  ser.d.forEach((d, i) => { const m = d.slice(0, 7); if (m !== lastM && i > 2) { ctx.fillText(new Date(d + 'T12:00').toLocaleString(undefined, { month: 'short' }), x(i) - 8, H - 4); } lastM = m; });

  // volume
  const vmax = Math.max(...ser.v) || 1;
  const vBase = H - 18;
  for (let i = 0; i < n; i++) {
    const up = ser.c[i] >= (i ? ser.c[i - 1] : ser.o[i]);
    ctx.fillStyle = up ? col('--green') : col('--red'); ctx.globalAlpha = 0.35;
    const vh = ser.v[i] / vmax * volH;
    ctx.fillRect(x(i) - bw / 2, vBase - vh, bw, vh);
  }
  ctx.globalAlpha = 1;
  // candles
  for (let i = 0; i < n; i++) {
    const up = ser.c[i] >= ser.o[i];
    ctx.strokeStyle = ctx.fillStyle = up ? col('--green') : col('--red');
    ctx.beginPath(); ctx.moveTo(x(i), y(ser.h[i])); ctx.lineTo(x(i), y(ser.l[i])); ctx.stroke();
    const top = y(Math.max(ser.o[i], ser.c[i])), bot = y(Math.min(ser.o[i], ser.c[i]));
    ctx.fillRect(x(i) - bw / 2, top, bw, Math.max(1, bot - top));
  }
  // moving averages
  const line = (arr, color, w = 1.4) => {
    ctx.strokeStyle = color; ctx.lineWidth = w; ctx.beginPath(); let st = false;
    arr.forEach((v, i) => { if (v == null) { st = false; return; } if (!st) { ctx.moveTo(x(i), y(v)); st = true; } else ctx.lineTo(x(i), y(v)); });
    ctx.stroke();
  };
  line(ser.e21, '#f5a524'); line(ser.s50, '#4c8dff'); line(ser.s150, '#a78bfa', 1.1); line(ser.s200, '#f05252', 1.1);
  // levels
  const level = (p, color, label, dash) => {
    if (p == null || p < lo || p > hi) return;
    ctx.save(); ctx.strokeStyle = color; ctx.setLineDash(dash || [5, 4]); ctx.lineWidth = 1.2;
    ctx.beginPath(); ctx.moveTo(6, y(p)); ctx.lineTo(6 + plotW, y(p)); ctx.stroke(); ctx.restore();
    ctx.fillStyle = color; ctx.fillRect(W - padR + 2, y(p) - 8, padR - 4, 16);
    ctx.fillStyle = '#fff'; ctx.font = '600 10.5px system-ui'; ctx.fillText(label, W - padR + 5, y(p) + 4);
  };
  level(setup.target_3r, '#16a34a', '3R');
  level(setup.entry, '#22c55e', 'Buy');
  level(setup.stop, '#dc2626', 'Stop');

  const show = (i) => {
    readout.textContent = narrow
      ? `${ser.d[i]}  C ${ser.c[i]}  Vol ${(ser.v[i] / 1e6).toFixed(1)}M`
      : `${ser.d[i]}  O ${ser.o[i]}  H ${ser.h[i]}  L ${ser.l[i]}  C ${ser.c[i]}  Vol ${(ser.v[i] / 1e6).toFixed(2)}M`;
  };
  show(n - 1);
  canvas.onpointermove = (ev) => {
    const r = canvas.getBoundingClientRect();
    const i = Math.max(0, Math.min(n - 1, Math.floor((ev.clientX - r.left - 6) / plotW * n)));
    show(i);
  };
  canvas.onpointerleave = () => show(n - 1);
}

/* ------------------------------------------------------------ events */
function toggleSave(sym) {
  state.saved.has(sym) ? state.saved.delete(sym) : state.saved.add(sym);
  save('saved', [...state.saved]);
  $$(`[data-star="${CSS.escape(sym)}"]`).forEach((b) => { const on = state.saved.has(sym); b.classList.toggle('on', on); b.textContent = on ? '★' : '☆'; });
  if (state.tab === 'saved') renderTabs(); else $('#n-saved').textContent = applyFilters(listFor('saved')).length;
}

function bind() {
  $('.tabs').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-tab]'); if (!b) return;
    state.tab = b.dataset.tab; save('tab', state.tab); renderTabs();
  });
  $('#list').addEventListener('click', (e) => {
    const star = e.target.closest('[data-star]');
    if (star) { e.stopPropagation(); return toggleSave(star.dataset.star); }
    const c = e.target.closest('.card'); if (c) openDetail(c.dataset.sym);
  });
  $('#list').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && e.target.classList.contains('card')) openDetail(e.target.dataset.sym);
  });
  const persist = () => { save('filters', state.f); renderTabs(); };
  $('#f-q').addEventListener('input', (e) => { state.f.q = e.target.value; renderTabs(); });
  $('#f-rs').addEventListener('change', (e) => { state.f.minRs = +e.target.value || 0; persist(); });
  $('#f-earn').addEventListener('change', (e) => { state.f.hideEarn = e.target.checked; persist(); });
  $('#f-sort').addEventListener('change', (e) => { state.f.sort = e.target.value; persist(); });
  $('#f-grades').addEventListener('click', (e) => {
    const b = e.target.closest('[data-g]'); if (!b) return;
    const g = b.dataset.g, set = new Set(state.f.grades);
    set.has(g) ? set.delete(g) : set.add(g);
    state.f.grades = [...set]; b.classList.toggle('on', set.has(g)); persist();
  });
  // restore filter UI
  $('#f-rs').value = state.f.minRs; $('#f-earn').checked = state.f.hideEarn; $('#f-sort').value = state.f.sort;
  $$('#f-grades [data-g]').forEach((b) => b.classList.toggle('on', state.f.grades.includes(b.dataset.g)));

  $('#btn-refresh').addEventListener('click', () => loadData(true));
  $('#btn-settings').addEventListener('click', openSettings);
  document.addEventListener('click', (e) => {
    if (e.target.closest('[data-close]')) e.target.closest('dialog').close();
    if (e.target.closest('[data-open-settings]')) { e.preventDefault(); openSettings(); }
    const star = e.target.closest('#detail [data-star]'); if (star) toggleSave(star.dataset.star);
  });
  $$('dialog').forEach((d) => d.addEventListener('click', (e) => { if (e.target === d) d.close(); }));
  for (const [id, key] of [['#s-account', 'account'], ['#s-risk', 'risk'], ['#s-maxpos', 'maxPos']]) {
    $(id).addEventListener('change', (e) => {
      const v = parseFloat(e.target.value); if (!(v > 0)) return;
      state.settings[key] = v; save('settings', state.settings);
    });
  }
  $('#settings').addEventListener('close', () => {
    const open = $('#detail').open && $('#detail .sheet-head h2');
    if (open) { const sym = open.textContent; const s = state.data.stocks.find((x) => x.symbol === sym); if (s) renderSizing(s); }
  });
  window.addEventListener('resize', () => {
    if ($('#detail').open && state.charts) {
      const sym = $('#detail .sheet-head h2').textContent; const s = state.data.stocks.find((x) => x.symbol === sym);
      if (s) drawChart($('#chart'), state.charts[sym], s.setup, $('#chart-read'));
    }
  });
  // GitHub Actions link when hosted on GitHub Pages
  const h = location.hostname;
  if (h.endsWith('.github.io')) {
    const owner = h.split('.')[0], repo = location.pathname.split('/').filter(Boolean)[0];
    if (repo) $('#run-link').innerHTML = ` · <a href="https://github.com/${owner}/${repo}/actions/workflows/scan.yml" target="_blank" rel="noopener">Run a scan now ↗</a>`;
  }
}

function openSettings() {
  $('#s-account').value = state.settings.account; $('#s-risk').value = state.settings.risk; $('#s-maxpos').value = state.settings.maxPos;
  $('#settings').showModal();
}

bind();
loadData(false);
if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
