"""Run the agent evals. From backend/:

    python -m evals.run               # Langfuse experiment (needs LANGFUSE_* keys)
    python -m evals.run --local       # same cases and scores, nothing sent to Langfuse
    python -m evals.run --case past-date --case ambiguous-city

Costs OpenAI calls only - SerpAPI and Postgres are stubbed (see harness.py).
Exits 1 if fewer than --min-pass of the cases pass every one of their scores.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

from dotenv import load_dotenv

load_dotenv()

DATASET = "flyscout-agent"
_CONCURRENCY = 4


def _item_id(case: dict) -> str:
    return f"{DATASET}-{case['id']}"


async def _run_local(cases: list[dict]) -> dict[str, list]:
    from agents import set_tracing_disabled

    from evals import harness, judge, scorers

    set_tracing_disabled(True)
    harness.install_stubs()
    limit = asyncio.Semaphore(_CONCURRENCY)

    async def one(case):
        async with limit:
            try:
                output = await harness.run_case(case["input"])
                return case["id"], [*scorers.score(output, case["expected"]), *await judge.judge(case["input"], output)]
            except Exception as e:
                return case["id"], [("ran", False, f"{type(e).__name__}: {e}")]

    return dict(await asyncio.gather(*(one(case) for case in cases)))


def _run_langfuse(cases: list[dict], run_name: str | None) -> dict[str, list]:
    from langfuse import Evaluation, get_client

    import agent
    from evals import harness, judge, scorers
    from tracing import flush_tracing, setup_tracing

    setup_tracing()  # before any Agent is built, same as main.py
    harness.install_stubs()

    client = get_client()
    client.create_dataset(name=DATASET, description="FlyScout agent behaviour - mirrored from backend/evals/cases.py")
    for case in cases:
        client.create_dataset_item(
            dataset_name=DATASET,
            id=_item_id(case),
            input=case["input"],
            expected_output=case["expected"],
        )

    dataset = client.get_dataset(DATASET)
    wanted = {_item_id(case) for case in cases}
    dataset.items = [item for item in dataset.items if item.id in wanted]

    async def task(*, item, **_):
        return await harness.run_case(item.input)

    async def evaluate(*, input, output, expected_output, **_):
        scores = [*scorers.score(output, expected_output), *await judge.judge(input, output)]
        return [
            Evaluation(name=name, value=float(passed), comment=comment or None, data_type="BOOLEAN")
            for name, passed, comment in scores
        ]

    result = dataset.run_experiment(
        name="flyscout-agent",
        run_name=run_name,
        task=task,
        evaluators=[evaluate],
        max_concurrency=_CONCURRENCY,
        metadata={"model": agent.MODEL, "judge_model": judge.JUDGE_MODEL},
    )
    flush_tracing()
    if result.dataset_run_url:
        print(f"Langfuse run: {result.dataset_run_url}")
    return {
        r.item.id.removeprefix(f"{DATASET}-"): [(e.name, bool(e.value), e.comment or "") for e in r.evaluations]
        for r in result.item_results
    }


def report(cases: list[dict], results: dict[str, list]) -> float:
    """Prints failures and per-score totals; returns the share of cases that
    passed everything. A case with no scores (it crashed) counts as failed."""
    passed_cases = 0
    totals: dict[str, list[int]] = {}
    for case in cases:
        scores = results.get(case["id"]) or [("ran", False, "no result - see the errors above")]
        for name, passed, _ in scores:
            total = totals.setdefault(name, [0, 0])
            total[0] += passed
            total[1] += 1
        failures = [(name, comment) for name, passed, comment in scores if not passed]
        passed_cases += not failures
        print(f"{'FAIL' if failures else 'pass'}  {case['id']}")
        for name, comment in failures:
            print(f"        {name}: {comment}")

    print()
    for name, (passed, count) in sorted(totals.items()):
        print(f"{name:22} {passed}/{count}")
    rate = passed_cases / len(cases)
    print(f"\n{passed_cases}/{len(cases)} cases passed ({rate:.0%})")
    return rate


def main(argv: list[str] | None = None) -> int:
    from evals.cases import CASES

    parser = argparse.ArgumentParser(description="Run the FlyScout agent evals.")
    parser.add_argument("--local", action="store_true", help="don't send anything to Langfuse")
    parser.add_argument("--case", action="append", choices=[c["id"] for c in CASES], help="run only this case")
    parser.add_argument("--run-name", help="name of the Langfuse run (default: timestamped)")
    parser.add_argument("--min-pass", type=float, default=0.9, help="share of cases that must pass (default 0.9)")
    args = parser.parse_args(argv)

    cases = [c for c in CASES if not args.case or c["id"] in args.case]

    if not os.environ.get("OPENAI_API_KEY"):
        parser.error("OPENAI_API_KEY is not set")
    if not args.local and not (os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")):
        parser.error("LANGFUSE_* keys are not set - add them to .env or pass --local")

    results = asyncio.run(_run_local(cases)) if args.local else _run_langfuse(cases, args.run_name)
    return 0 if report(cases, results) >= args.min_pass else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # replies contain ₹; the Windows console default can't print it
    sys.exit(main())
