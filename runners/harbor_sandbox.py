"""Launch the pinned optional Harbor package with explicit import paths and no network."""

import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from harness_score.core import canonical, digest, parse, require
from .harbor_docker import OVERLAY, OVERLAY_NAME, SOCKET, require_daemon
from .isolation import fingerprint, sandbox

RUNTIME = Path(__file__).with_name("harbor_runtime.py")
HARBOR_TREE = "d730e0b26129d95b2c8ef0bc4ceea2de1481ccf2fc42eebdf4562bacf3521847"
BOOT = """
import sys
sys.path[:0] = [sys.argv[1], sys.argv[2]]
from runners.harbor_runtime import main
import asyncio
asyncio.run(main())
"""


def stage(work, task, files):
    """Write the captured bytes once, without preserving host permissions or source paths."""
    for name, content in files.items():
        destination = work / task / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        if name.endswith(".sh"):
            destination.chmod(0o755)
    (work / task / "environment").mkdir(exist_ok=True)


def verified_site():
    """Verify the installed wheel before loading the optional backend.

    Returns:
        Absolute path to the isolated Harbor site packages.
    """
    require(sys.version_info[:2] == (3, 12), "Use CPython 3.12 for the optional Harbor adapter")
    site = Path(".venv/lib/python3.12/site-packages").resolve()
    require((site / "harbor-0.28.0.dist-info/METADATA").is_file(),
            "Harbor 0.28.0 is required in the local .venv")
    package = site / "harbor"
    actual = {p.relative_to(package).as_posix(): fingerprint(p) for p in package.rglob("*")
              if p.is_file() and "__pycache__" not in p.parts}
    require(digest(actual) == HARBOR_TREE, "Harbor differs from the verified release wheel")
    return site


def invoke(root, request, *, timeout=45, docker=False, code_pin=None):
    """Pass the bound adapter and staged task to the isolated Harbor runtime.

    Args:
        root: Private work directory.
        request: Native validation or trial request.
        timeout: Local adapter deadline.
        docker: Whether to expose the local Docker socket.
        code_pin: Expected local adapter hash for execution.

    Returns:
        Completed subprocess with captured output.
    """
    site = verified_site()
    work = root / "work"
    for item in (work / "runners", root / "home", root / "tmp"):
        item.mkdir(parents=True)
    (root.parent / "sealed").write_bytes(os.urandom(16))
    (work / "runners/__init__.py").touch()
    code = RUNTIME.read_bytes()
    require("job" in request or hashlib.sha256(code).hexdigest() == code_pin, "Adapter changed after approval")
    (work / "runners/harbor_runtime.py").write_bytes(code)
    (work / OVERLAY_NAME).write_bytes(canonical(OVERLAY))
    if docker:
        require_daemon()
        require(request.get("docker") is True and "job" not in request, "Missing Docker launch gate")
        home = str(root / "home")
        cmd = [str(Path(sys.executable).resolve())]
        settings = {"cwd": work, "env": {"HOME": home, "CFFIXED_USER_HOME": home, "TMPDIR": str(root / "tmp"),
                    "DOCKER_CONFIG": home, "DOCKER_HOST": f"unix://{SOCKET}", "COMPOSE_DISABLE_ENV_FILE": "1",
                    "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin", "COMPOSE_ANSI": "never"}}
    else:
        cmd, settings = sandbox(root, Path(sys.executable).resolve(), Path(sys.base_prefix) / "lib")
        cmd[1:1] = ["-D", f"SITE={site}"]
        cmd[-2] += '(allow file-read* file-map-executable (subpath (param "SITE")))\n'
        if "job" not in request:
            cmd[-2] += """
(allow file-read* file-map-executable (literal "/bin/bash"))
(allow process-fork)
(allow process-exec (literal "/bin/bash"))
"""
    settings["env"].update(HARBOR_TELEMETRY="off", PYTHON_DOTENV_DISABLED="1",
                           LITELLM_LOCAL_MODEL_COST_MAP="True", HF_HUB_OFFLINE="1",
                           DO_NOT_TRACK="1", OTEL_SDK_DISABLED="true", LANGSMITH_TRACING="false")
    return subprocess.run([*cmd, "-I", "-B", "-S", "-c", BOOT, str(work), str(site)],
                          input=canonical(request), capture_output=True, timeout=timeout, **settings)


def validate(job, files=None):
    """Check real Harbor models and local task digests without starting agents or Docker."""
    scratch = Path(".local")
    require(not scratch.is_symlink(), "Select a private project-local workspace")
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as parent:
        root = Path(parent).resolve() / "check"
        if files:
            stage(root / "work", job["tasks"][0]["path"], files)
        result = invoke(root, {"job": job, "local": bool(files)})
    require(result.returncode == 0, "Harbor did not validate the job under isolation")
    data = parse(result.stdout.decode())
    require(data["schema_version"] == 2 and data["harbor"] == "0.28.0"
            and data["agents"] == len(job["agents"]) and data["tasks"] == len(job["tasks"]),
            "Unexpected Harbor job validation")
    return data.get("binding")
