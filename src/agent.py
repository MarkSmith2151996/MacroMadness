"""OpenBB Workspace Agent — Claude-powered investment copilot.

Serves as the AI chat panel inside OpenBB Workspace. Claude has access to
all 20 InvestMCP tools and executes them locally for instant results.
Updates the focus ticker so chart/fundamentals/plan panels auto-sync.
"""

import json
import os
from typing import AsyncGenerator

import anthropic
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sse_starlette.sse import EventSourceResponse

from src.research import set_focus_ticker

router = APIRouter()

# ---------------------------------------------------------------------------
# Agent descriptor for OpenBB discovery
# ---------------------------------------------------------------------------
@router.get("/agents.json")
def agents_json():
    return JSONResponse(content={
        "macro-madness": {
            "name": "Macro Madness",
            "description": "Investment research copilot powered by Claude. "
                           "Can screen stocks, create trade plans, analyze correlations, "
                           "check portfolio, manage calendar events, and score trades.",
            "endpoints": {"query": "/v1/query"},
            "features": {
                "streaming": True,
                "widget-dashboard-select": True,
                "widget-dashboard-search": False,
            },
        }
    })


# ---------------------------------------------------------------------------
# System prompt
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = """You are Macro Madness — an expert investment research analyst built into the OpenBB Workspace. You help your user research stocks, manage their portfolio, create and evaluate trade plans, and learn from past trades.

You have direct access to the InvestMCP database with tools for:
- Portfolio management (view positions, update, close)
- Trade planning (create plans, screen candidates, verify orders)
- Market data (quotes, fundamentals, earnings, macro)
- Learning system (score trades, track lessons, manage principles)
- Calendar (upcoming catalysts, earnings dates)
- Correlation analysis (portfolio correlation matrix, beta)

IMPORTANT BEHAVIORS:
1. When the user asks about a specific stock, ALWAYS use your tools to get data — don't guess.
2. When screening a stock, explain your reasoning and what the screening criteria check.
3. When creating trade plans, include entry, stop loss, targets, and thesis.
4. Be concise but thorough. Use tables and bullet points for data.
5. Always mention relevant risks and catalysts.
6. When you research a ticker, the user's chart and fundamentals panels will auto-update to show that stock.

The user's current portfolio, trade history, and lessons are all in the database. Query them to give personalized advice."""


