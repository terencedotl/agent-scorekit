"""Explicit local host integration entry point, separate from scoring and import."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from harness_score.core import Invalid, write
from .contract import bindings, fragments, public_case
from .hosts import run, summarize, verify
from .plugins import ARMS, challenge, probe


def harbor_options(commands):
    """Register Harbor planning, launch and reimport commands.

    Args:
        commands: Subparsers of the runner CLI.
    """
    group = commands.add_parser("harbor", allow_abbrev=False, help="Optional Harbor 0.28.0 backend.")
    modes = group.add_subparsers(dest="operation", required=True)
    select = modes.add_parser("select", allow_abbrev=False, help="Pin one local Docker task, Nop and a candidate.")
    select.add_argument("--task-dir", required=True)
    select.add_argument("--agent", choices=("oracle", "image-agent"), required=True)
    select.add_argument("--model", help="Offline image model identifier.")
    select.add_argument("--build", help="Expected image tool version.")
    select.add_argument("--effort", choices=("low", "medium", "high"))
    select.add_argument("--samples", type=int, default=1)
    select.add_argument("--timeout", type=int, default=60)
    select.add_argument("--out", required=True, help="New TOML selection file.")
    prepare = modes.add_parser("preflight", allow_abbrev=False, help="Plan a comparison without trials.")
    prepare.add_argument("manifest", nargs="?", help="Existing TOML selection. Omit for catalog planning.")
    catalog = prepare.add_argument_group("catalog planning without a manifest")
    catalog.add_argument("--profile", "--goal", action="append",
                         help="Catalog profile. Repeat to combine (default daily).")
    catalog.add_argument("--task", action="append", help="Exact catalog key. Repeat for more tasks.")
    catalog.add_argument("--no-model-judge", dest="profile", action="append_const", const="no_model_judge",
                         help="Restrict the selection to the no_model_judge profile.")
    catalog.add_argument("--no-web-research", dest="profile", action="append_const", const="no_web_research",
                         help="Restrict the selection to the no_web_research profile.")
    catalog.add_argument("--agents", help="TOML with [[agents]] only (default controls: nop and oracle).")
    catalog.add_argument("--samples", type=int, help="Repetitions per task and agent (default 1).")
    prepare.add_argument("--task-dir", help="Required for local tasks. Optional for pinned benchmark metadata.")
    prepare.add_argument("--check-runtime", action="store_true", help="Also parse JobConfig in Seatbelt.")
    prepare.add_argument("--out", required=True)
    launch = modes.add_parser("run", allow_abbrev=False, help="Run a reviewed selection with a backend-specific pin.")
    launch.add_argument("prepared")
    launch.add_argument("--task-dir", help="Original local task directory. Omit for public Git tasks.")
    permission = launch.add_mutually_exclusive_group(required=True)
    permission.add_argument("--execute", metavar="PREFLIGHT_SHA256", help="Approve only the Seatbelt fixture.")
    permission.add_argument("--execute-docker", metavar="PREFLIGHT_SHA256", help="Approve the selected local Docker task.")
    permission.add_argument("--execute-public", metavar="PREFLIGHT_SHA256",
                            help="Fetch the pinned Git tasks and run their native Harbor jobs.")
    launch.add_argument("--out", required=True, help="Fresh directory below .local or out.")
    reimport = modes.add_parser("verify", allow_abbrev=False, help="Reimport sealed originals without Harbor.")
    reimport.add_argument("directory")
    reimport.add_argument("--pin", required=True, metavar="BUNDLE_SHA256")
    reimport.add_argument("--out", help="Optional directory for reproduced scores.")


def harbor_command(args):
    """Dispatch a Harbor operation without loading optional scoring dependencies.

    Args:
        args: Parsed runner arguments.

    Returns:
        The operation's summary for the controller.
    """
    if args.operation == "select":
        from .harbor_docker import select

        return select(args.task_dir, args.out, args.agent, args.model, args.build, args.effort,
                      args.samples, args.timeout)
    if args.operation == "preflight":
        from .harbor_plan import preflight

        return preflight(args.manifest, args.task_dir, args.out, runtime=args.check_runtime,
                         profiles=args.profile, tasks=args.task, agents=args.agents, samples=args.samples)
    from .harbor_job import execute, reimport

    if args.operation == "run":
        if args.execute_public:
            from .harbor_public import execute_public

            return execute_public(args.prepared, args.execute_public, args.out, task_dir=args.task_dir)
        if not args.task_dir:
            raise Invalid("Local approval requires --task-dir")
        return execute(args.prepared, args.task_dir, args.execute or args.execute_docker, args.out,
                       docker=args.execute_docker is not None)
    return reimport(args.directory, args.pin, args.out)


def main(argv=None):
    """Run one controller operation and print its summary.

    Args:
        argv: CLI arguments, defaulting to the process arguments.

    Returns:
        The command exit status.
    """
    parser = argparse.ArgumentParser(description="Local host checks and optional Harbor execution.",
                                     allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    harbor_options(commands)
    for mode, help_text in (("bindings", "Export inert host bindings. No process is started."),
                            ("hosts", "Launch isolated Pi and Codex against the invented route task.")):
        commands.add_parser(mode, help=help_text).add_argument("--out", required=True)
    commands.add_parser("verify", help="Regrade a saved smoke run without launches.").add_argument("directory")
    command = commands.add_parser("pi", allow_abbrev=False, help="Check approved, pinned Pi release snapshots.")
    for kind in ("freehand", "trimmer"):
        command.add_argument("--" + kind, required=kind == "freehand", nargs=4,
                             metavar=("REPO", "VERSION", "COMMIT", "SHA256"))
    command.add_argument("--arm", choices=ARMS, help="Run just one challenge instead of the suite.")
    command.add_argument("--mode", choices=("json", "rpc"))
    command.add_argument("--freehand-mode", metavar="GRANT", help="off, on or feedback:provider/model")
    command.add_argument("--route", choices=("sse", "idle", "unsupported", "chat"))
    command.add_argument("--out", required=True, help="New directory under .local.")
    args = parser.parse_args(argv)
    try:
        if args.command == "harbor":
            result = harbor_command(args)
            print(json.dumps(result, sort_keys=True, indent=2 if "profiles" in result else None))
            return 0 if result.get("complete", True) else 1
        if args.command == "pi":
            if not args.arm and any((args.mode, args.freehand_mode, args.route)):
                parser.error("Use --arm for a single explicit challenge.")
            spec = challenge(args.arm, args.freehand_mode, args.mode or "json",
                             args.route or "sse") if args.arm else None
            data = probe(args.out, args.freehand, args.trimmer, spec)
            print(json.dumps(data, sort_keys=True))
            return 0 if (data["verified"] == data["checks"] and data["strict"] == data["paired_slots"]
                         and data["feedback_checked"] is not False) else 1
        if args.command == "bindings":
            data = bindings()
            write(Path(args.out) / "bindings.json", data)
            for name, settings in fragments().items():
                write(Path(args.out) / name, settings)
        elif args.command == "verify":
            data = verify(args.directory)
        else:
            data = summarize(*run(args.out, public_case()))
        print(json.dumps(data, sort_keys=True))
        if args.command != "bindings" and not all(host["verified"] for host in data["hosts"].values()):
            return 1
        return 0
    except Invalid as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (ValueError, OSError, KeyError, IndexError, TypeError, RecursionError, subprocess.TimeoutExpired):
        print("Check the supported host versions, isolation, new output path or sealed inputs.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
