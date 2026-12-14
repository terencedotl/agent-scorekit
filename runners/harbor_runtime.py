"""Harbor 0.28.0 components staged alone inside the optional macOS sandbox."""

import asyncio
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from importlib.metadata import version
from pathlib import Path
from uuid import UUID

if os.getenv("HARBOR_TELEMETRY") != "off" or os.getenv("PYTHON_DOTENV_DISABLED") != "1":
    raise RuntimeError("Use the isolated Harbor entry point")

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment, ExecResult
from harbor.environments.capabilities import EnvironmentCapabilities
from harbor.models.job.config import JobConfig
from harbor.models.task.task import Task
from harbor.models.trajectories.trajectory import Trajectory
from harbor.models.trial.config import TrialConfig
from harbor.models.trial.result import TrialResult
from harbor.publisher.packager import Packager
from harbor.trial.hooks import TrialEvent
from harbor.trial.trial import Trial

# Only the two scripts audited for this job can reach bash.
SCRIPTS = {
    "/solution/solve.sh": ("5162fd86363db617435d7821ac4103932193ef5bc9fcb31f7d73a73f33e1eb11",
                           "/logs/agent/oracle.txt"),
    "/tests/test.sh": ("712529d6b3f96ee524ee6732749bcda2a5fcab79792dd13f03cf41e345ee1206",
                       "/logs/verifier/test-stdout.txt"),
}
DIRECTORIES = ("/solution", "/tests", "/logs/agent", "/logs/verifier", "/logs/artifacts")
STATE = "state.json"
ROOT = Path("guest").absolute()
WORK = ROOT / "work"
REWARD = "/logs/verifier/reward.json"


def check(ok):
    """Stop on any operation outside the supported offline environment."""
    if not ok:
        raise ValueError("Unsupported local Harbor operation")


def location(path):
    """Map only fixed virtual paths to a disposable environment."""
    path = str(path)
    check(path in DIRECTORIES or path in SCRIPTS or path in (REWARD, "/logs/agent/oracle.txt",
                                                              "/logs/verifier/test-stdout.txt"))
    return ROOT / path[1:]


def now():
    """Report wall time in milliseconds for the independent seal."""
    return time.time_ns() // 1_000_000


class Sandbox(BaseEnvironment):
    """Implement the Harbor shared environment contract for the counter task only."""

    @staticmethod
    def type():
        """Identify this environment separately from Docker."""
        return "counter-seatbelt"

    @property
    def capabilities(self):
        """Advertise only OS-enforced network denial."""
        return EnvironmentCapabilities(disable_internet=True)

    def _validate_definition(self):
        """Require the local no-network task and forbid external mounts."""
        check(self.environment_dir.name == "environment" and self.network_policy.network_mode.value == "no-network")
        self.executions = []

    async def start(self, force_build):
        """Initialize a fresh, unmounted workspace from the staged starter."""
        check(not force_build)
        WORK.mkdir(parents=True)
        for directory in DIRECTORIES:
            location(directory).mkdir(parents=True)
        shutil.copyfile(self.environment_dir / "state.txt", WORK / STATE)
        self.initial = (WORK / STATE).read_text()

    async def stop(self, delete):
        """Leave teardown to the outer temporary-directory owner."""
        check(delete)

    async def upload_file(self, source_path, target_path):
        """Reject single-file uploads, including arbitrary agent scripts."""
        raise ValueError("Individual uploads are disabled")

    async def upload_dir(self, source_dir, target_dir):
        """Accept one pinned tool or a finite set of generated agent logs."""
        target = location(target_dir)
        for path in Path(source_dir).iterdir():
            key = str(target_dir) + "/" + path.name
            check(path.is_file() and not path.is_symlink() and path.stat().st_size <= 65536)
            if key in SCRIPTS:
                check(hashlib.sha256(path.read_bytes()).hexdigest() == SCRIPTS[key][0])
            else:
                check(str(target_dir) == "/logs/agent" and path.name in ("oracle.txt", "trajectory.json"))
            shutil.copyfile(path, target / path.name)

    async def download_file(self, source_path, target_path):
        """Transfer Harbor's own oracle log."""
        check(str(source_path) == "/logs/agent/oracle.txt")
        shutil.copyfile(location(source_path), target_path)

    async def download_dir(self, source_dir, target_dir):
        """Return per-trial logs to Harbor without host mounts."""
        check(str(source_dir) in ("/logs/agent", "/logs/verifier", "/logs/artifacts"))
        shutil.copytree(location(source_dir), target_dir, dirs_exist_ok=True)

    async def exec(self, command, cwd=None, env=None, timeout_sec=None, user=None):
        """Dispatch exact Harbor operations without evaluating incoming command strings."""
        check(cwd is None and not (set(env or {}) - {"DEBIAN_FRONTEND"}))
        if command == "rm -f -- /logs/verifier/reward.txt /logs/verifier/reward.json":
            location(REWARD).unlink(missing_ok=True)
            return ExecResult(return_code=0)
        for path, (expected, log) in SCRIPTS.items():
            if command == f"chmod +x {path}":
                location(path).chmod(0o700)
                return ExecResult(return_code=0)
            if command != f"({path}) > {log} 2>&1":
                continue
            script = location(path).read_bytes()
            check(hashlib.sha256(script).hexdigest() == expected)
            settings = {"PATH": "/nonexistent", "HOME": os.environ["HOME"]}
            if path.startswith("/tests/"):
                settings["VERIFIER_LOGS"] = str(location("/logs/verifier"))
            with location(log).open("xb") as output:
                result = subprocess.run(["/bin/bash", "--noprofile", "--norc", "-s"], input=script,
                                        env=settings, cwd=WORK, timeout=min(5, timeout_sec or 5),
                                        stdout=output, stderr=subprocess.STDOUT)
            self.executions.append({"script_sha256": expected, "exit": result.returncode})
            return ExecResult(return_code=result.returncode)
        raise ValueError("Unsupported environment operation")


