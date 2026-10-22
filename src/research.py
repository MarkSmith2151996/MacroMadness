"""Research Hub — focus-ticker system that syncs all panels in real time.

When Claude uses any MCP tool with a ticker, the focus updates and all
web widgets (TradingView chart, StockAnalysis, Current Plan) auto-refresh.
"""

from datetime import datetime

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter()

# ---------------------------------------------------------------------------
# In-memory focus state (shared across the single-process app)
# ---------------------------------------------------------------------------
_focus = {"ticker": None, "updated_at": None}


def set_focus_ticker(ticker: str):
    """Called by MCP tools to update the focused ticker."""
    _focus["ticker"] = ticker.upper().strip()
    _focus["updated_at"] = datetime.utcnow().isoformat()


def get_focus_ticker() -> dict:
    return _focus


# ---------------------------------------------------------------------------
# REST endpoints
# ---------------------------------------------------------------------------
@router.get("/focus")
async def focus_get():
    """Returns the current focus ticker. Polled by all research panels."""
    return _focus


@router.post("/focus/{ticker}")
async def focus_set(ticker: str):
    """Manually set focus ticker (also called internally by MCP tools)."""
    set_focus_ticker(ticker)
    return _focus


# ---------------------------------------------------------------------------
# TradingView Chart Panel
# ---------------------------------------------------------------------------
CHART_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Chart</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body { background: #0a0a0f; overflow: hidden; }
  #ticker-bar {
    background: #111827; border-bottom: 1px solid #1e293b;
    padding: 8px 16px; font-family: 'SF Mono', monospace;
    color: #f1f5f9; font-size: 14px; font-weight: 700;
    display: flex; align-items: center; gap: 8px;
  }
  #ticker-bar .label { color: #64748b; font-size: 11px; font-weight: 500; text-transform: uppercase; }
  #chart-container { width: 100%; height: calc(100vh - 40px); }
</style>
</head>
<body>
<div id="ticker-bar">
  <span class="label">Chart</span>
  <span id="current-ticker">--</span>
</div>
<div id="chart-container"></div>

<script type="text/javascript" src="https://s3.tradingview.com/tv.js"></script>
<script>
let currentTicker = null;
let widget = null;

function loadChart(ticker) {
  if (!ticker || ticker === currentTicker) return;
  currentTicker = ticker;
  document.getElementById('current-ticker').textContent = ticker;
  document.getElementById('chart-container').innerHTML = '';

  widget = new TradingView.widget({
    symbol: ticker,
    interval: "D",
    timezone: "America/New_York",
    theme: "dark",
    style: "1",
    width: "100%",
    height: "100%",
    container_id: "chart-container",
    hide_top_toolbar: false,
    hide_legend: false,
    save_image: false,
    toolbar_bg: "#111827",
    enable_publishing: false,
    allow_symbol_change: true,
    studies: ["MASimple@tv-basicstudies", "RSI@tv-basicstudies"],
  });
}

async function pollFocus() {
  try {
    const r = await fetch('/focus');
    const data = await r.json();
    if (data.ticker) loadChart(data.ticker);
  } catch(e) {}
}

