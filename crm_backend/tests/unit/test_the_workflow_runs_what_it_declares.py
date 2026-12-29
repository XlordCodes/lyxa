# tests/unit/test_the_workflow_runs_what_it_declares.py
"""
The workflow and its declaration of what each job runs, held together.

The class this covers: **a green badge that proves less than it did last week.**

A CI job reports the steps that ran. It says nothing about the steps that did
not: a check removed in a refactor leaves no trace, an `if:` that quietly stops
matching turns a security step into a skipped line nobody reads, and a job whose
first step fails never reaches the ones behind it. The PDF job here is the
example - its refusal-to-start check sat behind a build step, so for weeks the
badge was red for a reason that had nothing to do with the check it exists for.

Two halves, and this file is the half that runs before a push:

- `crm_backend/ops/ci-steps.json` declares each job's steps, in order;
- every step in the workflow carries the matching `id`, and each job's last step
  runs `ops/ci_steps.py` with the job's own `steps` context, so a difference is a
  failed job rather than a smaller check.

These tests fail the build when the workflow and the declaration drift apart, and
they prove the runtime half can fail by handing it the contexts it will meet in
CI: a missing step, a skipped one, an undeclared one.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"
DECLARATION = BACKEND / "ops" / "ci-steps.json"
SCRIPT = BACKEND / "ops" / "ci_steps.py"


def workflow():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def triggers(doc):
    # `on:` is YAML 1.1's boolean true once parsed, whichever way it was written.
    return doc.get("on") or doc.get(True) or {}


def declared():
    raw = json.loads(DECLARATION.read_text(encoding="utf-8"))
    return {job: steps for job, steps in raw.items() if not job.startswith("_")}


def steps_of(job):
    return workflow()["jobs"][job]["steps"]


def check(job, steps):
    """Run the CI step's own script the way the workflow runs it."""
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "check",
            "--job",
            job,
            "--steps",
            json.dumps(steps),
        ],
        capture_output=True,
        text=True,
    )


def test_every_job_runs_its_declared_steps_in_the_declared_order():
    """
    The ids the job actually carries, against the list it says it carries.

    A step with no id is the last one in each job on purpose - the check itself -
    so it is not part of what is compared.
    """
    for job, expected in declared().items():
        actual = [step.get("id") for step in steps_of(job) if step.get("id")]
        assert actual == expected, (
            f"{job} runs {actual}, and ci-steps.json declares {expected}"
        )


def test_every_job_ends_with_the_check_that_it_did():
    """The comparison has to be the last thing in the job, and it has to always run."""
    for job, expected in declared().items():
        last = steps_of(job)[-1]
        assert last.get("id") is None, f"{job}'s last step is a declared step, not the check"
        assert last.get("if") == "always()", (
            f"{job}'s check must run even when an earlier step failed, or a job that "
            "stopped at step two says nothing about the steps it never reached"
        )
        assert "ci_steps.py check" in last["run"], f"{job}'s last step does not run the check"
        assert f"--job {job}" in last["run"], f"{job}'s check is not pointed at {job}"
        assert "--steps" in last["run"], f"{job}'s check is not given the steps context"


def test_the_workflow_also_runs_on_a_schedule():
    """
    A workflow that only runs on a push stops proving anything when pushes stop.

    Weekly, not daily: this is a heartbeat for the things that rot without a push
    - an image that stops being pullable, a secret that expired - and a daily run
    of a twenty-minute job is noise nobody reads.
    """
    schedules = triggers(workflow()).get("schedule")
    assert schedules, "the workflow has no schedule, so nothing notices when it stops running"
    crons = [entry["cron"] for entry in schedules]
    assert crons, schedules
    for cron in crons:
        fields = cron.split()
        assert len(fields) == 5, f"{cron} is not a five-field cron"
        assert fields[4] != "*", f"{cron} runs every day; a weekly heartbeat is what was asked for"


def test_the_check_passes_when_every_declared_step_ran():
    """The green case: the same script, the same shape of input CI gives it."""
    job = "backend"
    steps = {name: {"outcome": "success"} for name in declared()[job]}

    result = check(job, steps)

    assert result.returncode == 0, result.stderr
    assert f"{len(declared()[job])} declared steps" in result.stdout


def test_the_check_fails_when_a_declared_step_is_missing():
    """A step deleted from the workflow is the case this exists for."""
    job = "pdf"
    steps = {name: {"outcome": "success"} for name in declared()[job]}
    del steps["refuse-rls-bypass"]

    result = check(job, steps)

    assert result.returncode == 1
    assert "refuse-rls-bypass" in result.stderr
    assert "is not in the job" in result.stderr


def test_the_check_fails_when_a_step_was_skipped():
    """
    The quiet one: the step is still there and the job is green.

    An `if:` that stops matching is how a check goes dark without anybody editing
    the step, and a green badge is exactly what it looks like.
    """
    job = "pdf"
    steps = {name: {"outcome": "success"} for name in declared()[job]}
    steps["refuse-rls-bypass"] = {"outcome": "skipped"}

    result = check(job, steps)

    assert result.returncode == 1
    assert "was skipped" in result.stderr


def test_the_check_fails_on_a_step_the_declaration_does_not_have():
    """A step added without saying so is a change to what the job guarantees."""
    job = "frontend"
    steps = {name: {"outcome": "success"} for name in declared()[job]}
    steps["publish"] = {"outcome": "success"}

    result = check(job, steps)

    assert result.returncode == 1
    assert "publish" in result.stderr
    assert "not in the declaration" in result.stderr


def test_a_service_container_is_not_a_step():
    """
    The first real run found this and failed on it, which is why it is a test.

    A job with services has them in its steps context under a hashed id. They are
    the database and the cache, not steps, and treating one as an undeclared step
    turns a green job red for a reason nobody would find by reading the workflow.
    """
    job = "pdf"
    steps = {name: {"outcome": "success"} for name in declared()[job]}
    steps["8e0e589e9c4f4857be331168fecc80ff"] = {"outcome": "success"}

    result = check(job, steps)

    assert result.returncode == 0, result.stderr


def test_the_check_fails_on_a_job_that_is_not_declared():
    """A new job with no declaration is not silently exempt."""
    result = check("nightly", {"checkout": {"outcome": "success"}})

    assert result.returncode == 1
    assert "not a job in ci-steps.json" in result.stderr
