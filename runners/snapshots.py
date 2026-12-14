"""Read explicitly approved Git objects without checkout, discovery or installation."""

import hashlib
import os
import re
import subprocess
from pathlib import Path

from harness_score.core import digest, parse, require, sha

RELEASES = {"freehand": ("pi-freehand-mode", "0.2.0"), "trimmer": ("pi-session-trimmer", "1.2.1")}
MAX_SIZE = 1_048_576


def git(repo, *args):
    """Read only local Git objects with lazy network fetching and replacement objects disabled."""
    command = ["/usr/bin/git", "--no-replace-objects", "-C", str(repo), "-c", "protocol.allow=never", *args]
    result = subprocess.run(command, capture_output=True, timeout=10, env={
        "PATH": "/usr/bin:/bin", "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0"})
    require(result.returncode == 0, "Cannot read pinned local Git object")
    return result.stdout


def snapshot(kind, directory, version, revision, expected):
    """Check a trusted commit and export only regular TypeScript sources and metadata."""
    repo = Path(directory).resolve(strict=True)
    require(kind in RELEASES and version == RELEASES[kind][1] and
            re.fullmatch("[0-9a-f]{40}", revision), "Unsupported release pin")
    require(Path(git(repo, "rev-parse", "--show-toplevel").decode().strip()).resolve() == repo,
            "Use the exact plugin repository root")
    require(git(repo, "rev-parse", "--verify", revision + "^{commit}").decode().strip() == revision,
            "Commit mismatch")
    tree = git(repo, "ls-tree", "--full-tree", "-rlz", revision, "--", "package.json", "src")
    files = {}
    for item in tree.rstrip(b"\0").split(b"\0"):
        details, path = item.decode().split("\t")
        mode, objtype, oid, size = details.split()
        require(mode == "100644" and objtype == "blob" and re.fullmatch("[0-9a-f]{40}", oid)
                and int(size) <= MAX_SIZE and len(files) < 32 and path not in files
                and (path == "package.json" or re.fullmatch("src/[a-z0-9-]+[.]ts", path)),
                "Unsupported extension source layout")
        blob = git(repo, "cat-file", "blob", oid)
        require(len(blob) == int(size) and hashlib.sha1(b"blob " + size.encode() + b"\0" + blob).hexdigest() == oid,
                "Source object mismatch")
        files[path] = blob
    pkg = parse(files["package.json"].decode())
    require((pkg["name"], pkg["version"]) == RELEASES[kind] and
            pkg["pi"]["extensions"] == ["./src/index.ts"] and "src/index.ts" in files,
            "Plugin identity or entry point changed")
    checksum = digest({name: hashlib.sha256(data).hexdigest() for name, data in files.items()})
    require(sha(expected) == checksum, "Plugin content fingerprint mismatch")
    return {"name": pkg["name"], "revision": revision, "version": version, "sha256": checksum}, files


def stage(root, kind, files):
    """Place the validated release in this one disposable SDK home."""
    base = root / "home" / kind
    for path, data in files.items():
        target = base / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as file:
            file.write(data)