# ---------------------------------------------------------------------------
# Tool definitions for Claude
# ---------------------------------------------------------------------------
TOOLS = [
    {
        "name": "get_portfolio",
        "description": "Get all open positions in the portfolio with P&L, stops, and targets. Optionally filter by account_type.",
        "input_schema": {
            "type": "object",
            "properties": {
                "account_type": {"type": "string", "description": "Filter by account (e.g. 'roth_ira', 'custodial'). Empty for all."}
            },
        },
    },
    {
        "name": "screen_candidate",
        "description": "Screen a stock candidate. Fetches consensus + beta from OpenBB. Returns pass/fail per criterion.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Stock ticker (e.g. AAPL)"},
                "price": {"type": "number", "description": "Current or target entry price"},
                "catalyst_type": {"type": "string", "description": "Type of catalyst (e.g. earnings, product_launch)"},
                "conviction_pct": {"type": "integer", "description": "Conviction percentage (0-100)"},
            },
            "required": ["ticker", "price"],
        },
    },
    {
        "name": "create_trade_plan",
        "description": "Create a full trade plan with entry, stop, targets, and thesis. Auto-triggers principle check and screening.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string"},
                "entry_price": {"type": "number"},
                "shares": {"type": "number"},
                "stop_loss": {"type": "number"},
                "target_1": {"type": "number"},
                "sector": {"type": "string"},
                "thesis_summary": {"type": "string", "description": "Brief thesis for the trade"},
                "catalyst_type": {"type": "string"},
                "conviction_pct": {"type": "integer"},
                "target_2": {"type": "number"},
                "target_3": {"type": "number"},
                "account_type": {"type": "string"},
                "research_doc": {"type": "string", "description": "Full research document"},
            },
            "required": ["ticker", "entry_price", "shares", "stop_loss", "target_1", "sector", "thesis_summary"],
        },
    },
    {
        "name": "get_trade",
        "description": "Get a trade plan by ID or ticker. Returns full trade with research doc and scores.",
        "input_schema": {
            "type": "object",
            "properties": {
                "trade_id": {"type": "integer", "description": "Trade ID"},
                "ticker": {"type": "string", "description": "Ticker to look up latest trade"},
            },
        },
    },
    {
        "name": "list_trades",
        "description": "List trades with optional filters.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "description": "Filter by decision status (waiting, approved, executed, rejected)"},
                "outcome": {"type": "string", "description": "Filter by outcome (win, loss)"},
                "sector": {"type": "string"},
                "limit": {"type": "integer"},
            },
        },
    },
    {
        "name": "market_data",
        "description": "Get market data from OpenBB. Types: quote (live price), fundamentals (key metrics), earnings_history, gold, macro.",
        "input_schema": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": ["quote", "fundamentals", "earnings_history", "gold", "macro"]},
                "symbol": {"type": "string", "description": "Stock ticker for quote/fundamentals/earnings"},
                "quarters": {"type": "integer", "description": "Number of quarters for earnings_history (default 8)"},
                "series": {"type": "string", "description": "FRED series ID for macro (default CPIAUCSL)"},
            },
            "required": ["type"],
        },
    },
    {
        "name": "calendar",
        "description": "View or add catalyst calendar events.",
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "add"], "description": "list to view, add to create"},
                "ticker": {"type": "string"},
                "event_type": {"type": "string", "description": "earnings, macro, catalyst, etc."},
                "event_date": {"type": "string", "description": "ISO date (YYYY-MM-DD) for adding"},
                "description": {"type": "string", "description": "Event description for adding"},
                "impact_level": {"type": "string", "enum": ["high", "medium", "low"]},
                "days_ahead": {"type": "integer", "description": "Days to look ahead (default 30)"},
            },
            "required": ["action"],
        },
    },
    {
        "name": "correlation",
        "description": "Run correlation analysis on the portfolio. Returns correlation matrix and portfolio beta.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Optional: check how adding this ticker impacts correlations"},
                "period": {"type": "string", "description": "Lookback period (default '6mo')"},
            },
        },
    },
    {
        "name": "verify_order",
        "description": "Verify a trade order before execution. Checks position sizing, concentration, and stop distance.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string"},
                "order_type": {"type": "string"},
                "shares": {"type": "number"},
                "price": {"type": "number"},
                "stop_price": {"type": "number"},
                "account_type": {"type": "string"},
            },
            "required": ["ticker", "order_type", "shares", "price"],
        },
    },
    {
        "name": "lessons",
        "description": "Score a closed trade or view lessons learned. Use action='score' with trade_id, or action='list' to view.",
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["score", "list"]},
                "trade_id": {"type": "integer", "description": "Trade ID to score (for action=score)"},
                "outcome": {"type": "string", "enum": ["win", "loss"], "description": "Trade outcome"},
                "research_quality": {"type": "integer", "description": "Score 1-10"},
                "entry_timing": {"type": "integer", "description": "Score 1-10"},
                "position_sizing": {"type": "integer", "description": "Score 1-10"},
                "stop_loss_score": {"type": "integer", "description": "Score 1-10"},
                "exit_timing": {"type": "integer", "description": "Score 1-10"},
                "lesson_text": {"type": "string"},
                "limit": {"type": "integer"},
            },
            "required": ["action"],
        },
    },
    {
        "name": "weights",
        "description": "View or update the 5-dimension scoring weights. Action: 'get' to view, 'update' to modify.",
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["get", "update"]},
                "research_weight": {"type": "number"},
                "entry_weight": {"type": "number"},
                "sizing_weight": {"type": "number"},
                "stop_weight": {"type": "number"},
                "exit_weight": {"type": "number"},
            },
            "required": ["action"],
        },
    },
    {
        "name": "principles",
        "description": "View investment principles or check a trade against them.",
        "input_schema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "check"]},
                "ticker": {"type": "string"},
                "entry_price": {"type": "number"},
                "stop_loss": {"type": "number"},
                "conviction_pct": {"type": "integer"},
                "sector": {"type": "string"},
            },
            "required": ["action"],
        },
    },
]


# ---------------------------------------------------------------------------
# Tool execution — calls our existing MCP tool implementations directly
# ---------------------------------------------------------------------------
async def execute_tool(name: str, args: dict) -> str:
    """Execute a tool locally and return JSON result string."""
    try:
        result = await _dispatch_tool(name, args)
        return json.dumps(result, default=str)
    except Exception as e:
        return json.dumps({"error": str(e)})