pollFocus();
setInterval(pollFocus, 2000);
</script>
</body>
</html>"""


@router.get("/chart", response_class=HTMLResponse)
async def chart_panel():
    return CHART_HTML


# ---------------------------------------------------------------------------
# StockAnalysis Panel
# ---------------------------------------------------------------------------
FUNDAMENTALS_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Fundamentals</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body { background: #0a0a0f; font-family: 'SF Mono', monospace; }
  #ticker-bar {
    background: #111827; border-bottom: 1px solid #1e293b;
    padding: 8px 16px; color: #f1f5f9; font-size: 14px; font-weight: 700;
    display: flex; align-items: center; gap: 8px;
  }
  #ticker-bar .label { color: #64748b; font-size: 11px; font-weight: 500; text-transform: uppercase; }
  #ticker-bar a {
    margin-left: auto; color: #38bdf8; text-decoration: none;
    font-size: 11px; font-weight: 500;
  }
  #ticker-bar a:hover { text-decoration: underline; }
  iframe { width: 100%; height: calc(100vh - 40px); border: none; }
  .waiting { color: #475569; text-align: center; padding-top: 40vh; font-size: 14px; }
</style>
</head>
<body>
<div id="ticker-bar">
  <span class="label">Fundamentals</span>
  <span id="current-ticker">--</span>
  <a id="open-link" href="#" target="_blank">Open in browser &#8599;</a>
</div>
<div id="frame-container">
  <div class="waiting">Waiting for focus ticker...</div>
</div>

<script>
let currentTicker = null;

function loadFundamentals(ticker) {
  if (!ticker || ticker === currentTicker) return;
  currentTicker = ticker;
  document.getElementById('current-ticker').textContent = ticker;
  const url = 'https://stockanalysis.com/stocks/' + ticker.toLowerCase() + '/';
  document.getElementById('open-link').href = url;
  // Try iframe — if blocked, show link instead
  document.getElementById('frame-container').innerHTML =
    '<iframe src="' + url + '" sandbox="allow-scripts allow-same-origin allow-popups"></iframe>';
}

async function pollFocus() {
  try {
    const r = await fetch('/focus');
    const data = await r.json();
    if (data.ticker) loadFundamentals(data.ticker);
  } catch(e) {}
}

pollFocus();
setInterval(pollFocus, 2000);
</script>
</body>
</html>"""


@router.get("/fundamentals", response_class=HTMLResponse)
async def fundamentals_panel():
    return FUNDAMENTALS_HTML


