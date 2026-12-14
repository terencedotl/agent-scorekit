"""Generate synthetic file projections for both upstream adapter walkthroughs."""

import argparse
from pathlib import Path

from harness_score.core import digest, write
from harness_score.fixtures import fixture
from harness_score.study import freeze


def runner_files(kind):
    """Map every toy slot to an external trial with deliberately untrusted grades."""
    envelope, receipts, oracle, states, _ = fixture("context", 11)
    plan = envelope["plan"]
    for config in plan["arms"].values():
        config["auxiliary"] = []
    envelope = freeze(plan)
    manifest = {"run_id": "toy", "cells": [{"id": name, "harness": "Pi", "model": "toy"}
                                          for name in plan["arms"]], "trials": []}
    mapping = {"run_id": "toy", "schema": kind + "/v1", "plan_sha256": envelope["sha256"],
               "entries": []}
    results = []
    for slot, receipt in zip(envelope["slots"], receipts, strict=True):
        trial = "run-" + slot["slot"]
        evidence = {k: receipt[k] for k in ("actor", "observation", "critical", "artifact_sha256")}
        binding = {"trial_id": trial, "slot": slot["slot"], "slot_sha256": digest(slot),
                   "evidence": evidence}
        task, arm = slot["external_task"], slot["arm"]
        if kind == "g-harness":
            manifest["trials"].append({"id": trial, "task": task, "cell": arm})
            counts = {"requests": 3, "failed": 1, "input_tokens": 10, "output_tokens": 4,
                      "cached_tokens": 2, "usd": 0.04, "unpriced": 0}
            row = {"trial_id": trial, "cell": arm, "task": task, "harness": "Pi", "model": "toy",
                   "termination": "completed", "grade": "pass", "consent_violation": False,
                   "cap_stop": False, "wall_ms": 1500,
                   "usage": {**counts, "by_model": {"toy": counts}, "usd_reserved": 9.9}}
            binding["cell"] = arm
            binding["sidecars"] = {"source_sha256": digest([trial, "no-sidecars"]), "models": []}
        else:
            row = {"id": trial, "schema_version": 1, "trial_name": trial, "task_name": task,
                   "config": {"agent": {"name": "Pi", "model_name": "toy"}},
                   "agent_info": {"name": "Pi", "version": "fixture-1",
                                  "model_info": {"name": "toy", "provider": "fixture"}},
                   "agent_result": {"n_input_tokens": 100, "n_cache_tokens": 70,
                                    "n_output_tokens": 5, "cost_usd": 0.3},
                   "verifier_result": {"rewards": {"reward": 1}}, "exception_info": None}
            binding.update(trial_name=trial, config_sha256=digest(row["config"]))
        binding["result_sha256"] = digest(row)
        mapping["entries"].append(binding)
        results.append(row)
    if kind == "g-harness":
        mapping["manifest_sha256"] = digest(manifest)
    else:
        manifest = None
    return envelope, mapping, results, manifest, oracle, states


def main():
    """Write only synthetic, explicitly named demonstration files."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("g-harness", "harbor"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    envelope, mapping, results, manifest, oracle, states = runner_files(args.kind)
    out = args.directory
    write(out / "plan.json", envelope)
    write(out / "mapping.json", mapping)
    write(out / "trials.jsonl", results, jsonl=True)
    if manifest:
        write(out / "manifest.json", manifest)
    write(out / "oracle.json", oracle)
    write(out / "artifacts.jsonl", states, jsonl=True)


if __name__ == "__main__":
    main()
