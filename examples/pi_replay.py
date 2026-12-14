"""Generate a tiny, fictitious, offline mechanism archive for the replay CLI."""

import argparse
import hashlib
import io
import zipfile
from pathlib import Path

from harness_score.core import canonical, digest, require
from harness_score.replay import ARMS, CHECKS, MEMBERS, REQUEST_FLAGS, TARGET, TRACE, UNMEASURED


def records():
    """Construct two independent observer settings around a toy one-request procedure."""
    data = {name: [] for name in MEMBERS}
    source = {"family": "toy", "procedure": "Return a synthetic marker.", "model": "faux:toy",
              "image_png_sha256": None, "method_sha256": digest("toy-method")}
    data["replay-inputs"].append(source)
    versions = {name: {"name": name, "version": "0.0.1", "revision": digest(name)[:40]}
                for name in TARGET.values()}
    controls = {"harness": "pi", "harness_version": "0.0.1", "model": source["model"],
                "route": "faux+openai-responses-sse", "effort": None, "cache": "simulated-session"}
    for variant, file in TRACE.items():
        observed = variant == "order-trace"
        for i, arm in enumerate(ARMS):
            code = arm if arm != "P" else ""
            hooks = [TARGET[k] for k in code]
            plugins = [versions[k] for k in hooks]
            slot = variant + "/toy/1/" + arm
            tools = ["read"] + (["recall_context_image"] if "T" in arm else [])
            enabled = "F" in arm
            size = (120, 112, 102, 91, 100)[i]
            data["plan"].append({
                "slot_id": slot, "study_id": "toy", "track": "mechanism", "scenario": "toy",
                "block_id": variant + "/toy", "task_id": "toy-case", "cluster_id": "toy-case",
                "variant": variant, "repeat": 1, "pair_id": variant + "/toy/1", "arm": arm,
                "run_order": i + 1, **controls, "plugins": plugins, "input_sha256": digest(source),
                "grader_id": "toy-check", "allocation": "retrospective-scripted",
                "eligible_for_outcome_ranking": False,
                "config": {"tools": tools, "trim_text_results": False if "T" in arm else None,
                           "codex_transport_declaration": None, "handler_observer": observed,
                           "checkpoint_insert": False},
            })
            data["attempts"].append({
                "slot_id": slot, "started": True, "status": "completed", "stop_reason": "script_exhausted",
                "source": f"{file}.jsonl#L{i + 1}",
                "actual": {**controls, "served_model": None, "loaded_plugins": plugins,
                           "effective_context_order": hooks if observed else None,
                           "order_evidence": "extension_event_trace" if observed else "not_measured",
                           "freehand_confirmed": enabled, "docs_shortened": enabled,
                           "feedback_mode": "local-only" if enabled else "absent",
                           "usage_notes_prepared": 0, "usage_note_copies": 0,
                           "image_projection_triggered": False, "text_projection_triggered": False,
                           "checkpoint_observed": False},
                "resources": {"serialized_requests": 1, "network_dispatches": 0, "network_bytes": 0,
                              "json_bytes": size, "mock_fetch_body_bytes": size, "auxiliary_calls": 0,
                              **dict.fromkeys(UNMEASURED)},
            })
            data["checks"].append({
                "slot_id": slot, "grader_id": "toy-check", "grader_scope": "offline scripted request properties",
                "independent_of_agent": True, "mechanism_pass": True, "strict_success": None,
                "quality": None, "critical_failures": [], "expected_image_counts": "0",
                "expected_note_counts": "0", "decision_eligible": False,
                "checks": {**dict.fromkeys(CHECKS, True), "actual_order": True if observed else None},
            })
            data[file].append({
                "family": "toy", "arm": arm, "active": tools, "simCache": [[False, True]],
                "checkpoints": 0, "marked": 0, "confirmed": int(enabled), "mode": int(enabled),
                "meter": 0, "rawNote": False, "rawImg": 0, "rawOld": False, "errors": 0,
                "ctx": code if observed else "", "start": code if observed else "",
                "req": [{**dict.fromkeys(REQUEST_FLAGS, False), "tools": tools, "jsonBytes": size,
                         "bodyBytes": size, "codec": "plain", "short": enabled,
                         "sysBytes": 8, "img": 0, "notes": 0, "noteOn": []}],
            })
    return data


def bundle(data):
    """Serialize an invented ZIP without filesystem metadata or variable timestamps."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in MEMBERS:
            payload = b"".join(canonical(row) + b"\n" for row in data[name])
            archive.writestr(zipfile.ZipInfo("evidence/" + name + ".jsonl"), payload)
    return buffer.getvalue()


def main():
    """Create a public fixture and print its exact byte fingerprint."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    path = parser.parse_args().archive
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = bundle(records())
    require(not path.is_symlink(), "Symbolic link output")
    if path.exists():
        require(path.read_bytes() == raw, "Output differs")
    else:
        with path.open("xb") as stream:
            stream.write(raw)
    print(hashlib.sha256(raw).hexdigest())


if __name__ == "__main__":
    main()
