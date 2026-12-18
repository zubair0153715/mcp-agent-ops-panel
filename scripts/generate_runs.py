"""Generate REAL agent run logs by calling the MCP server over stdio.

Each "run" is one agent task = 1-3 tool calls through the official MCP
client (JSON-RPC on stdio). Latency is measured with time.perf_counter
around every call. Some runs deliberately call tools with bad input so the
ops panel shows real failures with real reasons — failures are not faked,
they are the server's actual error responses.

Cost: tools run locally, so measured tool cost is $0. For planning we also
record an illustrative LLM orchestration estimate, assumption stated in
runs.json meta: 900 input + 250 output tokens per run at $0.15 / $0.60
per 1M tokens (small-model class pricing). It is an estimate, not a bill.

Output: runs.json (repo root, read by the panel) + printed summary.
"""
import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

EST_INPUT_TOKENS, EST_OUTPUT_TOKENS = 900, 250
EST_USD = round(EST_INPUT_TOKENS * 0.15 / 1e6 + EST_OUTPUT_TOKENS * 0.60 / 1e6, 6)

# (scenario label, [(tool, args), ...]) — mixed good and deliberately bad input
DRUGS = ["metformin", "dapagliflozin", "amlodipine", "atorvastatin", "omeprazole",
         "amoxicillin", "paracetamol", "ibuprofen", "cetirizine", "salbutamol",
         "insulin glargine", "losartan"]
SCENARIOS = []
for d in DRUGS:
    SCENARIOS.append((f"Patient asks about {d}", [("drug_info", {"name": d})]))
for svc, day in [("dental", "2026-12-21"), ("derma", "2026-12-22"), ("physio", "2026-12-23"),
                 ("general", "2026-12-24"), ("dental", "2026-12-28"), ("derma", "2026-12-29"),
                 ("physio", "2026-12-30"), ("general", "2026-12-31"), ("dental", "2027-01-04"),
                 ("general", "2026-12-20")]:  # 2026-12-20 is a Sunday -> closed, still success
    SCENARIOS.append((f"Check {svc} slots on {day}",
                      [("check_appointment_slots", {"date": day, "service": svc})]))
for q in ["appointment reminder no-show", "insulin fridge storage temperature",
          "lead score budget urgency whatsapp", "denied claim appeal documents",
          "agent run log latency failure", "emergency chest pain after hours",
          "human approves draft reply ticket", "patient data consent privacy",
          "cold chain vaccine expiry", "double booking slot doctor"]:
    SCENARIOS.append((f"Search SOPs: {q}", [("search_documents", {"query": q, "limit": 3})]))
LEADS = [("whatsapp", 900, "today", True, 3), ("website_form", 500, "this_week", True, 1),
         ("instagram", 100, "just_looking", False, 1), ("referral", 1200, "today", True, 6),
         ("walk_in", 300, "this_month", False, 2), ("whatsapp", 0, "this_week", True, 1),
         ("website_form", 750, "today", False, 4), ("instagram", 450, "this_month", True, 2),
         ("referral", 200, "just_looking", False, 1), ("whatsapp", 1500, "this_week", True, 8)]
for src, bud, urg, wa, size in LEADS:
    SCENARIOS.append((f"Score {src} lead, budget ${bud}",
                      [("score_lead", {"source": src, "budget_usd": bud, "urgency": urg,
                                       "has_whatsapp": wa, "clinic_size": size})]))
# Multi-tool agent runs (the realistic shape: chain tools in one task)
SCENARIOS += [
    ("Book dental + check SOP", [("check_appointment_slots", {"date": "2026-12-21", "service": "dental"}),
                                 ("search_documents", {"query": "appointment reminder confirmation"})]),
    ("Drug question + storage SOP", [("drug_info", {"name": "insulin glargine"}),
                                     ("search_documents", {"query": "insulin fridge storage"})]),
    ("Hot lead -> slots", [("score_lead", {"source": "whatsapp", "budget_usd": 900, "urgency": "today",
                                           "has_whatsapp": True, "clinic_size": 3}),
                           ("check_appointment_slots", {"date": "2026-12-22", "service": "derma"})]),
    ("Diabetes drug + privacy SOP", [("drug_info", {"name": "dapagliflozin"}),
                                     ("search_documents", {"query": "patient data privacy consent"})]),
    ("Full intake: lead + slots + SOP", [("score_lead", {"source": "referral", "budget_usd": 1100,
                                                         "urgency": "today", "has_whatsapp": True, "clinic_size": 5}),
                                         ("check_appointment_slots", {"date": "2026-12-23", "service": "physio"}),
                                         ("search_documents", {"query": "lead follow-up hot human"})]),
    ("Pain relief options check", [("drug_info", {"name": "paracetamol"}),
                                   ("drug_info", {"name": "ibuprofen"})]),
]
# Deliberate failures — real server errors, recorded as-is
SCENARIOS += [
    ("Drug not in dataset", [("drug_info", {"name": "warfarin"})]),
    ("Misspelled drug name", [("drug_info", {"name": "metformn"})]),
    ("Empty drug name", [("drug_info", {"name": "  "})]),
    ("Bad date format", [("check_appointment_slots", {"date": "21-12-2026", "service": "dental"})]),
    ("Past date booking", [("check_appointment_slots", {"date": "2026-12-01", "service": "general"})]),
    ("Unknown service", [("check_appointment_slots", {"date": "2026-12-21", "service": "cardiology"})]),
    ("Empty search query", [("search_documents", {"query": ""})]),
    ("Search limit out of range", [("search_documents", {"query": "appointment", "limit": 50})]),
    ("Negative lead budget", [("score_lead", {"source": "whatsapp", "budget_usd": -100,
                                              "urgency": "today", "has_whatsapp": True})]),
    ("Unknown lead source", [("score_lead", {"source": "tiktok", "budget_usd": 500,
                                             "urgency": "today", "has_whatsapp": True})]),
    ("Chain breaks on 2nd call", [("drug_info", {"name": "metformin"}),
                                  ("check_appointment_slots", {"date": "2026-12-21", "service": "surgery"})]),
    ("Unknown tool name", [("send_whatsapp_message", {"to": "+92-000", "text": "hi"})]),
]