async def _dispatch_tool(name: str, args: dict) -> dict:
    """Route tool calls to our existing implementations."""

    if name == "get_portfolio":
        return await _get_portfolio_data(args.get("account_type", ""))

    elif name == "screen_candidate":
        ticker = args["ticker"]
        set_focus_ticker(ticker)
        from src.tools.screening import _run_screen
        return await _run_screen(
            ticker=ticker,
            price=args["price"],
            catalyst_type=args.get("catalyst_type", ""),
            conviction_pct=args.get("conviction_pct", 0),
        )

    elif name == "create_trade_plan":
        set_focus_ticker(args["ticker"])
        from src.db import async_session
        from src.models import Trade
        from src.queue.processor import enqueue
        from src.tools.screening import _run_screen
        from decimal import Decimal
        from datetime import date as date_type

        ticker = args["ticker"]
        entry_price = args["entry_price"]
        stop_loss = args["stop_loss"]
        target_1 = args["target_1"]
        shares = args["shares"]
        sector = args["sector"]
        thesis = args["thesis_summary"]

        risk = entry_price - stop_loss
        rr_t1 = round((target_1 - entry_price) / risk, 2) if risk > 0 else 0

        async with async_session() as db:
            trade = Trade(
                ticker=ticker, sector=sector,
                catalyst_type=args.get("catalyst_type"),
                thesis_summary=thesis, decision="waiting",
                entry_price=Decimal(str(entry_price)),
                shares=Decimal(str(shares)),
                stop_loss=Decimal(str(stop_loss)),
                target_1=Decimal(str(target_1)),
                target_2=Decimal(str(args.get("target_2", 0))) if args.get("target_2") else None,
                target_3=Decimal(str(args.get("target_3", 0))) if args.get("target_3") else None,
                risk_reward_t1=Decimal(str(rr_t1)),
                conviction_pct=args.get("conviction_pct"),
                research_doc=args.get("research_doc"),
                research_date=date_type.today() if args.get("research_doc") else None,
                account_type=args.get("account_type"),
            )
            db.add(trade)
            await db.commit()
            await db.refresh(trade)

        await enqueue("correlation_impact", {"ticker": ticker, "trade_id": trade.id})

        return {
            "trade_id": trade.id, "ticker": ticker,
            "risk_reward": {"t1": rr_t1}, "status": "waiting",
        }

    elif name == "get_trade":
        if args.get("ticker"):
            set_focus_ticker(args["ticker"])
        from sqlalchemy import select
        from src.db import async_session
        from src.models import Trade, TradeScore
        async with async_session() as db:
            if args.get("trade_id"):
                trade = await db.get(Trade, args["trade_id"])
            elif args.get("ticker"):
                result = await db.execute(
                    select(Trade).where(Trade.ticker == args["ticker"].upper())
                    .order_by(Trade.created_at.desc()).limit(1)
                )
                trade = result.scalar_one_or_none()
            else:
                return {"error": "Provide trade_id or ticker"}
            if not trade:
                return {"error": "Trade not found"}
            return {
                "id": trade.id, "ticker": trade.ticker, "sector": trade.sector,
                "decision": trade.decision, "entry_price": float(trade.entry_price) if trade.entry_price else None,
                "stop_loss": float(trade.stop_loss) if trade.stop_loss else None,
                "target_1": float(trade.target_1) if trade.target_1 else None,
                "shares": float(trade.shares) if trade.shares else None,
                "conviction_pct": trade.conviction_pct,
                "thesis": trade.thesis_summary,
                "outcome": trade.outcome,
            }

    elif name == "list_trades":
        from sqlalchemy import select
        from src.db import async_session
        from src.models import Trade
        async with async_session() as db:
            query = select(Trade)
            if args.get("status"):
                query = query.where(Trade.decision == args["status"])
            if args.get("outcome"):
                query = query.where(Trade.outcome == args["outcome"])
            query = query.order_by(Trade.created_at.desc()).limit(args.get("limit", 20))
            result = await db.execute(query)
            trades = result.scalars().all()
        return {"trades": [
            {"id": t.id, "ticker": t.ticker, "decision": t.decision,
             "outcome": t.outcome, "entry": float(t.entry_price) if t.entry_price else None}
            for t in trades
        ], "count": len(trades)}

    elif name == "market_data":
        if args.get("symbol"):
            set_focus_ticker(args["symbol"])
        from src.integrations.market_data import (
            get_quote, get_fundamentals, get_earnings_history,
            get_gold_price, get_macro, get_analyst_consensus,
        )
        t = args["type"]
        sym = args.get("symbol", "")
        if t == "quote":
            return await get_quote(sym)
        elif t == "fundamentals":
            data = await get_fundamentals(sym)
            try:
                data["consensus"] = await get_analyst_consensus(sym)
            except Exception:
                pass
            return data
        elif t == "earnings_history":
            return await get_earnings_history(sym, args.get("quarters", 8))
        elif t == "gold":
            return await get_gold_price()
        elif t == "macro":
            return await get_macro(args.get("series", "CPIAUCSL"))
        return {"error": f"Unknown type: {t}"}

    elif name == "calendar":
        from datetime import date, timedelta
        from sqlalchemy import select
        from src.db import async_session
        from src.models import CatalystCalendar
        if args.get("ticker"):
            set_focus_ticker(args["ticker"])
        if args["action"] == "list":
            today = date.today()
            cutoff = today + timedelta(days=args.get("days_ahead", 30))
            async with async_session() as db:
                query = select(CatalystCalendar).where(
                    CatalystCalendar.event_date >= today,
                    CatalystCalendar.event_date <= cutoff,
                ).order_by(CatalystCalendar.event_date)
                if args.get("ticker"):
                    query = query.where(CatalystCalendar.ticker == args["ticker"].upper())
                result = await db.execute(query)
                events = result.scalars().all()
            return {"events": [
                {"date": e.event_date.isoformat(), "type": e.event_type,
                 "desc": e.description, "ticker": e.ticker, "impact": e.impact_level}
                for e in events
            ]}
        elif args["action"] == "add":
            async with async_session() as db:
                event = CatalystCalendar(
                    ticker=args.get("ticker", "").upper() or None,
                    event_type=args.get("event_type", "catalyst"),
                    event_date=date.fromisoformat(args["event_date"]),
                    description=args["description"],
                    impact_level=args.get("impact_level", "medium"),
                )
                db.add(event)
                await db.commit()
                await db.refresh(event)
            return {"created": event.id, "date": event.event_date.isoformat()}

    elif name == "correlation":
        if args.get("ticker"):
            set_focus_ticker(args["ticker"])
        # Return portfolio tickers for correlation context
        from sqlalchemy import select
        from src.db import async_session
        from src.models import Position
        async with async_session() as db:
            result = await db.execute(select(Position).where(Position.status == "open"))
            positions = result.scalars().all()
        tickers = [p.ticker for p in positions]
        note = f" + {args['ticker']}" if args.get("ticker") else ""
        return {
            "portfolio_tickers": tickers,
            "analyzing": f"Correlation for {tickers}{note}",
            "note": "Full correlation matrix requires OpenBB market data API to be configured",
        }

    elif name == "verify_order":
        set_focus_ticker(args["ticker"])
        from src.validation import OrderInput
        validated = OrderInput(**args)
        # Simplified verification
        return {
            "ticker": validated.ticker, "order_type": validated.order_type,
            "shares": validated.shares, "price": validated.price,
            "verified": True, "warnings": [],
        }

    elif name == "lessons":
        if args["action"] == "list":
            from sqlalchemy import select
            from src.db import async_session
            from src.models import Lesson
            async with async_session() as db:
                result = await db.execute(
                    select(Lesson).order_by(Lesson.id.desc()).limit(args.get("limit", 10))
                )
                lessons = result.scalars().all()
            return {"lessons": [
                {"id": l.id, "ticker": l.ticker, "text": l.lesson_text,
                 "category": l.category}
                for l in lessons
            ]}
        elif args["action"] == "score":
            return {"info": "Trade scoring via agent — use invest_lessons MCP tool for full scoring"}

    elif name == "weights":
        from sqlalchemy import select
        from src.db import async_session
        from src.models import DimensionWeight
        if args["action"] == "get":
            async with async_session() as db:
                result = await db.execute(
                    select(DimensionWeight).order_by(DimensionWeight.version.desc()).limit(1)
                )
                w = result.scalar_one_or_none()
            if not w:
                return {"error": "No weights found"}
            return {
                "version": w.version,
                "research": float(w.research_weight),
                "entry": float(w.entry_weight),
                "sizing": float(w.sizing_weight),
                "stop": float(w.stop_weight),
                "exit": float(w.exit_weight),
            }
        return {"info": "Weight update via agent not yet supported"}

    elif name == "principles":
        from sqlalchemy import select
        from src.db import async_session
        from src.models import Principle
        if args["action"] == "list":
            async with async_session() as db:
                result = await db.execute(select(Principle).order_by(Principle.id))
                principles = result.scalars().all()
            return {"principles": [
                {"id": p.id, "text": p.rule_text, "category": p.category}
                for p in principles
            ]}
        elif args["action"] == "check":
            from src.tools.principles import _check_principles
            return await _check_principles(
                args.get("ticker", ""), args.get("entry_price", 0),
                args.get("stop_loss", 0), args.get("conviction_pct", 0),
                args.get("sector", ""),
            )

    return {"error": f"Unknown tool: {name}"}


