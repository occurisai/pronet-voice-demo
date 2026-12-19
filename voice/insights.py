"""Numbers for the supervisor page: what happened across many calls, and what that could save."""
from __future__ import annotations

from collections import Counter
from datetime import datetime

from pydantic import BaseModel, Field

from .quality import score

WHY_A_PERSON = {"handoff_person": "Asked for a person", "handoff_care": "Upset caller", "handoff": "Not understood",
                "bank_down": "Bank system down", "block_not_confirmed": "Card block not confirmed",
                "person_joined": "Supervisor took over"}


def summary(trace: list[dict]) -> dict:
    """One row about one call."""
    started, finished = (datetime.fromisoformat(trace[i]["at"]) for i in (0, -1))
    requests: list[str] = []
    for e in trace:
        if e["event"] == "several_requests":
            requests += e["requests"].split(", ")
        elif e["event"] == "understood" and e["intent"] != "unknown" and e["confidence"] >= 0.6:
            requests.append(e["intent"])
    replies = [e for e in trace if e["event"] == "reply"]
    outcome = next((e["outcome"] for e in trace if e["event"] == "call_ended"), "open")
    reason = next((e["template"] for e in reversed(replies) if e["template"] in WHY_A_PERSON), None)
    served = any(e["event"] == "bank" and e.get("result") == "ok" for e in trace)
    with_person = outcome == "handoff" or any(e["event"] in ("taken_over", "queued") for e in trace)
    return {"started": trace[0]["at"], "seconds": round((finished - started).total_seconds()),
            "caller": trace[0].get("caller", ""), "requests": list(dict.fromkeys(requests)), "outcome": outcome,
            "language": next((e["language"] for e in reversed(replies) if "language" in e), "ur"),
            "alone": served and outcome == "completed" and not with_person,
            "why_a_person": WHY_A_PERSON[reason] if with_person and reason else None, **score(trace)}


def analytics(rows: list[dict]) -> dict:
    done = [r for r in rows if r["outcome"] != "open"]
    total = len(done)

    def share(count: int) -> float:
        return round(count / total, 3) if total else 0.0

    return {
        "calls": total,
        "alone": sum(r["alone"] for r in done), "alone_share": share(sum(r["alone"] for r in done)),
        "compliant_share": share(sum(r["compliant"] for r in done)),
        "service": round(sum(r["service"] for r in done) / total) if total else 0,
        "seconds": round(sum(r["seconds"] for r in done) / total) if total else 0,
        "requests": dict(Counter(q for r in done for q in r["requests"]).most_common()),
        "languages": dict(Counter(r["language"] for r in done).most_common()),
        "outcomes": dict(Counter(r["outcome"] for r in done).most_common()),
        "why_a_person": dict(Counter(r["why_a_person"] for r in done if r["why_a_person"]).most_common()),
        "problems": dict(Counter(name for r in done for name in r["failed"]).most_common()),
        "by_day": dict(sorted(Counter(r["started"][:10] for r in done).items())),
    }


class Costs(BaseModel):
    """EVERY DEFAULT IS A GUESS. None of them comes from Pronet, a bank or a price list."""
    calls_per_month: int = Field(100_000, ge=0, le=100_000_000)
    alone_share: float = Field(0.4, ge=0, le=1)  # calls the agent finishes without a person
    person_minutes: float = Field(4, ge=0, le=120)
    person_cost: float = Field(25, ge=0, le=10_000)  # Rs a minute
    agent_minutes: float = Field(2, ge=0, le=120)
    agent_cost: float = Field(5, ge=0, le=10_000)  # Rs a minute, on every call
    fixed_cost: float = Field(1_000_000, ge=0, le=10_000_000_000)  # Rs a month


def savings(c: Costs) -> dict:
    """Rs a month. Calls the agent can't finish cost money twice: its own minutes, then a person's."""
    alone = c.calls_per_month * c.alone_share
    today = c.calls_per_month * c.person_minutes * c.person_cost
    people = (c.calls_per_month - alone) * c.person_minutes * c.person_cost
    agent = c.calls_per_month * c.agent_minutes * c.agent_cost + c.fixed_cost
    per_call = c.person_minutes * c.person_cost
    needed = agent / (c.calls_per_month * per_call) if c.calls_per_month and per_call else None
    return {"today": round(today), "people": round(people), "agent": round(agent), "saved": round(today - people - agent),
            "break_even_share": round(needed, 3) if needed is not None else None}
