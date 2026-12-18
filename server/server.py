"""MCP Tool Server — official MCP Python SDK (FastMCP), stdio transport.

Run:  python server/server.py
Any MCP client (Claude Desktop, an agent framework, scripts/generate_runs.py)
can then call the four tools below over JSON-RPC on stdio.

Tools: drug_info, check_appointment_slots, search_documents, score_lead.
All data is synthetic / educational. No real patient, clinic, or lead data.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tools import drug_info, check_appointment_slots, search_documents, score_lead  # noqa: E402
from mcp.server.fastmcp import FastMCP  # noqa: E402

mcp = FastMCP("zubair-agent-tools")


@mcp.tool(name="drug_info")
def drug_info_tool(name: str) -> dict:
    """Look up a drug (class, common use, dose note, warnings) in a small
    local educational dataset of 12 drugs. Not medical advice."""
    return drug_info(name)


@mcp.tool(name="check_appointment_slots")
def check_appointment_slots_tool(date: str, service: str = "general") -> dict:
    """Check free appointment slots on a synthetic clinic calendar.
    date is YYYY-MM-DD; service is dental, derma, physio, or general."""
    return check_appointment_slots(date, service)


@mcp.tool(name="search_documents")
def search_documents_tool(query: str, limit: int = 3) -> dict:
    """Search synthetic clinic SOP documents by keyword. Returns ranked
    snippets with doc-id citations."""
    return search_documents(query, limit)


@mcp.tool(name="score_lead")
def score_lead_tool(source: str, budget_usd: float, urgency: str,
                    has_whatsapp: bool, clinic_size: int = 1) -> dict:
    """Score a synthetic sales lead 0-100 (hot/warm/cold) with plain reasons.
    source: whatsapp, website_form, instagram, referral, walk_in.
    urgency: today, this_week, this_month, just_looking."""
    return score_lead(source, budget_usd, urgency, has_whatsapp, clinic_size)



if __name__ == "__main__":
    mcp.run()  # stdio transport
