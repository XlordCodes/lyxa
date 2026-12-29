#!/usr/bin/env python3
# ops/ci_steps.py
"""
What each CI job declares it will run, against what it actually ran.

A green badge says the steps that ran passed. It does not say the steps that
matter ran: a job whose early step fails never reaches the later ones, a step
removed during a refactor leaves nothing behind to notice, and a security check
can go dark for weeks while every run reports success. That is not hypothetical
here - the PDF job's refusal step sat behind a build step that failed first, and
the badge was red for reasons that had nothing to do with it.

So the workflow declares its steps in ci-steps.json, every step carries that id,
and each job ends with this script. It compares the ids the job actually has with
the declaration and fails on any difference:

  - a declared step that is missing from the job (dropped, renamed, or never added)
  - a step whose outcome is "skipped" - `if:` conditions are how a check quietly
    stops running
  - a step the workflow has that the declaration does not (added without saying so)

Used by .github/workflows/ci.yml as the last step of every job, with
`if: always()` so it runs even when an earlier step failed, and by
tests/unit/test_the_workflow_runs_what_it_declares.py, which holds the workflow
and this file together.

  python3 ops/ci_steps.py check --job backend --steps '{"checkout":{"outcome":"success"}}'
  python3 ops/ci_steps.py list
"""

import argparse
import json
import os
import re
import sys

DECLARATION = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ci-steps.json")

#: Service containers show up in a job's steps context under a hashed id of their
#: own - a database, a cache. They are not steps: they are what the job needs to
#: start, and they are success whenever the job started at all. The first run of
#: this check in GitHub found one and failed the PDF job for it, which is the
#: right way to be wrong: the check refused to pass on something it did not
#: understand, and the fix is to say what that thing is.
CONTAINER_ID = re.compile(r"^[0-9a-f]{32}$")


def load(path: str = DECLARATION) -> dict:
    with open(path, encoding="utf-8") as handle:
        declared = json.load(handle)
    return {job: steps for job, steps in declared.items() if not job.startswith("_")}


def check(job: str, steps: dict, declaration: dict) -> list:
    """
    The differences between what this job declared and what it has, as sentences.

    Order is checked too: a step that still exists but has moved behind a
    conditional or below a step that can fail is a different guarantee than the
    one that was declared, and the position is the only thing that says so.
    """
    problems = []
    declared = declaration.get(job)
    if declared is None:
        return [f"{job} is not a job in ci-steps.json, so there is nothing to compare"]

    actual = list(steps)
    for name in declared:
        if name not in steps:
            problems.append(f"{job}: the declared step '{name}' is not in the job")
    for name in actual:
        if CONTAINER_ID.match(name):
            continue
        if name not in declared:
            problems.append(
                f"{job}: the step '{name}' ran but is not in the declaration - add it to ci-steps.json"
            )

    present = [name for name in actual if name in declared]
    if present != [name for name in declared if name in steps]:
        problems.append(
            f"{job}: the steps are out of the declared order: declared "
            f"{[n for n in declared if n in steps]}, ran {present}"
        )

    for name, result in steps.items():
        outcome = (result or {}).get("outcome")
        if name in declared and outcome == "skipped":
            problems.append(
                f"{job}: the step '{name}' was skipped, so the job proved less than it declares"
            )
    return problems


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Compare a CI job's steps with ci-steps.json.")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("check", help="compare one job's steps with the declaration")
    run.add_argument("--job", required=True)
    run.add_argument("--steps", required=True, help="the job's steps context, as JSON")
    run.add_argument("--declaration", default=DECLARATION)

    sub.add_parser("list", help="print the declaration")

    args = parser.parse_args(argv)
    declaration = load(getattr(args, "declaration", DECLARATION))

    if args.command == "list":
        for job, steps in declaration.items():
            print(f"{job}: {', '.join(steps)}")
        return 0

    try:
        steps = json.loads(args.steps or "{}")
    except json.JSONDecodeError as exc:
        print(f"ci-steps: the steps context is not JSON: {exc}", file=sys.stderr)
        return 1

    problems = check(args.job, steps, declaration)
    for name, result in steps.items():
        print(f"  {name}: {(result or {}).get('outcome')}")
    if problems:
        print("", file=sys.stderr)
        for problem in problems:
            print(f"ci-steps: {problem}", file=sys.stderr)
        print(
            "ci-steps: this job did not run what it declares. Fix the step, or change "
            "ci-steps.json in the same commit and say why.",
            file=sys.stderr,
        )
        return 1
    print(f"ci-steps: {args.job} ran all {len(declaration[args.job])} declared steps")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