class CounterAgent(BaseAgent):
    """Deterministic external edit with a selectable scope violation and an ATIF log."""

    def __init__(self, *, change_label, **kwargs):
        """Bind the only recognized argument to an offline model label."""
        super().__init__(**kwargs)
        check(type(change_label) is bool and self.model_name == "counter-v1" and self.skip_model_parsing)
        self.change_label = change_label

    @staticmethod
    def name():
        """Identify the fixed external agent."""
        return "counter-agent"

    def version(self):
        """Expose the external adapter version to TrialResult."""
        return "1.0.0"

    async def setup(self, environment):
        """Require the restricted task environment without an installer."""
        check(isinstance(environment, Sandbox))

    async def run(self, instruction, environment, context):
        """Edit only the synthetic file and record the two actual ATIF steps."""
        check(instruction.startswith("Add three to the count"))
        state = json.loads((WORK / STATE).read_text())
        state["count"] += 3
        if self.change_label:
            state["label"] = "cedar"
        (WORK / STATE).write_text(json.dumps(state, separators=(",", ":")) + "\n")
        trace = Trajectory(session_id=self.session_id,
                           agent={"name": self.name(), "version": self.version(), "model_name": self.model_name},
                           steps=[{"step_id": 1, "source": "user", "message": instruction},
                                  {"step_id": 2, "source": "agent", "message": "Updated the counter."}])
        (self.logs_dir / "trajectory.json").write_text(trace.model_dump_json(exclude_none=True))


class AgentError(Exception):
    """A completed agent command reported failure inside the approved image."""


class ImageAgent(BaseAgent):
    """Call one preinstalled, operator-approved offline program through Harbor's environment."""

    def __init__(self, *, build, effort, **kwargs):
        """Keep the fixed executable separate from the request data."""
        super().__init__(**kwargs)
        self.build = build
        self.effort = effort

    @staticmethod
    def name():
        """Identify the adapter independently of the program inside the image."""
        return "image-agent"

    def version(self):
        """Expose the adapter version in Harbor's agent metadata."""
        return "1.0.0"

    async def setup(self, environment):
        """Verify the requested tool revision without an installation step."""
        result = await environment.exec("/usr/local/bin/harness-agent --version", timeout_sec=10)
        check(result.return_code == 0 and result.stdout.strip() == self.build)

    async def run(self, instruction, environment, context):
        """Transfer the prompt as JSON data, never as executable shell text."""
        request = {"instruction": instruction, "model": self.model_name, "effort": self.effort,
                   "session_id": self.session_id, "schema": "offline-image-agent/v1"}
        path = Path("agent-input.json")
        path.write_text(json.dumps(request))
        await environment.upload_file(path, "/tmp/harbor-input.json")
        result = await environment.exec("/usr/local/bin/harness-agent < /tmp/harbor-input.json")
        context.metadata = {"build": self.build, "exit": result.return_code, "effort": self.effort}
        if result.return_code:
            raise AgentError("Offline agent returned a nonzero exit status")


def engine(*args):
    """Read specific local Docker metadata during an explicitly approved run."""
    return subprocess.run(["docker", *args], check=True, timeout=10, capture_output=True,
                          text=True).stdout.strip()


