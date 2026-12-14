"""Local file-only command-line interface."""

import argparse
import json
import sys
from pathlib import Path

from . import VERSION
from .adapters import adapt
from .bridge import bridge
from .core import Invalid, lines, read, require, write
from .fixtures import PANELS, fixture
from .grader import catalog, grade
from .harbor import history
from .ledger import check_receipts, reconcile
from .legacy import DEFAULT_SEED, import_export
from .pilot import pilot
from .report import fingerprints, save, score
from .replay import replay, save_replay
from .reuse import reuse
from .review import review
from .study import DEFAULT_DRAWS, check_tasks, freeze, verify_plan


def parser():
    """Build the Agent ScoreKit CLI.

    Returns:
        An argument parser for explicit local inputs.
    """
    root = argparse.ArgumentParser(prog="agent-scorekit", allow_abbrev=False,
                                   description="Agent ScoreKit · Offline scoring for agent harnesses and plugins.")
    root.add_argument("--version", action="version", version=VERSION)
    commands = root.add_subparsers(dest="command", required=True)
    seal = commands.add_parser("freeze", help="Seal a prospective draft and expand all slots.")
    seal.add_argument("draft")
    seal.add_argument("--out", required=True, help="New plan JSON file.")
    for name, help_text in (
        ("validate", "Validate a plan and optionally reconcile its evidence."),
        ("grade", "Independently check JSON states against a frozen oracle."),
        ("score", "Write an interactive HTML report, Pareto scorecard, Markdown, JSON and JSONL."),
        ("adapt", "Bind existing g-harness or Harbor v1 trial files to planned slots."),
    ):
        sub = commands.add_parser(name, help=help_text)
        if name == "adapt":
            sub.add_argument("kind", choices=("g-harness", "harbor"))
        sub.add_argument("plan")
        sub.add_argument("--pin", help="Independently retained plan SHA-256.")
        if name == "adapt":
            sub.add_argument("mapping")
            sub.add_argument("results", help="Trial JSONL or one Harbor job directory.")
            sub.add_argument("--manifest", help="Required g-harness planned JSON manifest.")
        else:
            sub.add_argument("receipts", nargs="?" if name == "validate" else None)
            if name != "grade":
                sub.add_argument("verdicts", nargs="?" if name == "validate" else None)
            sub.add_argument("--oracle", required=name == "grade")
            sub.add_argument("--artifacts", required=name == "grade")
        if name == "validate":
            sub.add_argument("--tasks", help="Public task catalog JSONL to check against the plan.")
        if name == "score":
            sub.add_argument("--audit-pin", help="Digest of the independently audited evidence set.")
            sub.add_argument("--seal", help="Study cutoff and grading cost document.")
            sub.add_argument("--seal-pin", help="Retained canonical SHA-256 of the study seal.")
        if name != "validate":
            sub.add_argument("--out", required=True, help="New verdict file." if name == "grade"
                             else "Output directory.")
    demo = commands.add_parser("demo", help="Create and score a wholly synthetic fixture.")
    demo.add_argument("directory")
    demo.add_argument("--panel", choices=(*PANELS, "all"), default="pi")
    demo.add_argument("--draws", type=int, default=DEFAULT_DRAWS)
    payback = commands.add_parser("reuse", help="Calculate payback for a measured reuse window.")
    payback.add_argument("window", help="Same-unit reuse JSON file.")
    check = commands.add_parser("review", help="Review a sealed, redacted snapshot without grading or launches.")
    check.add_argument("snapshot")
    check.add_argument("--sha256", required=True, help="SHA-256 of the snapshot bytes.")
    check.add_argument("--events", help="Post-cutoff reviewer charges.")
    check.add_argument("--events-sha256", help="SHA-256 of the reviewer ledger bytes.")
    check.add_argument("--out", required=True)
    for name, description in (("pilot", "Check an inactive schedule with hypothetical grades and grader controls."),
                              ("replay", "Validate a pinned Pi mechanism replay ZIP."),
                              ("bridge", "Validate a pinned preflight and historical calibration ZIP.")):
        archive = commands.add_parser(name, help=description)
        archive.add_argument("archive")
        archive.add_argument("--sha256", required=True, help="Expected SHA-256 of the ZIP bytes.")
        archive.add_argument("--out", required=True, help="Ignored, private output directory.")
        if name == "pilot":
            for option in ("gain", "loss", "cold-loss"):
                archive.add_argument("--" + option, required=True, action="append", metavar="TASK",
                                     help="Assign this hypothetical outcome to a task. Repeat as needed.")
        if name == "bridge":
            archive.add_argument("--study", choices=("design", "freehand-0.2"), default="design",
                                 help="Select a single design. Only the earlier design includes calibration.")
    legacy = commands.add_parser("legacy", help="Describe a pinned historical plugin export.")
    legacy.add_argument("evidence")
    legacy.add_argument("--sha256", required=True, help="Expected SHA-256 of the original bytes.")
    legacy.add_argument("--out", required=True, help="Ignored, private output directory.")
    legacy.add_argument("--draws", type=int, default=DEFAULT_DRAWS)
    legacy.add_argument("--seed", type=int, default=DEFAULT_SEED)
    legacy.add_argument("--cold-share", type=float, help="Illustrative fraction of cold workflows.")
    return root


