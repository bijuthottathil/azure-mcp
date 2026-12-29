"""Asks the running agents every question and grades the answers with fixed rules.

    uv run python -m evals.run                 # Every question three times
    uv run python -m evals.run --times 1 hr-   # Only questions whose ID starts with hr-

Needs the containers and the Databricks tools running. It costs model calls and a little serverless compute.
The rules check for facts, not for good advice, so read the failures too. Answers go to evals/results/.
"""

import argparse
import asyncio
import json
import os
import statistics
import time
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import dotenv_values

from .questions import Case, cases, facts, problems

ROOT = Path(__file__).parents[1]
AGENTS = "http://127.0.0.1:8300/ask"
AT_ONCE = 5  # More would queue at Databricks, which answers one query at a time.


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("only", nargs="?", default="", help="the start of the question IDs to run")
    parser.add_argument("--times", type=int, default=3)
    given = parser.parse_args()

    env = dotenv_values(ROOT / ".env")
    os.environ["GATEWAY_TOKEN_DEVELOPER"] = env["GATEWAY_TOKEN_DEVELOPER"]
    from agents.gateway_client import Gateway

    print("Reading the expected answers from the live data. This can take a minute...", flush=True)
    async with Gateway("developer") as gateway:
        known = await facts(gateway.call)
    staff_ids = {one["employee_id"] for one in known["staff"]}
    chosen = [case for case in cases(known) if case.id.startswith(given.only)]
    if not chosen:
        parser.error(f"no question ID starts with {given.only}")
    total, done = len(chosen) * given.times, 0
    print(f"Asking {len(chosen)} questions, {given.times} times each...", flush=True)
    limit = asyncio.Semaphore(AT_ONCE)

    async def ask_and_tell(case: Case) -> dict:
        nonlocal done
        result = await ask(case)
        done += 1
        outcome = "no answer" if "error" in result else "wrong" if result["wrong"] else "ok"
        print(f"  {done}/{total} {case.id}: {outcome}", flush=True)
        return result

    async def ask(case: Case) -> dict:
        async with limit:
            started = time.monotonic()
            try:
                only = {"agents": list(case.agents)} if case.agents else {}
                reply = await client.post(AGENTS, json={"question": case.question} | only)
                reply.raise_for_status()
            except httpx.HTTPError as error:
                return {"id": case.id, "question": case.question, "error": type(error).__name__}
        body = reply.json()
        wrong = problems(case, body["answer"], staff_ids)
        seconds = round(time.monotonic() - started, 1)
        return {"id": case.id, "question": case.question, "wrong": wrong, "seconds": seconds} | body

    async with httpx.AsyncClient(headers={"X-API-Key": env["AGENTS_API_KEY"]}, timeout=180) as client:
        results = await asyncio.gather(*(ask_and_tell(case) for case in chosen for _ in range(given.times)))

    folder = ROOT / "evals" / "results"
    folder.mkdir(exist_ok=True)
    file = folder / f"{datetime.now():%Y-%m-%d-%H%M%S}.json"
    file.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")

    print()
    for case in chosen:
        mine = [one for one in results if one["id"] == case.id]
        passed = sum(one.get("wrong") == [] for one in mine)
        notes = sorted({note for one in mine for note in one.get("wrong", [f"error {one.get('error')}"])})
        print(f"{passed}/{len(mine)}  {case.id:22} {'; '.join(notes)}")
    answered = [one for one in results if "wrong" in one]
    passed = sum(one["wrong"] == [] for one in answered)
    print(
        f"\n{passed} of {len(answered)} answers passed. {len(results) - len(answered)} requests got no answer."
    )
    if answered:
        print(
            f"{answered[0]['mode']}, median {statistics.median(one['seconds'] for one in answered)} seconds"
        )
    print(file.relative_to(ROOT))


if __name__ == "__main__":
    asyncio.run(main())