def container_check(trial, image_id):
    """Require the pinned, networkless single container with trial-local mounts only."""
    project = "com.docker.compose.project=" + trial.agent_environment.session_id
    ids = engine("ps", "--filter", "label=" + project, "--format", "{{.ID}}").splitlines()
    check(len(ids) == 1)
    spec = json.loads(engine("inspect", "--type", "container", ids[0]))[0]
    check(spec["Image"] == image_id and spec["HostConfig"]["NetworkMode"] == "none"
          and not spec["HostConfig"]["Privileged"])
    for mount in spec["Mounts"]:
        check(mount["Type"] == "bind" and mount["Destination"].startswith("/logs/")
              and Path(mount["Source"]).resolve().is_relative_to(trial.paths.trial_dir.resolve()))
    return {"image_id": image_id, "network": "none", "mounts": len(spec["Mounts"])}


def denied():
    """Prove the actual Harbor process cannot read the guard, bind or connect."""
    guard = Path.cwd().parent.parent / "sealed"
    blocked = []
    with socket.socket() as listener, socket.socket() as client:
        probes = {"outside_read": guard.read_bytes, "outside_write": lambda: guard.open("ab"),
                  "bind": lambda: listener.bind(("127.0.0.1", 0)), "connect": lambda: client.connect(("127.0.0.1", 1))}
        for name, operation in probes.items():
            try:
                operation()
            except PermissionError:
                blocked.append(name)
                continue
            raise RuntimeError("Harbor boundary probe failed")
    return blocked


async def main():
    """Validate a generated job or run exactly one already-bound local trial."""
    request = json.load(sys.stdin)
    docker = request.get("docker") is True
    blocked = None if docker else denied()
    checked = now()
    check(version("harbor") == "0.28.0")
    if "job" in request:
        check(not docker)
        job = JobConfig.model_validate(request["job"])
        for agent in job.agents:
            TrialConfig(task=job.tasks[0], agent=agent, environment=job.environment,
                        verifier=job.verifier, trial_name="validation")
        binding = None
        if request["local"]:
            task = Task(job.tasks[0].path)
            content, _ = Packager.compute_content_hash(task.task_dir)
            binding = {"task_checksum": task.checksum, "task_digest": "sha256:" + content.removeprefix("sha256:")}
        print(json.dumps({"harbor": version("harbor"), "schema_version": job.schema_version,
                          "agents": len(job.agents), "tasks": len(job.tasks), "checked_ms": checked,
                          "binding": binding}))
        return
    config = TrialConfig.model_validate(request["config"])
    custom = "ImageAgent" if docker else "CounterAgent"
    check((config.agent.import_path == "runners.harbor_runtime:" + custom
               or (config.agent.import_path is None and config.agent.name in ("oracle", "nop")))
          and not config.task.is_git_task() and not config.agent.skills and not config.user_agent
          and not config.verifier.disable and config.verifier.import_path is None)
    container = None
    if docker:
        check(os.getenv("DOCKER_HOST") == "unix:///var/run/docker.sock"
              and config.environment.import_path is None and config.environment.type.value == "docker"
              and config.environment.extra_docker_compose == [Path("offline.json")])
        image = Task(config.task.path).config.environment.docker_image
        image_id = engine("image", "inspect", "--format", "{{.Id}}", image)
        check(image_id.startswith("sha256:"))
    else:
        check(config.environment.import_path == "runners.harbor_runtime:Sandbox"
              and config.task.path == Path("counter"))
    trial = await Trial.create(config, trial_id=UUID(request["trial_id"]))
    events = []

    async def record(event):
        """Capture ordered Harbor events and the state before any verifier runs."""
        nonlocal container
        if docker and event.event == TrialEvent.AGENT_START:
            container = container_check(trial, image_id)
            if request["state"]:
                await trial.agent_environment.download_file("/app/state.json", Path("initial.txt"))
        events.append({"event": event.event.value, "ms": now()})
        with Path("events.jsonl").open("a") as output:
            output.write(json.dumps(events[-1]) + "\n")
        if docker and request["state"] and event.event == TrialEvent.AGENT_END:
            await trial.agent_environment.download_file("/app/state.json", Path("final.txt"))
        elif not docker and event.event == TrialEvent.AGENT_END:
            check({p.name for p in WORK.iterdir()} == {STATE})
            Path("final.txt").write_bytes((WORK / STATE).read_bytes())

    for event in TrialEvent:
        trial.add_hook(event, record)
    result = await trial.run()
    check(isinstance(result, TrialResult))
    env = trial.agent_environment
    proof = {"schema": "local-harbor/v1", "version": version("harbor"), "environment": env.type(),
             "checked_ms": checked, "events": events, "scripts": getattr(env, "executions", None),
             "initial": getattr(env, "initial", None), "network": env.network_policy.network_mode.value,
             "container": container, "denied": blocked, "telemetry": os.environ["HARBOR_TELEMETRY"],
             "id": str(result.id), "agent": result.agent_info.model_dump(mode="json")}
    Path("proof.json").write_text(json.dumps(proof))
