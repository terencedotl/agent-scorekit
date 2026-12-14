"""Operator-selected local tasks for an explicit, offline Docker execution gate."""

import json
import re
import stat
import tomllib
from pathlib import Path

from harness_score.core import array, digest, fields, number, require, sha, tag, write

DATASET = "local-harbor@1"
IMAGE_AGENT = "image-agent"
IMAGE_ENTRY = "runners.harbor_runtime:ImageAgent"
OVERLAY_NAME = "offline.json"
OVERLAY = {"services": {"main": {"network_mode": "none", "pull_policy": "never",
                                  "privileged": False, "security_opt": ["no-new-privileges:true"]}}}
SOCKET = Path("/var/run/docker.sock")


def local_image(files):
    """Admit one prebuilt, digest-pinned Linux image without host or task overrides."""
    require({"instruction.md", "task.toml", "tests/test.sh"} <= files.keys()
            and files["instruction.md"].strip(), "A local Harbor task needs an instruction and tests/test.sh")
    require(all(name in ("instruction.md", "task.toml") or name.startswith(("solution/", "tests/"))
                for name in files), "Use a prebuilt image without a Dockerfile, mounts or task Compose files")
    cfg = fields(tomllib.loads(files["task.toml"].decode()), ("schema_version", "environment"),
                 ("metadata", "agent", "verifier", "solution"))
    require(cfg["schema_version"] == "1.4", "Expected a single-step Harbor task schema 1.4")
    for key in ("agent", "verifier"):
        section = fields(cfg.get(key, {}), (), ("timeout_sec",))
        number(section.get("timeout_sec", 1), low=1, high=3600)
    fields(cfg.get("solution", {}), ())
    env = fields(cfg["environment"], ("docker_image",), ("cpus", "memory_mb", "storage_mb", "build_timeout_sec"))
    for key, value in env.items():
        if key != "docker_image":
            number(value, low=0.01)
    image = env["docker_image"]
    require(type(image) is str and re.fullmatch(r"[a-z0-9][a-z0-9./:_-]{0,190}@sha256:[0-9a-f]{64}", image),
            "Pin a local prebuilt image by repository and SHA-256 digest")
    return image


def task_binding(selection, files, manifest):
    """Check an exact local task projection and generate the sole allowed Compose overlay."""
    require(selection["environment"] == "docker" and sha(selection["revision"]) == digest(manifest)
            and "task_toml_sha256" not in selection, "Local task revision or environment changed")
    tasks = array(selection["tasks"])
    require(len(tasks) == 1 and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", tag(tasks[0]))
            and tasks[0] not in ("runners", "trials", "guest"), "Select one safe local task name")
    local_image(files)
    agents = array(selection["agents"])
    require(all(type(a) is dict for a in agents), "Expected agent definitions")
    if any(a.get("name") == "oracle" for a in agents):
        require("solution/solve.sh" in files, "The native Oracle needs a solution script")
    return {"path": tasks[0]}, {"type": "docker", "extra_docker_compose": [OVERLAY_NAME]}


def image_config(agent):
    """Bind the fixed external agent without accepting a module, path or command."""
    model = tag(agent.get("model"))
    args = fields(agent.get("args"), ("effort", "build"))
    require(args["effort"] in ("low", "medium", "high") and tag(args["build"]), "Unsupported offline arguments")
    return {"import_path": IMAGE_ENTRY, "model_name": model, "skip_model_parsing": True, "kwargs": args}


def select(task_dir, output, agent, model, build, effort, samples, timeout):
    """Create a reviewable selection for a local directory with an explicit Nop control."""
    from .harbor_plan import VERSION, hashes, prepare, tree

    files = tree(task_dir)
    name = Path(task_dir).name
    require(agent == IMAGE_AGENT or (model is None and build is None and effort is None),
            "Only image-agent accepts model arguments")
    extra = ""
    if agent == IMAGE_AGENT:
        require(model and build and effort, "Supply image-agent model, build and effort")
        extra = (f'model = "{tag(model)}"\n'
                 f'args = {{ build = "{tag(build)}", effort = "{tag(effort)}" }}\n')
    selection = (f'schema = "harbor-selection/v1"\nharbor = "{VERSION}"\ndataset = "{DATASET}"\n'
                 f'revision = "{digest(hashes(files))}"\ntasks = [{json.dumps(name)}]\n'
                 f'environment = "docker"\nn_samples = {samples}\nmax_retries = 0\ntimeout_sec = {timeout}\n'
                 '\n[[agents]]\nname = "nop"\nversion = "1.0.0"\n'
                 f'\n[[agents]]\nname = "{tag(agent)}"\nversion = "1.0.0"\n{extra}')
    data, _, _, _ = prepare(tomllib.loads(selection), files)
    require(not data["blockers"], "Unsupported Docker selection")
    write(output, selection)
    return {"task": name, "revision": data["selection"]["revision"], "new_launches": 0}


def require_daemon():
    """Require a local Unix socket without starting a daemon or selecting a context."""
    require(SOCKET.exists() and stat.S_ISSOCK(SOCKET.stat().st_mode),
            "No local Docker socket at /var/run/docker.sock. No trial started")
