"""Run native Git tasks in a fresh Harbor process with a private home."""

import asyncio
import hashlib
import json
import sys
from pathlib import Path


async def run(request, output):
    """Bind the resolved Git trees and record Harbor events before any native retry.

    Args:
        request: Validated job and optional independently pinned task configuration.
        output: Private controller directory outside all task mounts.
    """
    from harbor.job import Job
    from harbor.models.job.config import JobConfig
    from harbor.models.task.task import Task

    config = JobConfig.model_validate(request["job"])
    config.jobs_dir = output / "raw"
    job = await Job.create(config)
    expected = [(task.get_task_id(), agent) for _ in range(config.n_samples)
                for task in config.tasks for agent in config.agents]
    actual = [(trial.task.get_task_id(), trial.agent) for trial in job._trial_configs]
    if expected != actual or len({t.trial_name for t in job._trial_configs}) != len(expected):
        raise ValueError("Unexpected native assignment matrix")
    checksums = {}
    # Harbor 0.28.0 exposes the resolved trees and generated trial names on Job.
    for task in config.tasks:
        identity = task.get_task_id()
        resolved = job._task_download_results[identity]
        if not task.is_git_task() or resolved.resolved_git_commit_id != task.git_commit_id:
            raise ValueError("Git revision mismatch")
        package = Task(resolved.path)
        pin = request.get("task_toml_sha256")
        if pin and hashlib.sha256(package.paths.config_path.read_bytes()).hexdigest() != pin:
            raise ValueError("Publisher configuration mismatch")
        checksums[identity] = package.checksum
    schedule = []
    for trial in job._trial_configs:
        task_id = trial.task.get_task_id()
        schedule.append({"trial": trial.trial_name, "task": task_id.model_dump(mode="json"),
                         "agent": trial.agent.name, "task_checksum": checksums[task_id]})
    (output / "schedule.json").write_text(json.dumps(schedule), encoding="utf-8")

    async def record(event):
        """Retain the actual starts and scrubbed outcomes before Harbor can retry.

        Args:
            event: Native agent-start or trial-end hook event.
        """
        row = {"event": event.event.value, "trial": event.trial_name, "id": str(event.trial_id)}
        if event.event.value == "end":
            source = job.job_dir / event.trial_name / "result.json"
            row["result"] = json.loads(source.read_text(encoding="utf-8"))
        with (output / "events.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, allow_nan=False) + "\n")

    job.on_agent_started(record)
    job.on_trial_ended(record)
    await job.run()


if __name__ == "__main__":
    sys.path.insert(0, sys.argv[1])
    destination = Path(sys.argv[2])
    try:
        asyncio.run(run(json.load(sys.stdin), destination))
    except (Exception, SystemExit) as error:
        (destination / "failure.json").write_text(json.dumps({"error": type(error).__name__}))
        sys.exit(1)
