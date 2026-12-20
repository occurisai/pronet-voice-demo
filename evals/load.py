"""A load test: many callers at once, each making a whole typed call, against a running server.

    python -m evals.load --url http://localhost:8000 --callers 20 --minutes 1
    python -m evals.load --callers 20 --minutes 1               # starts its own server on this computer

Each caller picks a demo customer and one of a few everyday calls (balance, transactions, block and say no, a person),
over and over until the time is up. It reports how long each turn took (median and 95th percentile), how many turns
failed, and how many calls a minute that makes. Typed turns skip speech to text and the voice, so on a real line add
their time on top. With logins set, pass --cookie with a signed-in supervisor cookie.
"""
from __future__ import annotations

import argparse
import asyncio
import random
import statistics
import time

import httpx

from evals.calls import caller, pin_of

CALLS = [
    ["mera balance bata dein", "#pin", "nahi shukriya", "nahi"],
    ["what were my last transactions", "#pin", "no thanks", "no"],
    ["mera card kho gaya hai", "#pin", "nahi rehne dein"],
    ["mujhe kisi insaan se baat karni hai"],
    ["balance aur transactions dono chahiye", "#pin", "no"],
]


async def one_call(client: httpx.AsyncClient, customer: int, steps: list[str], times: list[float], errors: list[str]) -> bool:
    started = time.perf_counter()
    response = await client.post("/calls", json={"caller_number": caller(customer)})
    times.append(time.perf_counter() - started)
    if response.status_code != 201:
        errors.append(f"start {response.status_code}")
        return False
    call = response.json()["call_id"]
    for step in steps:
        started = time.perf_counter()
        if step == "#pin":
            response = await client.post(f"/calls/{call}/keypad", json={"digits": pin_of(customer)})
        else:
            response = await client.post(f"/calls/{call}/turns", json={"text": step})
        times.append(time.perf_counter() - started)
        if response.status_code == 409 and "ended" in response.text:
            break  # the agent ended the call, which is fine
        if response.status_code != 200:
            errors.append(f"turn {response.status_code}")
            return False
    return True


async def caller_loop(url: str, seconds: float, cookie: str | None, times: list[float], errors: list[str], done: list[int]):
    cookies = {"supervisor": cookie} if cookie else None
    async with httpx.AsyncClient(base_url=url, timeout=30, cookies=cookies) as client:
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            # Customers 1 to 9: 10's card is declined, which is a fine call too, but keep PIN lockouts out of the way
            if await one_call(client, random.randint(1, 9), random.choice(CALLS), times, errors):
                done[0] += 1


def report(times: list[float], errors: list[str], calls: int, seconds: float, callers: int) -> dict:
    ordered = sorted(times)
    p95 = ordered[int(len(ordered) * 0.95) - 1] if ordered else 0
    return {"callers": callers, "seconds": round(seconds), "calls": calls, "calls_a_minute": round(calls / seconds * 60, 1),
            "turns": len(times), "failed": len(errors), "median_ms": round(statistics.median(ordered) * 1000) if ordered else 0,
            "p95_ms": round(p95 * 1000), "errors": sorted(set(errors))[:5]}


def run(url: str, callers: int, seconds: float, cookie: str | None = None) -> dict:
    times: list[float] = []
    errors: list[str] = []
    done = [0]

    async def everyone():
        await asyncio.gather(*(caller_loop(url, seconds, cookie, times, errors, done) for _ in range(callers)))
    started = time.monotonic()
    asyncio.run(everyone())
    return report(times, errors, done[0], time.monotonic() - started, callers)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url")
    parser.add_argument("--callers", type=int, default=10)
    parser.add_argument("--minutes", type=float, default=1)
    parser.add_argument("--cookie")
    args = parser.parse_args()
    url = args.url
    if url is None:
        from evals.calls import FreshServer
        url = FreshServer().url  # one demo bank for the whole test, like a real one
    result = run(url, args.callers, args.minutes * 60, args.cookie)
    for key, value in result.items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()
