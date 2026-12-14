"""Offline, path-limited reads of Harbor trial evidence without importing the runner."""

import re
from datetime import datetime
from pathlib import Path

from .core import array, blob, canonical, digest, fields, index, number, parse, require, sha, tag


def grant_status(config, binding, record, observation, seen):
    """Check a trial-specific FreeHand grant independently of hook and mode observations."""
    plugins = [p for p in config["plugins"] if p["name"].lower() in ("freehand", "pi-freehand-mode")
               and p["state"] != "unloaded"]
    grant = binding.get("freehand_grant")
    if not plugins:
        require(grant is None, "Unexpected FreeHand grant")
        return None
    require(len(plugins) == 1, "Ambiguous FreeHand treatment")
    plugin = plugins[0]
    if grant is not None:
        fields(grant, ("trial_id", "requested", "observed", "evidence_sha256"))
        pin = sha(grant["evidence_sha256"])
        require(grant["trial_id"] == record["id"] and pin not in seen
                and pin not in (binding["config_sha256"], binding["result_sha256"],
                                observation and observation["evidence_sha256"]), "Reused or unbound grant")
        seen.add(pin)
        for value in (grant["requested"], grant["observed"]):
            require(value in (None, "omitted", "off", "on") or
                    (type(value) is str and re.fullmatch(r"feedback:[\w.+-]{1,128}/[\w.+-]{1,128}", value)),
                    "Invalid grant value")
    if config["harness"].lower() != "pi" or plugin["revision"] != "0.2.0":
        return "unsupported_release"
    info = record["agent_info"]
    if (not grant or not observation or info.get("version") != config["revision"]
            or (info.get("model_info") or {}).get("provider") != config["provider"]):
        return "unverified"
    expected = "feedback:" + config["provider"] + "/" + config["model"]
    if plugin["state"] == "disabled":
        expected = "off"
    elif plugin["mode"] == "local-only":
        expected = "on"
    return "matched" if grant["observed"] == grant["requested"] == expected else "mismatch"


def elapsed(record):
    """Measure whole-trial seconds only when both ISO timestamps are available."""
    start, end = record.get("started_at"), record.get("finished_at")
    if start is None or end is None:
        return None
    return number((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds())


def optional(path):
    """Read a fixed optional child without following links or evaluating references."""
    require(not path.is_symlink(), "Linked Harbor evidence")
    if not path.exists():
        return None
    data = parse(blob(path).decode())
    require(type(data) is dict, "Expected a Harbor document")
    return data


def trajectory(trial, record):
    """Bind a supported ATIF root to its agent and session without adding usage twice."""
    require(not (trial / "agent").is_symlink(), "Linked agent directory")
    data = optional(trial / "agent/trajectory.json")
    if data is None:
        return None
    info = record["agent_info"]
    steps = array(data["steps"])
    require(type(data["agent"]) is dict and type(record["config"]["agent"]) is dict
            and data["schema_version"] == "ATIF-v1.8"
            and data["session_id"] == record["trial_name"] + "__agent"
            and data["agent"]["name"] == info["name"] and data["agent"]["version"] == info["version"]
            and data["agent"].get("model_name") == record["config"]["agent"].get("model_name")
            and [number(s["step_id"], integer=True) for s in steps] == list(range(1, len(steps) + 1)),
            "Mismatched ATIF trace")
    return {"sha256": digest(data), "schema": data["schema_version"], "steps": len(steps)}


def reward_evidence(trial, rewards):
    """Compare every available verifier file with the trial's own numeric rewards."""
    folder = trial / "verifier"
    require(not folder.is_symlink(), "Linked verifier directory")
    if rewards is None:
        return "unverified"
    raw = optional(folder / "reward.json")
    if raw is not None:
        for value in raw.values():
            number(value, low=-(10**15))
        require(raw == rewards, "Conflicting Harbor reward JSON")
    text = folder / "reward.txt"
    require(not text.is_symlink(), "Linked verifier reward")
    if text.exists():
        value = number(float(blob(text).decode()), low=-(10**15))
        require({"reward": value} == rewards, "Conflicting Harbor reward text")
        return "matched"
    return "matched" if raw is not None else "absent"


def history(directory, mapping):
    """Read immediate trial folders, excluding job-level files and all paths in data."""
    directory = Path(directory)
    require(directory.is_dir() and not directory.is_symlink(), "Select a Harbor job directory")
    planned = index(array(mapping["entries"]), "trial_name")
    records, diagnostics = [], {}
    for trial in directory.iterdir():
        require(not trial.is_symlink(), "Linked Harbor entry")
        if trial.is_file():
            continue
        require(trial.is_dir() and tag(trial.name) in planned, "Unmapped Harbor trial directory")
        binding = planned[trial.name]
        record = optional(trial / "result.json")
        if record is None:
            require(binding["result_sha256"] is None, "Missing pinned trial result")
            continue
        require(record["trial_name"] == trial.name and record["id"] == binding["trial_id"]
                and type(record["agent_info"]) is dict and type(record["config"]) is dict,
                "Unexpected Harbor directory identity")
        config = optional(trial / "config.json")
        require(config is None or canonical(config) == canonical(record["config"]), "Conflicting Harbor config")
        lock = optional(trial / "lock.json")
        if lock is not None:
            task = lock["task"]
            require(type(task["digest"]) is str and type(lock["agent"]) is dict
                    and type(record["config"]["agent"]) is dict
                    and task["name"] == record["task_name"] and task["digest"].startswith("sha256:")
                    and sha(task["digest"][7:]), "Unexpected task lock")
            for key in ("name", "import_path", "model_name", "kwargs"):
                if key in lock["agent"]:
                    require(canonical(lock["agent"][key]) == canonical(record["config"]["agent"].get(key)),
                            "Conflicting agent lock")
        records.append(record)
        verifier = record["verifier_result"]
        rewards = verifier["rewards"] if verifier is not None else None
        diagnostics[binding["slot"]] = {
            "source": "imported-harbor-directory", "new_launches": 0,
            "attachments": "observed-only", "reward_file": reward_evidence(trial, rewards),
            "task_checksum": record.get("task_checksum"), "agent_version": record["agent_info"].get("version"),
            "lock_sha256": digest(lock) if lock else None, "atif": trajectory(trial, record),
            "elapsed_seconds": elapsed(record),
        }
    return records, diagnostics