def preview(result) -> str:
    try:
        text = result.content[0].text if result.content else ""
    except Exception:
        text = str(result)
    return text.replace("\n", " ")[:220]


async def main():
    params = StdioServerParameters(command=sys.executable,
                                   args=[str(ROOT / "server" / "server.py")])
    runs = []
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print("Tools exposed by server:", [t.name for t in tools.tools])
            for i, (label, calls) in enumerate(SCENARIOS, 1):
                run = {"id": f"run-{i:03d}", "scenario": label,
                       "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       "tool_calls": [], "status": "success", "failure_reason": None,
                       "cost_usd": 0.0, "est_llm_cost_usd": EST_USD}
                total_ms = 0.0
                for tool, args in calls:
                    t0 = time.perf_counter()
                    try:
                        res = await session.call_tool(tool, args)
                        ms = (time.perf_counter() - t0) * 1000
                        if res.isError:
                            err = preview(res)
                            # strip SDK wrapper noise, keep the server's reason
                            err = err.split("Error executing tool")[-1].strip(" :") if "Error executing tool" in err else err
                            run["tool_calls"].append({"tool": tool, "args": args, "latency_ms": round(ms, 2),
                                                      "status": "failed", "error": err[:300]})
                            run["status"] = "failed"; run["failure_reason"] = err[:300]
                        else:
                            run["tool_calls"].append({"tool": tool, "args": args, "latency_ms": round(ms, 2),
                                                      "status": "success", "result_preview": preview(res)})
                    except Exception as e:  # protocol-level error (e.g. unknown tool)
                        ms = (time.perf_counter() - t0) * 1000
                        run["tool_calls"].append({"tool": tool, "args": args, "latency_ms": round(ms, 2),
                                                  "status": "failed", "error": f"{type(e).__name__}: {e}"[:300]})
                        run["status"] = "failed"; run["failure_reason"] = f"{type(e).__name__}: {e}"[:300]
                    total_ms += run["tool_calls"][-1]["latency_ms"]
                    if run["status"] == "failed":
                        break  # agent stops the chain on failure, like a real run
                run["total_latency_ms"] = round(total_ms, 2)
                runs.append(run)
                print(f"{run['id']} {run['status']:7s} {run['total_latency_ms']:7.2f} ms  {label}")
    failed = [r for r in runs if r["status"] == "failed"]
    lat = [c["latency_ms"] for r in runs for c in r["tool_calls"]]
    summary = {"runs": len(runs), "tool_calls": len(lat), "failed_runs": len(failed),
               "failure_rate_pct": round(100 * len(failed) / len(runs), 1),
               "avg_tool_latency_ms": round(sum(lat) / len(lat), 2),
               "max_tool_latency_ms": max(lat),
               "avg_run_latency_ms": round(sum(r["total_latency_ms"] for r in runs) / len(runs), 2),
               "total_cost_usd": 0.0, "est_llm_cost_total_usd": round(EST_USD * len(runs), 4)}
    out = {"meta": {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "server": "MCP Python SDK (FastMCP), stdio JSON-RPC",
                    "data": "Synthetic / educational only. No real patient, clinic, or lead data.",
                    "cost_note": "Tools run locally: measured tool cost $0. est_llm_cost assumes "
                                 "900 input + 250 output tokens/run at $0.15/$0.60 per 1M tokens "
                                 "(small-model class). Estimate only, not a bill.",
                    "summary": summary},
           "runs": runs}
    (ROOT / "runs.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    asyncio.run(main())
