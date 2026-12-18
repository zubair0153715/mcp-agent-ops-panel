"""Tool logic for the MCP server. Pure functions, no MCP imports, easy to test.

All data is synthetic / educational. No real patient, clinic, or lead data.
"""
import hashlib
import json
import re
from datetime import date
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
REFERENCE_TODAY = date(2026, 12, 18)  # demo clock; synthetic calendar starts here
SERVICES = {"dental": 45, "derma": 30, "physio": 60, "general": 20}  # minutes


def _load(name):
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


DRUGS = {d["name"]: d for d in _load("drugs.json")["drugs"]}
DOCS = _load("docs.json")["documents"]


def drug_info(name: str) -> dict:
    """Look up a drug in the small local educational dataset."""
    key = (name or "").strip().lower()
    if not key:
        raise ValueError("drug name is empty")
    if key not in DRUGS:
        raise ValueError(
            f"drug '{name}' not in local dataset ({len(DRUGS)} drugs). "
            f"Known: {', '.join(sorted(DRUGS))}"
        )
    d = DRUGS[key]
    return {**d, "disclaimer": "Educational demo data only. Not medical advice."}


def check_appointment_slots(date_str: str, service: str = "general") -> dict:
    """Check free slots on a synthetic clinic calendar for one date + service."""
    svc = (service or "").strip().lower()
    if svc not in SERVICES:
        raise ValueError(f"unknown service '{service}'. Use one of: {', '.join(SERVICES)}")
    try:
        day = date.fromisoformat((date_str or "").strip())
    except ValueError:
        raise ValueError(f"invalid date '{date_str}'. Use YYYY-MM-DD, e.g. 2026-12-21")
    if day < REFERENCE_TODAY:
        raise ValueError(f"date {day} is in the past (demo today is {REFERENCE_TODAY})")
    if day.weekday() == 6:  # Sunday closed in this synthetic clinic
        return {"date": str(day), "service": svc, "open": False,
                "note": "Clinic closed on Sundays (synthetic calendar)", "free_slots": []}
    # Deterministic synthetic bookings: same date+service -> same calendar.
    slots, free = [], []
    for hour in range(9, 17):
        for minute in (0, 30):
            t = f"{hour:02d}:{minute:02d}"
            h = int(hashlib.md5(f"{day}|{svc}|{t}".encode()).hexdigest(), 16)
            booked = h % 3 == 0  # ~1/3 booked
            slots.append({"time": t, "status": "booked" if booked else "free"})
            if not booked:
                free.append(t)
    return {"date": str(day), "service": svc, "open": True,
            "slot_minutes": SERVICES[svc], "total_slots": len(slots),
            "free_count": len(free), "free_slots": free,
            "note": "Synthetic calendar. No real clinic data."}


def search_documents(query: str, limit: int = 3) -> dict:
    """Keyword search over the synthetic sample documents, with citations."""
    q = (query or "").strip().lower()
    if not q:
        raise ValueError("query is empty")
    if limit < 1 or limit > 8:
        raise ValueError("limit must be between 1 and 8")
    terms = [t for t in re.findall(r"[a-z0-9]+", q) if len(t) > 2]
    if not terms:
        raise ValueError("query has no searchable terms (min 3 letters each)")
    scored = []
    for doc in DOCS:
        text = (doc["title"] + " " + doc["body"]).lower()
        score = sum(text.count(t) for t in terms)
        if score:
            # snippet around first matching term
            pos = min(text.find(t) for t in terms if t in text)
            start = max(0, pos - 60)
            snippet = ("..." if start else "") + doc["body"][max(0, start - len(doc["title"]) - 1):][:180].strip() + "..."
            scored.append({"doc_id": doc["id"], "title": doc["title"],
                           "score": score, "snippet": snippet,
                           "citation": f"[{doc['id']}] {doc['title']}"})
    scored.sort(key=lambda r: -r["score"])
    return {"query": query, "results": scored[:limit], "total_matches": len(scored),
            "note": "Synthetic sample documents."}


def score_lead(source: str, budget_usd: float, urgency: str,
               has_whatsapp: bool, clinic_size: int = 1) -> dict:
    """Score a synthetic sales lead 0-100 with plain reasons. Rules, not ML."""
    src = (source or "").strip().lower()
    urg = (urgency or "").strip().lower()
    if src not in {"whatsapp", "website_form", "instagram", "referral", "walk_in"}:
        raise ValueError(f"unknown source '{source}'. Use: whatsapp, website_form, instagram, referral, walk_in")
    if urg not in {"today", "this_week", "this_month", "just_looking"}:
        raise ValueError(f"unknown urgency '{urgency}'. Use: today, this_week, this_month, just_looking")
    if budget_usd is None or budget_usd < 0:
        raise ValueError("budget_usd must be 0 or more")
    if clinic_size < 1:
        raise ValueError("clinic_size must be at least 1")
    score, reasons = 0, []
    budget_pts = 35 if budget_usd >= 900 else 25 if budget_usd >= 500 else 12 if budget_usd >= 200 else 4 if budget_usd > 0 else 0
    score += budget_pts; reasons.append(f"budget ${budget_usd:g} -> +{budget_pts}")
    urg_pts = {"today": 30, "this_week": 22, "this_month": 12, "just_looking": 3}[urg]
    score += urg_pts; reasons.append(f"urgency {urg} -> +{urg_pts}")
    if has_whatsapp:
        score += 15; reasons.append("WhatsApp number shared -> +15")
    src_pts = {"referral": 12, "whatsapp": 10, "website_form": 8, "walk_in": 6, "instagram": 4}[src]
    score += src_pts; reasons.append(f"source {src} -> +{src_pts}")
    size_pts = 8 if clinic_size >= 5 else 5 if clinic_size >= 3 else 2
    score += size_pts; reasons.append(f"clinic size {clinic_size} -> +{size_pts}")
    score = min(score, 100)
    tier = "hot" if score >= 70 else "warm" if score >= 45 else "cold"
    action = {"hot": "Human follow-up today", "warm": "Reply within 24h + booking link",
              "cold": "Weekly nurture sequence, opt-out always"}[tier]
    return {"score": score, "tier": tier, "reasons": reasons, "next_action": action,
            "note": "Rule-based score on synthetic lead fields. No real lead data."}
