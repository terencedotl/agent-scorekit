"""Restrict the two supported native entry points to a disposable workspace."""

import hashlib
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

from harness_score.core import read, require

SEATBELT = Path("/usr/bin/sandbox-exec")
PI_VERSION = "1.10.0"
CODEX_VERSION = "0.177.3"
PROFILE = """
(version 1)
(deny default)
(allow process-exec (literal (param "BIN")))
(allow file-read* (literal "/") (literal (param "BIN")) (subpath (param "LIB"))
    (subpath (param "ROOT")) (subpath "/usr/lib") (subpath "/usr/share")
    (subpath "/System/Library") (subpath "/Library/Apple") (literal "/dev/null")
    (literal "/dev/random") (literal "/dev/urandom"))
(allow file-map-executable (literal (param "BIN")) (subpath (param "LIB"))
    (subpath "/usr/lib") (subpath "/System/Library"))
(allow file-write* (subpath (param "ROOT")) (literal "/dev/null"))
(allow sysctl-read)
"""
CODEX_PREFS = """
(allow file-read-metadata (literal "/etc") (literal "/private/etc"))
(allow ipc-posix-shm-read-data (ipc-posix-name-prefix "apple.cfprefs."))
(allow mach-lookup (global-name "com.apple.cfprefsd.daemon") (global-name "com.apple.cfprefsd.agent"))
"""
PROBE = """
import os, socket, sys
from pathlib import Path
outside = Path.cwd().parent.parent / 'sealed'
for operation in (outside.read_bytes, lambda: outside.open('ab'), lambda: socket.socket().bind(('127.0.0.1', 0)),
                  lambda: socket.create_connection(('127.0.0.1', int(sys.argv[1])), timeout=1)):
    try:
        operation()
    except PermissionError:
        continue
    raise SystemExit(1)
print('isolated')
"""


def fingerprint(path):
    """Hash a specific installed binary without retaining a local path."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def binary(name):
    """Select a fixed local installation and exclude checkout-controlled executables."""
    found = shutil.which(name)
    require(found is not None, "Required local host is absent")
    path = Path(found).resolve(strict=True)
    require(path.is_file() and not path.is_relative_to(Path.cwd()), "Untrusted executable location")
    return path


def sandbox(root, executable, library, port=None):
    """Create a default-deny profile with no shell, inherited secrets or outside writes."""
    require(sys.platform == "darwin" and SEATBELT.is_file(), "macOS sandbox-exec is required")
    args = [str(SEATBELT), "-D", f"ROOT={root}", "-D", f"BIN={executable}", "-D", f"LIB={library}"]
    profile = PROFILE
    for i, path in enumerate(sorted({q for p in (root, executable, library) for q in p.parents})):
        args.extend(["-D", f"P{i}={path}"])
        profile += f'(allow file-read-metadata (literal (param "P{i}")))\n'
    if port is not None:
        require(type(port) is int and 1024 <= port <= 65535, "Invalid local listener")
        profile += CODEX_PREFS + f'(allow network-outbound (remote tcp4 "localhost:{port}"))\n'
    else:
        profile += "(deny network*)\n"
    home = str(root / "home")
    env = {"HOME": home, "CFFIXED_USER_HOME": home, "CODEX_HOME": home,
           "PI_CODING_AGENT_DIR": home, "PATH": "/usr/bin:/bin", "TMPDIR": str(root / "tmp")}
    return [*args, "-p", profile, str(executable)], {"env": env, "cwd": root / "work"}


def isolated_run(root, executable, library, argv, *, data=b"", timeout=5, port=None):
    """Execute a pinned adapter or a boundary probe with a hard deadline."""
    command, settings = sandbox(root, executable, library, port)
    return subprocess.run([*command, *argv], input=data, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=timeout, **settings)


def check_boundary(root, port=None):
    """Require denied access to a sibling file, binding and an unrelated local listener."""
    guard = root.parent / "sealed"
    guard.write_bytes(os.urandom(16))
    with socket.socket() as blocked:
        blocked.bind(("127.0.0.1", 0))
        blocked.listen(1)
        result = isolated_run(root, Path(sys.executable).resolve(), Path(sys.base_prefix) / "lib",
                              ["-I", "-B", "-S", "-c", PROBE, str(blocked.getsockname()[1])], port=port)
    require(result.returncode == 0 and result.stdout == b"isolated\n", "Isolation probe failed")


def runtime(root, host):
    """Verify exact host and SDK contracts before sending any task bytes."""
    require(host in ("Pi", "Codex"), "No offline adapter for this host")
    pi = host == "Pi"
    exe = binary("node" if pi else "codex")
    lib = Path("/usr/lib")
    if pi:
        install = binary("pi").parents[1] / "install"
        require((install / "current-version").read_text().strip() == PI_VERSION, "Unverified Pi version")
        lib = install / "releases" / PI_VERSION / "node_modules"
        for name in ("pi-coding-agent", "pi-ai"):
            package = lib / "@earendil-works" / name
            metadata = read(package / "package.json")
            require(metadata["name"] == "@earendil-works/" + name and metadata["version"] == PI_VERSION
                    and (package / "dist/index.js").is_file(), "Unsupported managed SDK")
    probe = isolated_run(root, exe, lib, ["--version"])
    version = probe.stdout.decode().strip()
    require(probe.returncode == 0 and (version.startswith("v24.") if pi else
            version == "codex-cli " + CODEX_VERSION), "Unsupported runtime version")
    info = {"binary_sha256": fingerprint(exe), "runtime": version,
            "version": PI_VERSION if pi else CODEX_VERSION}
    if pi:
        info["sdk_entry_sha256"] = fingerprint(lib / "@earendil-works/pi-coding-agent/dist/index.js")
    return exe, lib, info