def run_demo(directory, panel, draws):
    """Persist a rerunnable public fixture and check its serialized evidence.

    Args:
        directory: Local destination for the study files.
        panel: Synthetic comparison to generate.
        draws: Number of joint resamples.

    Returns:
        Fixture receipt with the path to the offline report.
    """
    envelope, receipts, oracle, artifacts, verdicts = fixture(panel, draws)
    out = Path(directory)
    write(out / "reuse.json", {
        "schema": "reuse/v1", "unit": "active_seconds", "source_sha256": envelope["sha256"],
        "build": 15, "upkeep": 5, "idle": None, "idle_included": True,
        "uses": [{"id": f"toy{i}", "independent": True, "quality_preserved": True,
                  "reference": 20, "candidate": 12} for i in range(3)],
    })
    write(out / "draft.json", envelope["plan"])
    write(out / "plan.json", envelope)
    write(out / "receipts.jsonl", receipts, jsonl=True)
    write(out / "oracle.json", oracle)
    write(out / "tasks.jsonl", catalog(oracle), jsonl=True)
    write(out / "artifacts.jsonl", artifacts, jsonl=True)
    write(out / "verdicts.jsonl", verdicts, jsonl=True)
    result = score(read(out / "plan.json"), lines(out / "receipts.jsonl"),
                   lines(out / "verdicts.jsonl"), oracle=read(out / "oracle.json"),
                   artifacts=lines(out / "artifacts.jsonl"))
    save(out, result)
    return {"fixture": panel, "slots": len(receipts), "plan": envelope["sha256"],
            "draws": draws, "report": str(out / "report.html")}


def execute(args):
    """Run one explicit offline operation.

    Args:
        args: Parsed command and local file arguments.

    Returns:
        A machine-readable receipt or list of demo receipts.
    """
    command = args.command
    if command == "demo":
        if args.panel == "all":
            return [run_demo(Path(args.directory) / name, name, args.draws) for name in PANELS]
        return run_demo(args.directory, args.panel, args.draws)
    if command == "reuse":
        return reuse(read(args.window))
    if command == "review":
        return review(args.snapshot, args.sha256, args.out, args.events, args.events_sha256)
    if command == "bridge":
        return bridge(args.archive, args.sha256, args.out, args.study)
    if command == "pilot":
        return pilot(args.archive, args.sha256, args.out, args.gain, args.loss, args.cold_loss)
    if command == "replay":
        result = replay(args.archive, args.sha256)
        save_replay(args.out, result)
        return {k: v for k, v in result.items() if k not in ("attempts", "order_trace_contrasts")}
    if command == "legacy":
        result = import_export(args.evidence, args.sha256, draws=args.draws, seed=args.seed,
                               cold_share=args.cold_share)
        save(args.out, result)
        return {"freehand": result["freehand"]["slots"], "sieve": result["sieve"]["slots"],
                "trimmer": "transport-only", "scope": result["scope"]}
    if command == "freeze":
        envelope = freeze(read(args.draft))
        write(args.out, envelope)
        return {"plan": envelope["sha256"], "slots": len(envelope["slots"])}
    envelope = verify_plan(read(args.plan), args.pin)
    if command == "adapt":
        manifest = read(args.manifest) if args.manifest else None
        mapping = read(args.mapping)
        directory = args.kind == "harbor" and Path(args.results).is_dir()
        records, extra = history(args.results, mapping) if directory else (lines(args.results), {})
        receipts, diagnostics = adapt(args.kind, envelope, mapping, records, manifest)
        for row in diagnostics:
            row.update(extra.get(row["slot"], {}))
        write(Path(args.out) / "receipts.jsonl", receipts, jsonl=True)
        write(Path(args.out) / "diagnostics.jsonl", diagnostics, jsonl=True)
        result = {"adapted": len(receipts), "scheduled": len(envelope["slots"])}
        if directory:
            result.update(source="imported-harbor-directory", new_launches=0)
        return result
    receipts = lines(args.receipts) if args.receipts else []
    oracle = read(args.oracle) if args.oracle else None
    artifacts = lines(args.artifacts) if args.artifacts else None
    if command == "grade":
        check_receipts(envelope, receipts)
        verdicts = grade(envelope, receipts, oracle, artifacts)
        write(args.out, verdicts, jsonl=True)
        return {"independently_checked": len(verdicts), "scheduled": len(envelope["slots"])}
    verdicts = lines(args.verdicts) if args.verdicts else []
    if command == "validate":
        if args.tasks:
            check_tasks(envelope, lines(args.tasks))
        if not args.receipts:
            require(oracle is None and artifacts is None, "Supply receipts for evidence validation")
            return {"plan": envelope["sha256"], "scheduled": len(envelope["slots"])}
        rows = reconcile(envelope, receipts, verdicts, oracle=oracle, artifacts=artifacts, pin=args.pin)
        return {"hashes": fingerprints(envelope, receipts, verdicts, oracle, artifacts),
                "scheduled": len(rows), "receipts": len(receipts), "verdicts": len(verdicts),
                "slots_with_issues": sum(bool(r["issues"]) for r in rows)}
    result = score(envelope, receipts, verdicts, oracle=oracle, artifacts=artifacts,
                   pin=args.pin, audit_pin=args.audit_pin,
                   seal=read(args.seal) if args.seal else None, seal_pin=args.seal_pin)
    save(args.out, result)
    return {"hashes": result["hashes"], "scheduled": len(result["attempts"]),
            "report": str(Path(args.out) / "report.html"),
            "actions": {n: v["decision"]["action"] for n, v in result["analysis"]["comparisons"].items()}}


def main(argv=None):
    """Return a nonzero status on malformed, unsupported or unreadable inputs."""
    args = parser().parse_args(argv)
    try:
        result = execute(args)
        print(json.dumps(result, sort_keys=True, allow_nan=False))
        if args.command == "pilot" and result["matched"] != result["checks"]:
            return 1
        return 0
    except Invalid as exc:
        print(f"Rejected input. {exc}", file=sys.stderr)
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError):
        print("Invalid or unreadable file. Check the documented schema and output path.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