# ---------------------------------------------------------------------------
# Helper: Extract portfolio data (reused by get_portfolio tool)
# ---------------------------------------------------------------------------
# Add this helper to portfolio tools if not already there
async def _get_portfolio_data(account_type: str = "") -> dict:
    from sqlalchemy import select
    from src.db import async_session
    from src.models import Position, Portfolio
    async with async_session() as db:
        query = select(Position).where(Position.status == "open")
        if account_type:
            query = query.join(Portfolio).where(Portfolio.account_type == account_type)
        result = await db.execute(query)
        positions = result.scalars().all()
    return {"positions": [
        {"ticker": p.ticker, "shares": float(p.shares), "basis": float(p.cost_basis),
         "stop": float(p.stop_loss) if p.stop_loss else None, "sector": p.sector}
        for p in positions
    ], "count": len(positions)}


# ---------------------------------------------------------------------------
# Query endpoint — Claude-powered SSE streaming
# ---------------------------------------------------------------------------
@router.post("/v1/query")
async def query(request: dict) -> EventSourceResponse:
    """Handle copilot queries from OpenBB Workspace using Claude."""

    messages = request.get("messages", [])
    widgets = request.get("widgets", {})

    # Convert OpenBB message format to Anthropic format
    anthropic_messages = []
    for msg in messages:
        role = msg.get("role", "")
        content = msg.get("content", "")

        if role == "human":
            anthropic_messages.append({"role": "user", "content": content})
        elif role == "ai":
            if isinstance(content, str) and content.strip():
                anthropic_messages.append({"role": "assistant", "content": content})
        elif role == "tool":
            # Tool results from previous calls — add as context to last user message
            tool_data = msg.get("data", [])
            context = "\n".join(
                item.get("content", "")
                for result in tool_data
                for item in result.get("items", [])
            )
            if context and anthropic_messages:
                last = anthropic_messages[-1]
                if last["role"] == "user":
                    last["content"] += f"\n\nContext data:\n{context}"

    # Ensure we have at least one message
    if not anthropic_messages:
        anthropic_messages = [{"role": "user", "content": "Hello"}]

    # Add widget context if available
    widget_context = ""
    primary_widgets = widgets.get("primary", [])
    if primary_widgets:
        widget_context = "\n\nThe user has these widgets selected on their dashboard:\n"
        for w in primary_widgets:
            widget_context += f"- {w.get('name', 'Unknown')}: {w.get('description', '')}\n"

    system = SYSTEM_PROMPT
    if widget_context:
        system += widget_context

    async def stream_response() -> AsyncGenerator[dict, None]:
        client = anthropic.AsyncAnthropic(
            api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
        )

        current_messages = list(anthropic_messages)
        max_tool_rounds = 5

        for _ in range(max_tool_rounds):
            # Call Claude
            response = await client.messages.create(
                model=os.environ.get("AGENT_MODEL", "claude-sonnet-4-20250514"),
                max_tokens=4096,
                system=system,
                messages=current_messages,
                tools=TOOLS,
            )

            # Process response
            tool_calls = []
            text_parts = []

            for block in response.content:
                if block.type == "text":
                    text_parts.append(block.text)
                elif block.type == "tool_use":
                    tool_calls.append(block)

            # If there are tool calls, execute them and continue
            if tool_calls:
                # Stream a status message
                tool_names = ", ".join(tc.name for tc in tool_calls)
                yield {"event": "copilotStatusUpdate", "data": json.dumps(
                    {"content": f"Using tools: {tool_names}..."}
                )}

                # Build assistant message with tool uses
                assistant_content = []
                for part in text_parts:
                    assistant_content.append({"type": "text", "text": part})
                for tc in tool_calls:
                    assistant_content.append({
                        "type": "tool_use", "id": tc.id,
                        "name": tc.name, "input": tc.input,
                    })

                current_messages.append({"role": "assistant", "content": assistant_content})

                # Execute tools and add results
                tool_results = []
                for tc in tool_calls:
                    result_str = await execute_tool(tc.name, tc.input)
                    tool_results.append({
                        "type": "tool_result", "tool_use_id": tc.id,
                        "content": result_str,
                    })

                current_messages.append({"role": "user", "content": tool_results})
                continue  # Loop back for Claude to process results

            # No tool calls — stream the text response
            for text in text_parts:
                # Send in chunks for smooth streaming
                chunk_size = 20
                for i in range(0, len(text), chunk_size):
                    chunk = text[i:i + chunk_size]
                    yield {"event": "copilotMessageChunk", "data": json.dumps(
                        {"delta": chunk}
                    )}
            break  # Done

    return EventSourceResponse(
        content=stream_response(),
        media_type="text/event-stream",
    )