# ---------------------------------------------------------------------------
# Current Plan Panel
# ---------------------------------------------------------------------------
PLAN_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Current Plan</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    background: #0a0a0f; color: #e2e8f0;
    font-family: 'SF Mono', monospace; padding: 12px 16px;
  }
  .header {
    display: flex; align-items: center; gap: 8px;
    margin-bottom: 10px; border-bottom: 1px solid #1e293b; padding-bottom: 8px;
  }
  .header .label { color: #64748b; font-size: 11px; font-weight: 500; text-transform: uppercase; }
  .header .ticker { font-size: 18px; font-weight: 700; color: #f1f5f9; }
  .header .status {
    margin-left: auto; padding: 2px 8px; border-radius: 4px;
    font-size: 10px; font-weight: 600; text-transform: uppercase;
  }
  .status-waiting { background: #78350f; color: #fcd34d; }
  .status-approved { background: #14532d; color: #86efac; }
  .status-rejected { background: #7f1d1d; color: #fca5a5; }
  .status-executed { background: #1e3a5f; color: #93c5fd; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 8px; margin-bottom: 10px; }
  .metric { background: #111827; border: 1px solid #1e293b; border-radius: 6px; padding: 8px 10px; }
  .metric .lbl { font-size: 9px; color: #64748b; text-transform: uppercase; letter-spacing: 0.5px; }
  .metric .val { font-size: 16px; font-weight: 700; color: #f1f5f9; margin-top: 2px; }
  .metric .val.positive { color: #22c55e; }
  .metric .val.negative { color: #ef4444; }
  .thesis { background: #111827; border: 1px solid #1e293b; border-radius: 6px; padding: 10px; font-size: 12px; line-height: 1.5; color: #cbd5e1; }
  .thesis .lbl { font-size: 9px; color: #64748b; text-transform: uppercase; margin-bottom: 4px; }
  .empty { color: #475569; font-style: italic; font-size: 13px; padding-top: 20px; text-align: center; }
  .targets { display: flex; gap: 6px; margin-bottom: 10px; }
  .target { background: #111827; border: 1px solid #1e293b; border-radius: 6px; padding: 6px 10px; flex: 1; text-align: center; }
  .target .lbl { font-size: 9px; color: #64748b; text-transform: uppercase; }
  .target .val { font-size: 14px; font-weight: 600; color: #22c55e; }
  .target .rr { font-size: 10px; color: #94a3b8; }
</style>
</head>
<body>
<div id="plan-content">
  <div class="empty">Waiting for focus ticker...</div>
</div>

<script>
let currentTicker = null;
const fmt = n => n == null ? '--' : '$' + Number(n).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});

async function loadPlan(ticker) {
  if (!ticker) return;
  currentTicker = ticker;
  const container = document.getElementById('plan-content');

  try {
    const r = await fetch('/api/current-plan/' + ticker);
    const data = await r.json();

    if (data.error || !data.trade) {
      container.innerHTML = `
        <div class="header">
          <span class="label">Plan</span>
          <span class="ticker">${ticker}</span>
        </div>
        <div class="empty">No active trade plan for ${ticker}</div>`;
      return;
    }

    const t = data.trade;
    const statusClass = 'status-' + (t.decision || 'waiting');

    container.innerHTML = `
      <div class="header">
        <span class="label">Current Plan</span>
        <span class="ticker">${t.ticker}</span>
        <span class="status ${statusClass}">${t.decision || 'waiting'}</span>
      </div>
      <div class="grid">
        <div class="metric">
          <div class="lbl">Entry</div>
          <div class="val">${fmt(t.entry_price)}</div>
        </div>
        <div class="metric">
          <div class="lbl">Stop Loss</div>
          <div class="val negative">${fmt(t.stop_loss)}</div>
        </div>
        <div class="metric">
          <div class="lbl">Shares</div>
          <div class="val">${t.shares || '--'}</div>
        </div>
        <div class="metric">
          <div class="lbl">Conviction</div>
          <div class="val">${t.conviction_pct ? t.conviction_pct + '%' : '--'}</div>
        </div>
        <div class="metric">
          <div class="lbl">Sector</div>
          <div class="val" style="font-size:12px">${t.sector || '--'}</div>
        </div>
        <div class="metric">
          <div class="lbl">Catalyst</div>
          <div class="val" style="font-size:12px">${t.catalyst_type || '--'}</div>
        </div>
      </div>
      <div class="targets">
        <div class="target">
          <div class="lbl">Target 1</div>
          <div class="val">${fmt(t.target_1)}</div>
          <div class="rr">${t.risk_reward_t1 ? t.risk_reward_t1 + 'R' : ''}</div>
        </div>
        <div class="target">
          <div class="lbl">Target 2</div>
          <div class="val">${fmt(t.target_2)}</div>
          <div class="rr">${t.risk_reward_t2 ? t.risk_reward_t2 + 'R' : ''}</div>
        </div>
        <div class="target">
          <div class="lbl">Target 3</div>
          <div class="val">${fmt(t.target_3)}</div>
          <div class="rr">${t.risk_reward_t3 ? t.risk_reward_t3 + 'R' : ''}</div>
        </div>
      </div>
      ${t.thesis_summary ? '<div class="thesis"><div class="lbl">Thesis</div>' + t.thesis_summary + '</div>' : ''}
    `;
  } catch(e) {
    container.innerHTML = '<div class="empty">Failed to load plan</div>';
  }
}

async function pollFocus() {
  try {
    const r = await fetch('/focus');
    const data = await r.json();
    if (data.ticker && data.ticker !== currentTicker) loadPlan(data.ticker);
  } catch(e) {}
}

pollFocus();
setInterval(pollFocus, 2000);
</script>
</body>
</html>"""


@router.get("/current-plan", response_class=HTMLResponse)
async def plan_panel():
    return PLAN_HTML


# ---------------------------------------------------------------------------
# Activity Log API (recent system events for the consolidated view)
# ---------------------------------------------------------------------------
@router.get("/api/activity")
async def api_activity(limit: int = 20):
    """Recent activity: trades, screens, calendar events."""
    from sqlalchemy import select, union_all, literal_column
    from src.db import async_session
    from src.models import Trade, CandidateScreen, CatalystCalendar

    items = []
    async with async_session() as db:
        # Recent trades
        result = await db.execute(
            select(Trade).order_by(Trade.created_at.desc()).limit(5)
        )
        for t in result.scalars().all():
            items.append({
                "time": t.created_at.isoformat() if t.created_at else "",
                "type": "trade",
                "text": f"Trade plan: {t.ticker} — {t.decision}",
                "ticker": t.ticker,
            })

        # Recent screens
        result = await db.execute(
            select(CandidateScreen).order_by(CandidateScreen.id.desc()).limit(5)
        )
        for s in result.scalars().all():
            items.append({
                "time": s.screened_at.isoformat() if s.screened_at else "",
                "type": "screen",
                "text": f"Screened {s.ticker}: {s.pass_fail}",
                "ticker": s.ticker,
            })

    items.sort(key=lambda x: x["time"], reverse=True)
    return items[:limit]


# ---------------------------------------------------------------------------
# Consolidated Research Dashboard (single Wave Terminal widget)
# ---------------------------------------------------------------------------
RESEARCH_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Research — Macro Madness</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    font-family: 'SF Mono', 'Cascadia Code', 'Fira Code', monospace;
    background: #0a0a0f; color: #e2e8f0;
    display: grid; grid-template-columns: 1fr 1fr;
    grid-template-rows: 40px 1fr 1fr;
    height: 100vh; overflow: hidden;
    gap: 1px; background-color: #1e293b;
  }
  .topbar {
    grid-column: 1 / -1;
    background: #111827;
    display: flex; align-items: center;
    padding: 0 16px; gap: 12px;
  }
  .topbar .logo { font-weight: 700; font-size: 13px; color: #f1f5f9; }
  .topbar .focus-ticker {
    background: #1e293b; border: 1px solid #334155; border-radius: 4px;
    padding: 3px 10px; font-size: 14px; font-weight: 700; color: #38bdf8;
    min-width: 80px; text-align: center;
  }
  .topbar .focus-label { font-size: 10px; color: #64748b; text-transform: uppercase; }
  .topbar .dot {
    width: 7px; height: 7px; border-radius: 50%; background: #22c55e;
    animation: pulse 2s infinite; margin-left: auto;
  }
  .topbar .status { font-size: 10px; color: #64748b; margin-left: 4px; }
  @keyframes pulse { 0%,100%{opacity:1} 50%{opacity:.4} }

  .panel { background: #0a0a0f; overflow: hidden; display: flex; flex-direction: column; }
  .panel-header {
    background: #111827; border-bottom: 1px solid #1e293b;
    padding: 6px 12px; font-size: 10px; font-weight: 600;
    text-transform: uppercase; letter-spacing: 1px; color: #64748b;
    display: flex; align-items: center; gap: 6px; flex-shrink: 0;
  }
  .panel-header .icon { font-size: 12px; }
  .panel-body { flex: 1; overflow: auto; }

  /* Chart panel — top left */
  .chart { grid-column: 1; grid-row: 2; }
  .chart .panel-body { height: 100%; }
  #chart-container { width: 100%; height: 100%; }

  /* Fundamentals panel — top right */
  .fundamentals { grid-column: 2; grid-row: 2; }
  .fundamentals iframe { width: 100%; height: 100%; border: none; }
  .fund-link {
    margin-left: auto; color: #38bdf8; text-decoration: none;
    font-size: 10px; font-weight: 400; text-transform: none; letter-spacing: 0;
  }
  .fund-link:hover { text-decoration: underline; }
  .fund-fallback {
    padding: 16px; color: #94a3b8; font-size: 12px; line-height: 1.6;
  }
  .fund-fallback a { color: #38bdf8; text-decoration: none; }
  .fund-fallback a:hover { text-decoration: underline; }

  /* Plan panel — bottom left */
  .plan { grid-column: 1; grid-row: 3; }
  .plan .panel-body { padding: 10px 12px; }
  .plan-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin-bottom: 8px; }
  .plan-metric {
    background: #111827; border: 1px solid #1e293b; border-radius: 5px;
    padding: 6px 8px;
  }
  .plan-metric .lbl { font-size: 8px; color: #64748b; text-transform: uppercase; letter-spacing: .5px; }
  .plan-metric .val { font-size: 15px; font-weight: 700; color: #f1f5f9; margin-top: 1px; }
  .plan-metric .val.neg { color: #ef4444; }
  .plan-metric .val.pos { color: #22c55e; }
  .plan-targets { display: flex; gap: 6px; margin-bottom: 8px; }
  .plan-target {
    flex: 1; background: #111827; border: 1px solid #1e293b;
    border-radius: 5px; padding: 5px 8px; text-align: center;
  }
  .plan-target .lbl { font-size: 8px; color: #64748b; text-transform: uppercase; }
  .plan-target .val { font-size: 13px; font-weight: 600; color: #22c55e; }
  .plan-target .rr { font-size: 9px; color: #94a3b8; }
  .plan-thesis {
    background: #111827; border: 1px solid #1e293b; border-radius: 5px;
    padding: 8px; font-size: 11px; line-height: 1.5; color: #cbd5e1;
    max-height: 80px; overflow-y: auto;
  }
  .plan-thesis .lbl { font-size: 8px; color: #64748b; text-transform: uppercase; margin-bottom: 3px; }
  .plan-status {
    display: inline-block; padding: 2px 8px; border-radius: 3px;
    font-size: 9px; font-weight: 600; text-transform: uppercase; margin-left: 8px;
  }
  .plan-status.waiting { background: #78350f; color: #fcd34d; }
  .plan-status.approved { background: #14532d; color: #86efac; }
  .plan-status.executed { background: #1e3a5f; color: #93c5fd; }
  .plan-status.rejected { background: #7f1d1d; color: #fca5a5; }

  /* Activity panel — bottom right */
  .activity { grid-column: 2; grid-row: 3; }
  .activity .panel-body { padding: 8px 12px; }
  .activity-item {
    display: flex; align-items: center; gap: 8px;
    padding: 5px 0; border-bottom: 1px solid #0f172a;
    font-size: 11px;
  }
  .activity-badge {
    font-size: 8px; font-weight: 700; padding: 2px 5px; border-radius: 3px;
    text-transform: uppercase; min-width: 50px; text-align: center;
  }
  .activity-badge.trade { background: #1e3a5f; color: #93c5fd; }
  .activity-badge.screen { background: #14532d; color: #86efac; }
  .activity-badge.calendar { background: #78350f; color: #fcd34d; }
  .activity-text { flex: 1; color: #cbd5e1; }
  .activity-ticker { font-weight: 700; color: #38bdf8; cursor: pointer; }
  .activity-time { font-size: 9px; color: #475569; }

  .empty { color: #475569; font-style: italic; font-size: 12px; padding: 16px 0; text-align: center; }
</style>
</head>
<body>

<!-- Top Bar -->
<div class="topbar">
  <span class="logo">MACRO MADNESS</span>
  <span class="focus-label">Focus</span>
  <span class="focus-ticker" id="focus-display">--</span>
  <div class="dot"></div>
  <span class="status" id="status-text">Waiting for Claude...</span>
</div>

<!-- Chart Panel -->
<div class="panel chart">
  <div class="panel-header"><span class="icon">&#x1F4C8;</span> Chart</div>
  <div class="panel-body"><div id="chart-container"></div></div>
</div>

<!-- Fundamentals Panel -->
<div class="panel fundamentals">
  <div class="panel-header">
    <span class="icon">&#x1F50D;</span> Fundamentals
    <a class="fund-link" id="fund-link" href="#" target="_blank">Open &#8599;</a>
  </div>
  <div class="panel-body" id="fund-body">
    <div class="fund-fallback">
      <div class="empty">Waiting for focus ticker...</div>
    </div>
  </div>
</div>

<!-- Plan Panel -->
<div class="panel plan">
  <div class="panel-header"><span class="icon">&#x1F4CB;</span> Current Plan</div>
  <div class="panel-body" id="plan-body">
    <div class="empty">No focus ticker yet</div>
  </div>
</div>

<!-- Activity Panel -->
<div class="panel activity">
  <div class="panel-header"><span class="icon">&#x26A1;</span> Activity</div>
  <div class="panel-body" id="activity-body">
    <div class="empty">Loading...</div>
  </div>
</div>

<script type="text/javascript" src="https://s3.tradingview.com/tv.js"></script>
<script>
let currentTicker = null;
let chartWidget = null;
const fmt = n => n == null ? '--' : '$' + Number(n).toLocaleString('en-US', {minimumFractionDigits:2, maximumFractionDigits:2});

// --- Chart ---
function loadChart(ticker) {
  document.getElementById('chart-container').innerHTML = '';
  try {
    chartWidget = new TradingView.widget({
      symbol: ticker, interval: "D", timezone: "America/New_York",
      theme: "dark", style: "1", width: "100%", height: "100%",
      container_id: "chart-container",
      hide_top_toolbar: false, hide_legend: false, save_image: false,
      toolbar_bg: "#111827", enable_publishing: false,
      allow_symbol_change: true,
      studies: ["MASimple@tv-basicstudies", "RSI@tv-basicstudies"],
    });
  } catch(e) {}
}

// --- Fundamentals ---
function loadFundamentals(ticker) {
  const url = 'https://stockanalysis.com/stocks/' + ticker.toLowerCase() + '/';
  document.getElementById('fund-link').href = url;
  document.getElementById('fund-body').innerHTML =
    '<iframe src="' + url + '" sandbox="allow-scripts allow-same-origin allow-popups" style="width:100%;height:100%;border:none"></iframe>';
  // If iframe fails (X-Frame-Options), show fallback after a timeout
  setTimeout(() => {
    try {
      const iframe = document.querySelector('.fundamentals iframe');
      if (iframe && !iframe.contentDocument?.body?.innerHTML) {
        showFundFallback(ticker);
      }
    } catch(e) {
      // Cross-origin — iframe loaded (good) or blocked
      // Can't detect, leave as-is
    }
  }, 3000);
}
function showFundFallback(ticker) {
  const t = ticker.toLowerCase();
  document.getElementById('fund-body').innerHTML = `
    <div class="fund-fallback">
      <div style="font-size:14px;font-weight:700;color:#f1f5f9;margin-bottom:8px">${ticker}</div>
      <a href="https://stockanalysis.com/stocks/${t}/" target="_blank">Stock Analysis &#8599;</a><br>
      <a href="https://finance.yahoo.com/quote/${ticker}/" target="_blank">Yahoo Finance &#8599;</a><br>
      <a href="https://finviz.com/quote.ashx?t=${ticker}" target="_blank">Finviz &#8599;</a><br>
      <a href="https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${ticker}&type=10-K" target="_blank">SEC Filings &#8599;</a>
    </div>`;
}

// --- Plan ---
async function loadPlan(ticker) {
  const body = document.getElementById('plan-body');
  try {
    const r = await fetch('/api/current-plan/' + ticker);
    const data = await r.json();
    if (data.error || !data.trade) {
      body.innerHTML = '<div class="empty">No trade plan for ' + ticker + '</div>';
      return;
    }
    const t = data.trade;
    body.innerHTML = `
      <div style="margin-bottom:6px">
        <span style="font-size:16px;font-weight:700;color:#f1f5f9">${t.ticker}</span>
        <span class="plan-status ${t.decision||'waiting'}">${t.decision||'waiting'}</span>
      </div>
      <div class="plan-grid">
        <div class="plan-metric"><div class="lbl">Entry</div><div class="val">${fmt(t.entry_price)}</div></div>
        <div class="plan-metric"><div class="lbl">Stop</div><div class="val neg">${fmt(t.stop_loss)}</div></div>
        <div class="plan-metric"><div class="lbl">Shares</div><div class="val">${t.shares||'--'}</div></div>
        <div class="plan-metric"><div class="lbl">Conviction</div><div class="val">${t.conviction_pct?t.conviction_pct+'%':'--'}</div></div>
        <div class="plan-metric"><div class="lbl">Sector</div><div class="val" style="font-size:11px">${t.sector||'--'}</div></div>
        <div class="plan-metric"><div class="lbl">Catalyst</div><div class="val" style="font-size:11px">${t.catalyst_type||'--'}</div></div>
      </div>
      <div class="plan-targets">
        <div class="plan-target"><div class="lbl">T1</div><div class="val">${fmt(t.target_1)}</div><div class="rr">${t.risk_reward_t1?t.risk_reward_t1+'R':''}</div></div>
        <div class="plan-target"><div class="lbl">T2</div><div class="val">${fmt(t.target_2)}</div><div class="rr">${t.risk_reward_t2?t.risk_reward_t2+'R':''}</div></div>
        <div class="plan-target"><div class="lbl">T3</div><div class="val">${fmt(t.target_3)}</div><div class="rr">${t.risk_reward_t3?t.risk_reward_t3+'R':''}</div></div>
      </div>
      ${t.thesis_summary?'<div class="plan-thesis"><div class="lbl">Thesis</div>'+t.thesis_summary+'</div>':''}
    `;
  } catch(e) { body.innerHTML = '<div class="empty">Failed to load</div>'; }
}

// --- Activity ---
async function loadActivity() {
  const body = document.getElementById('activity-body');
  try {
    const r = await fetch('/api/activity');
    const data = await r.json();
    if (!data.length) { body.innerHTML = '<div class="empty">No activity yet</div>'; return; }
    body.innerHTML = data.map(a => `
      <div class="activity-item">
        <span class="activity-badge ${a.type}">${a.type}</span>
        <span class="activity-text">${a.text}</span>
        ${a.ticker?'<span class="activity-ticker" onclick="setFocus(\''+a.ticker+'\')">'+a.ticker+'</span>':''}
      </div>
    `).join('');
  } catch(e) { body.innerHTML = '<div class="empty">Failed to load</div>'; }
}

// --- Focus sync ---
function setFocus(ticker) {
  fetch('/focus/' + ticker, {method:'POST'});
}

async function pollFocus() {
  try {
    const r = await fetch('/focus');
    const data = await r.json();
    if (data.ticker && data.ticker !== currentTicker) {
      currentTicker = data.ticker;
      document.getElementById('focus-display').textContent = currentTicker;
      document.getElementById('status-text').textContent = 'Live — ' + new Date().toLocaleTimeString();
      loadChart(currentTicker);
      loadFundamentals(currentTicker);
      loadPlan(currentTicker);
    }
  } catch(e) {}
}

// Init
loadActivity();
pollFocus();
setInterval(pollFocus, 2000);
setInterval(loadActivity, 15000);
</script>
</body>
</html>"""


@router.get("/research", response_class=HTMLResponse)
async def research_dashboard():
    return RESEARCH_HTML


@router.get("/api/current-plan/{ticker}")
async def api_current_plan(ticker: str):
    """Get the latest trade plan for a ticker."""
    from sqlalchemy import select

    from src.db import async_session
    from src.models import Trade

    ticker = ticker.upper().strip()
    async with async_session() as db:
        result = await db.execute(
            select(Trade).where(Trade.ticker == ticker)
            .order_by(Trade.created_at.desc()).limit(1)
        )
        trade = result.scalar_one_or_none()

    if not trade:
        return {"error": "No trade plan found", "ticker": ticker}

    return {
        "trade": {
            "ticker": trade.ticker,
            "decision": trade.decision,
            "entry_price": float(trade.entry_price) if trade.entry_price else None,
            "stop_loss": float(trade.stop_loss) if trade.stop_loss else None,
            "shares": float(trade.shares) if trade.shares else None,
            "target_1": float(trade.target_1) if trade.target_1 else None,
            "target_2": float(trade.target_2) if trade.target_2 else None,
            "target_3": float(trade.target_3) if trade.target_3 else None,
            "risk_reward_t1": float(trade.risk_reward_t1) if trade.risk_reward_t1 else None,
            "risk_reward_t2": float(trade.risk_reward_t2) if trade.risk_reward_t2 else None,
            "risk_reward_t3": float(trade.risk_reward_t3) if trade.risk_reward_t3 else None,
            "conviction_pct": trade.conviction_pct,
            "sector": trade.sector,
            "catalyst_type": trade.catalyst_type,
            "thesis_summary": trade.thesis_summary,
            "outcome": trade.outcome,
        }
    }
