"""Starting HARP job executions from the pages.

Arguments travel with the execution (Cloud Run job argument overrides), so a
switch chosen on a page cannot be silently ignored - Landing's bug, where its
console's switches went missing on the way to the job.
"""

from __future__ import annotations

import re


class JobError(RuntimeError):
    pass


_SAFE = re.compile(r"^[A-Za-z0-9_.:@/+=,-]*$")


def check_args(args: list) -> list:
    """Every argument a page sends, refused if it carries anything a job
    argument has no business holding (spaces, quotes, shell characters).
    The API takes a list, so nothing is split or re-joined on the way."""
    out = []
    for a in args:
        a = str(a)
        if not _SAFE.match(a) or len(a) > 300:
            raise JobError("not a usable job argument: {!r}".format(a))
        out.append(a)
    return out


class CloudRunJobs:
    def __init__(self, job_name: str):
        if not job_name:
            raise JobError("HARP_JOB is not set, so runs cannot be started")
        self.job = job_name

    def start(self, args: list, who: str = "") -> str:
        """Start an execution. Returns its id (as the job sees it in
        CLOUD_RUN_EXECUTION), or "" if Cloud Run did not say yet."""
        from google.cloud import run_v2                 # type: ignore
        client = run_v2.JobsClient()
        env = [run_v2.EnvVar(name="HARP_WHO", value=who)] if who else []
        request = run_v2.RunJobRequest(
            name=self.job,
            overrides=run_v2.RunJobRequest.Overrides(container_overrides=[
                run_v2.RunJobRequest.Overrides.ContainerOverride(
                    args=check_args(args), env=env)]))
        op = client.run_job(request=request)
        try:
            return str(op.metadata.name).rsplit("/", 1)[-1]
        except Exception:
            return ""


class FakeJobs:
    """For local development and the tests: remembers what it was asked."""

    def __init__(self):
        self.started, self.who = [], []

    def start(self, args: list, who: str = "") -> str:
        self.started.append(check_args(args))
        self.who.append(who)
        return "local-{}".format(len(self.started))
