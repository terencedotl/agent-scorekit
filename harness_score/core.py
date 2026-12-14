"""Small, strict JSON and file boundary for offline evaluation."""

import hashlib
import io
import json
import math
import re
import stat
import zipfile
from collections import Counter
from decimal import Decimal
from pathlib import Path


LIMIT = 32 * 1024 * 1024


class Invalid(ValueError):
    """A contract violation safe to report without echoing private inputs."""


def require(condition, message):
    """Raise a validation error when a contract is violated."""
    if not condition:
        raise Invalid(message)


def fields(obj, required, optional=()):
    """Check an exact object schema and return the object."""
    require(type(obj) is dict, "Expected a JSON object")
    missing = set(required) - obj.keys()
    require(not missing, "Missing fields " + ", ".join(sorted(missing)))
    require(not obj.keys() - set(required) - set(optional), "Unexpected field")
    return obj


def array(value, *, empty=False):
    """Validate a JSON array and its required cardinality."""
    require(type(value) is list and (empty or value), "Invalid or empty array")
    return value


def number(value, *, integer=False, low=0, high=10**15, nullable=False):
    """Validate bounded nonnegative numbers without coercing booleans."""
    if nullable and value is None:
        return None
    require(type(value) in ((int,) if integer else (int, float))
            and low <= value <= high and math.isfinite(value), "Invalid numeric value")
    return value


def boolean(value):
    """Accept only a JSON boolean."""
    require(type(value) is bool, "Expected a boolean")
    return value


def tag(value):
    """Validate a short identifier, excluding paths and placeholder values."""
    require(type(value) is str and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+@-]{0,127}", value)
            and value.lower() not in {"unknown", "unspecified", "null", "tbd", "missing"},
            "Invalid or unknown identifier")
    return value


def sha(value):
    """Require a lowercase SHA-256 fingerprint."""
    require(type(value) is str and re.fullmatch("[0-9a-f]{64}", value), "Invalid SHA-256")
    return value


def canonical(value):
    """Encode canonical UTF-8 JSON used for every object fingerprint."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True,
                      allow_nan=False).encode()


def digest(value):
    """Fingerprint an object without relying on input spacing or key order."""
    return hashlib.sha256(canonical(value)).hexdigest()


def unique(pairs):
    """Reject duplicate JSON keys instead of silently replacing a value."""
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate JSON key")
        result[key] = value
    return result


def finite(text):
    """Reject nonfinite literals including overflowing JSON exponents."""
    value = float(text)
    require(math.isfinite(value) and (value != 0 or not Decimal(text)), "Unrepresentable number")
    return value


def parse(raw):
    """Decode one strict UTF-8 JSON value."""
    return json.loads(raw, object_pairs_hook=unique, parse_constant=finite, parse_float=finite)


def read(path):
    """Read a single explicitly selected JSON file."""
    return parse(Path(path).read_text(encoding="utf-8"))


def blob(path):
    """Read a bounded regular task or evidence file without following aliases."""
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= LIMIT,
            "Expected one regular local file")
    return path.read_bytes()


def lines(path):
    """Read explicit JSONL without ignoring malformed or empty records."""
    return [parse(line) for line in Path(path).read_text(encoding="utf-8").splitlines()]


def write(path, value, *, jsonl=False):
    """Create a result or verify a byte-identical rerun, avoiding overwrites."""
    if jsonl:
        content = b"".join(canonical(row) + b"\n" for row in value)
    elif isinstance(value, str):
        content = value.encode()
    else:
        content = (json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True,
                              allow_nan=False) + "\n").encode()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    require(not path.is_symlink(), "Output is a symbolic link")
    try:
        with path.open("xb") as stream:
            stream.write(content)
    except FileExistsError:
        require(path.is_file() and path.read_bytes() == content,
                "Output differs. Select a new output path")


def index(rows, key):
    """Index unique records by an explicit identifier."""
    result = {}
    for row in rows:
        require(type(row) is dict and key in row, "Missing record identifier")
        name = tag(row[key])
        require(name not in result, "Duplicate record identifier")
        result[name] = row
    return result


def archive_members(path, expected, members):
    """Read explicitly named members of a pinned, bounded ZIP without extraction."""
    require(Path(path).stat().st_size <= LIMIT, "Archive exceeds supported size")
    raw = Path(path).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == sha(expected), "Archive digest mismatch")
    data = {}
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names = Counter(archive.namelist())
            for name, key in members.items():
                require(names[key] == 1 and archive.getinfo(key).file_size <= LIMIT,
                        "Missing, repeated or oversized archive member")
                data[name] = archive.read(key)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise ValueError("Unsupported archive") from exc
    return data


def slot_index(rows):
    """Index unique composite identifiers without interpreting them as paths."""
    result = {}
    for row in array(rows):
        require(type(row) is dict and type(row.get("slot_id")) is str
                and row["slot_id"] not in result, "Missing or duplicate external slot")
        result[row["slot_id"]] = row
    return result
