"""Investment Research System — FastAPI + FastMCP entry point."""

import contextlib

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from mcp.server.fastmcp import FastMCP
from starlette.routing import Route

from src.db import create_tables, engine
from src.scheduler import start_scheduler
from src.tools import register_all_tools
from src.widgets import register_all_widgets

# --- MCP Server (Claude) ---
mcp = FastMCP(
    "InvestMCP",
    stateless_http=True,  # Required for Railway (no sticky sessions)
)

# Register MCP tools (Claude surface)
register_all_tools(mcp)

# Build the MCP ASGI app (this also creates the session manager)
_mcp_starlette = mcp.streamable_http_app()


# --- FastAPI App (OpenBB Workspace + health + auth) ---
@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    await create_tables()
    start_scheduler()
    # Start the MCP session manager lifecycle
    async with mcp.session_manager.run():
        yield
    await engine.dispose()


app = FastAPI(
    title="Investment Research System",
    version="3.1",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # OpenBB Workspace + Cloudflare tunnel + localhost
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount the MCP handler at /mcp by extracting the route handler from the Starlette app
# (avoids sub-app lifespan issues — we manage the session manager in our own lifespan)
for route in _mcp_starlette.routes:
    if isinstance(route, Route) and route.path == "/mcp":
        app.routes.insert(0, Route("/mcp", endpoint=route.endpoint))
        break

# Register REST endpoints (OpenBB Workspace surface)
register_all_widgets(app)

# Schwab OAuth routes
from src.auth.schwab_oauth import router as schwab_router
app.include_router(schwab_router)

# Dashboard (Wave Terminal widget)
from src.dashboard import router as dashboard_router
app.include_router(dashboard_router)

# Research Hub (focus-ticker synced panels)
from src.research import router as research_router
app.include_router(research_router)

# OpenBB Agent (Claude copilot — optional, requires ANTHROPIC_API_KEY)
from src.agent import router as agent_router
app.include_router(agent_router)


# Health check
@app.get("/health")
async def health():
    return {"status": "ok"}
