"""Readable deterministic reporting with separate historical and prospective scopes."""

from pathlib import Path

from . import VERSION
from .analysis import analyze
from .core import digest, index, require, sha, write
from .ledger import reconcile
from .review import isolation, snapshot
from .scorecard import render_html, scorecard
from .usage import OPERATING


def fingerprints(envelope, receipts, verdicts, oracle, artifacts):
    """Bind exact evidence objects independently of file names and line order."""
    result = {"plan": envelope["sha256"], "receipts": digest(index(receipts, "slot")),
              "verdicts": digest(index(verdicts, "slot")),
              "oracle": digest(oracle) if oracle is not None else None,
              "artifacts": digest(index(artifacts, "slot")) if artifacts is not None else None}
    return {**result, "audit": digest(result)}


def score(envelope, receipts, verdicts, *, oracle=None, artifacts=None, pin=None, audit_pin=None,
          seal=None, seal_pin=None):
    """Compute a reproducible comparison with explicit limits on evidence trust."""
    rows = reconcile(envelope, receipts, verdicts, oracle=oracle, artifacts=artifacts, pin=pin)
    hashes = fingerprints(envelope, receipts, verdicts, oracle, artifacts)
    require(audit_pin is None or sha(audit_pin) == hashes["audit"], "Audit digest mismatch")
    evidence = isolation(rows, hashes, seal, seal_pin)
    trusted = bool(pin and audit_pin and oracle is not None and evidence["complete"])
    return {"schema": "harness-report/v1", "engine": VERSION, "hashes": hashes,
            "plan_pinned": bool(pin), "audit_pinned": bool(audit_pin),
            "state_rechecked": oracle is not None, "plan": envelope["plan"],
            "isolation": evidence, "attempts": rows, "analysis": analyze(envelope["plan"], rows, trusted=trusted)}


def fmt(value):
    """Format a measured quantity without representing unknowns as zero."""
    if value is None:
        return "—"
    if type(value) is int:
        return str(value)
    return f"{value:.10g}"


def span(ci):
    """Render percentile bounds and count draws with no defined ratio."""
    return f"[{fmt(ci['lower'])}, {fmt(ci['upper'])}] ({ci['undefined']} undefined)"


def table(headings, rows):
    """Render a Markdown table from sanitized labels and numbers."""
    return ["| " + " | ".join(headings) + " |", "|" + "---|" * len(headings),
            *["| " + " | ".join(map(str, row)) + " |" for row in rows], ""]


def pair_table(report):
    """Display matched outcomes, quality differences and separate decision states."""
    rows = []
    for name, paired in report["comparisons"].items():
        counts = paired["counts"]["strict"]
        rows.append([name, *[counts[k] for k in ("both", "A_only", "B_only", "neither", "unknown")],
                     fmt(report["effects"][name]["quality_pp"]),
                     span(report["intervals"]["effects"][name]["quality_pp"]),
                     "yes" if paired["comparable"] else "no", paired["clean_pairs"], paired["decision"]["quality"],
                     paired["decision"]["action"]])
    return table(["B", "Both", "A only", "B only", "Neither", "Unknown", "Δ pp", "Nominal CI",
                  "Matched", "Clean pairs", "Quality gate", "Decision"], rows)


def combination_table(report, policy):
    """Show both orders, the three TF controls and the directional family verdict."""
    block = report["combination"]
    joint = block["joint_tf"]
    rows = []
    for key, check in block["checks"].items():
        nominal = report["intervals"]["combination"][key]
        values = check["quality_and_cost_ratios"]
        counts = check["pairs"]["counts"]["strict"]
        adj = check.get("simultaneous")
        rows.append([check["candidate"], check["reference"],
                     " / ".join(str(counts[k]) for k in ("both", "A_only", "B_only", "neither", "unknown")),
                     fmt(values["quality_pp"]), span(nominal["quality_pp"]),
                     fmt(values[OPERATING]), span(nominal[OPERATING]),
                     fmt(adj["quality_pp"]["lower"]) if adj else "—",
                     fmt(adj[OPERATING]["upper"]) if adj else "—"])
    lines = ["## Both plugins versus separate alternatives", "",
             "A is the reference and B is the pair. Costs are operating USD per strict acceptance, B/A. "
             "Only TF is a possible joint candidate. FT and the direct order effect are descriptive.", ""]
    lines += table(["B", "A", "Both / A only / B only / neither / unknown", "Δ pp", "Nominal CI",
                    "Cost ratio", "Nominal CI", "Joint lower Δ", "Joint upper ratio"], rows)
    margin, saving = policy["margin_pp"], policy["minimum_saving"]
    thresholds = (f"Every lower quality bound must exceed {fmt(-margin)} pp and every upper "
                  f"cost ratio must be below {fmt(1 - saving)}."
                  if margin is not None and saving else "Quality or savings thresholds are unavailable.")
    lines += [f"**Joint TF action · {joint['action']}** for this block only. {thresholds} "
              f"One-sided Bonferroni bounds cover {joint['endpoints']} endpoints. "
              "Missing protocol, power or operating cost evidence prevents adoption.", ""]
    lines += [f"Protocol target `{joint['protocol']}`. The six primary endpoints require three lower "
              "quality bounds above −5 pp and three upper operating cost ratios below 0.90. "
              "A quality interval touching −5 pp is inconclusive. The computed percentile intervals "
              "are diagnostic and lack confirmatory calibration. No general user default follows.", ""]
    for control, verdict in joint["comparators"].items():
        lines.append(f"- Versus {control} · " + (", ".join(verdict["reasons"]) or "pair gates cleared"))
    if joint["reasons"]:
        lines.append("- Joint limits · " + ", ".join(joint["reasons"]))
    return [*lines, ""]


def harbor_table(trials):
    """Keep raw verifier rewards, artifact checks and protected edits visibly distinct."""
    rows = []
    for trial in trials:
        values = trial["reward"] or {}
        raw = ", ".join(f"{name}={fmt(value)}" for name, value in sorted(values.items())) or "—"
        checks = ["—" if trial[key] is None else "yes" if trial[key] else "no"
                  for key in ("functional", "critical", "strict")]
        rows.append([trial["slot"], trial["agent"], trial["status"], raw, *checks,
                     (trial["atif"] or {}).get("schema", "—")])
    return table(["Slot", "Agent", "Status", "Raw reward", "Functional", "Protected violation",
                  "Strict", "ATIF"], rows)


def markdown(result, *, harbor_trials=None, card=None):
    """Describe frozen assignments, costs, intervals, exclusions and decisions.

    Args:
        result: Reconciled report.
        harbor_trials: Optional original trial summaries.
        card: Precomputed scorecard for this report.

    Returns:
        Markdown with the observed scores and independent decision criteria.
    """
    plan, report = result["plan"], result["analysis"]
    policy = plan["policy"]
    primary = policy["primary"]
    scenario = plan["scenario"]
    title = "Synthetic fixture" if plan["synthetic"] else "Offline study"
    integration = scenario["controller"] == "offline-host-v1"
    releases = scenario["controller"] == "offline-pi-release-v1"
    harbor = scenario["controller"] in ("offline-harbor-v1", "harbor-docker-v1")
    if integration:
        title = "Local host integration"
    elif releases:
        title = "Isolated Pi release diagnostic"
    elif harbor:
        title = "Harbor trial evidence"
    lines = [f"# Agent ScoreKit · {title} · {plan['study']} · {plan['block']}", ""]
    if integration:
        lines.extend(["**Synthetic task and scripted providers. No live ranking.** "
                      "Check `launches.jsonl` for actual host starts, native tool events, "
                      "terminal status and local request counts. Regrading creates no launches.", ""])
    elif releases:
        lines.extend(["**Synthetic task and in-memory responses. No live ranking.** "
                      "See `checks.jsonl` for SDK events and evidence at the local serialization boundary. "
                      "Only the matched runs enter the analysis.", ""])
    elif harbor_trials is not None:
        source = "a synthetic task in macOS Seatbelt" if plan["synthetic"] else "a local task in Docker"
        starts = sum(trial["started"] for trial in harbor_trials)
        lines.extend([f"**Harbor 0.28.0 executed {starts} agent trials on {source}. No live ranking.** "
                      "The sealed TrialResult files and verifier rewards describe the original execution. "
                      "Offline re-import starts zero trials. A dash means unavailable.", "",
                      "## Verifier and independent outcome", "",
                      "A raw reward cannot establish strict acceptance. See `trials.jsonl` for the "
                      "lifecycle and trajectory digests.", "", *harbor_table(harbor_trials)])
    elif harbor:
        task = "synthetic task" if plan["synthetic"] else "local task"
        lines.extend([f"**Offline Harbor rescore of a {task}. No new launches or live ranking.** "
                      "Use `runners harbor verify` with the original bundle pin to inspect "
                      "raw verifier rewards and ATIF availability.", ""])
    elif plan["synthetic"]:
        lines.extend(["**Simulated measurements only. No product recommendation.**", ""])
    if plan["track"] == "native":
        lines.extend(["Native product comparison. Model, route and defaults can differ. "
                      "Differences cannot isolate harness or model effects.", ""])
    elif plan["intervention"] == "configured":
        lines.extend(["Controlled configured systems. The versioned host and ordered plugin stack "
                      "may differ. Fixed model and shared controls permit a system comparison only. "
                      "No isolated harness or plugin effect follows.", ""])
    else:
        lines.extend([f"Controlled {plan['intervention']} comparison. "
                      "Only the declared intervention may vary.", ""])
    card = card or scorecard(result)
    lines += ["## Pareto scores", "", "[Interactive report](report.html) · [Scorecard data](scorecard.json)", "",
              "Each score is the percentage of other configurations that do not dominate this one "
              "on the declared axes. All frontier members score 100. Scores are descriptive only. "
              "An incomplete panel has no composite scores.", "",
              f"Costs use `{primary}`. Per pass includes all attempts at the planned weights. "
              "Shared means count each pair where both passed once. Failure totals are unweighted.", ""]
    summary = []
    for name, arm in card["arms"].items():
        cost = arm["costs"][primary]
        matched = cost["shared_passes"]
        summary.append([name, fmt(arm["score"]), fmt(arm["strict_rate"]), fmt(cost["per_pass"]),
                        fmt(cost["by_outcome"]["failed"]), matched["count"] if name != card["base"] else "—",
                        fmt(matched["baseline_mean"]) if name != card["base"] else "—",
                        fmt(matched["candidate_mean"]) if name != card["base"] else "—"])
    lines += table(["Arm", "Score / 100", "Strict rate", "Per pass", "Failed spend",
                    "Shared passes", "Shared mean A", "Shared mean B"], summary)
    cluster_unit = "cluster" if report["clusters"] == 1 else "clusters"
    evidence = result["isolation"]
    counts = evidence["counts"]
    lines += ["## Review isolation", "",
              f"Protocol `{evidence['protocol']}`. Clean verified {counts['clean_verified']}, "
              f"unknown {counts['unknown']}, contaminated {counts['contaminated']}. "
              "Unknown evidence permits only descriptions. Contaminated attempts retain their "
              "original grades and spend, and their pairs cannot enter a clean comparison.", ""]
    if evidence["seal_sha256"]:
        lines += [f"Cutoff {evidence['cutoff_ms']} UTC epoch ms. Seal `{evidence['seal_sha256']}`. "
                  f"Study-only grading USD {fmt(evidence['grading']['usd'])}. "
                  "Use the redacted snapshot for post-cutoff review.", ""]
    lines.extend([f"Control A is **{report['base']}**. {report['clusters']} independent {cluster_unit}, "
                  f"{len(result['attempts'])} scheduled slots. {plan['draws']} stratified cluster draws "
                  f"with seed {plan['seed']}. Nominal coverage {policy['confidence'] * 100:g}%.",
                  "", " · ".join(f"{k} `{v}`" for k, v in sorted(scenario.items())), "",
                  "## Assignment coverage", ""])
    lines += table(["Arm", "Planned", "Strict / known", "Functional / known", "Critical",
                    "Statuses", "Evidence issues"],
                   [[name, arm["planned"], f"{arm['accepted']} / {arm['known_strict']}",
                     f"{arm['functional']} / {arm['known_functional']}", len(arm["critical_slots"]),
                     ", ".join(f"{k} {v}" for k, v in sorted(arm["status"].items())),
                     ", ".join(f"{k} {v}" for k, v in sorted(arm["issues"].items())) or "—"]
                    for name, arm in report["arms"].items()])
    activation = [[arm, plugin, state, count] for arm, data in report["arms"].items()
                  for plugin, states in sorted(data["activation"].items())
                  for state, count in sorted(states.items())]
    if activation:
        lines += ["### Observed activation", "",
                  "Verified idle exposures count. A loaded plugin alone cannot confirm activation. "
                  "Evidence issues above block the affected contrasts.", ""]
        lines += table(["Arm", "Plugin", "Observation", "Slots"], activation)
    lines += ["## Paired strict outcomes", ""] + pair_table(report)
    lines += [f"The loss margin is {fmt(policy['margin_pp'])} points. The primary resource is "
              f"`{primary}` with minimum fractional saving {fmt(policy['minimum_saving'])}. "
              f"Bonferroni correction covers {report['inference']['bonferroni_tests']} endpoints. "
              "A dash indicates unavailable evidence.", ""]
    for name, paired in report["comparisons"].items():
        if not paired["comparable"] and paired["possible_delta_pp"] is not None:
            lo, hi = paired["possible_delta_pp"]
            lines.append(f"- **{name}** · assigning unknown outcomes either value permits Δ from "
                         f"{fmt(lo)} to {fmt(hi)} pp. These fixed-weight bounds have no confidence "
                         "level and cannot support a ranking.")
        adjusted = paired["adjusted_intervals"]
        lost = ", ".join(str(i["pair"]) for i in paired["lost"]) or "none"
        lines += [f"- **{name}** · adjusted quality {span(adjusted['quality_pp'])} pp · "
                  f"adjusted saving {span(adjusted[primary])} · lost passes {lost} · "
                  + (", ".join(paired["decision"]["reasons"]) or "all declared gates cleared")]
    lines += ["", "## Matched effects", "",
              "Effects use all prespecified assignments. Resource differences use the fixed mix. "
              "TF and FT name hook order. For Pi, TF−FT subtracts FreeHand-first from Trimmer-first. "
              "Execution order is recorded separately. A comparison to the baseline alone cannot "
              "clear a combined default against both individual plugins.", ""]
    lines += table(["Effect", "Strict Δ pp", "Nominal CI", "Functional Δ pp",
                    f"Δ {primary} / assignment", f"Δ {primary} / acceptance", "Nominal CI"],
                   [[name, fmt(v["quality_pp"]), span(report["intervals"]["effects"][name]["quality_pp"]),
                     fmt(v["functional_pp"]), fmt(v["assigned:" + primary]), fmt(v[primary]),
                     span(report["intervals"]["effects"][name][primary])]
                    for name, v in sorted(report["effects"].items())])
    if "combination" in report:
        lines += combination_table(report, policy)
    lines += ["## Deployment resources", "",
              "Totals include failures, retries, auxiliary work and attributed shared charges. "
              "C/W uses weighted consumption per strict acceptance. The throughput index uses A = 100. "
              "Catalog estimates, bills, elapsed time and active attention are independent.", ""]
    charges = []
    for name, arm in report["arms"].items():
        for model, roles in sorted(arm["by_model"].items()):
            for role, info in sorted(roles.items()):
                observed = info["measurements"]
                charges.append([name, model, role, info["charges"],
                                f"{arm['complete_rosters']} / {arm['planned']}",
                                *[fmt(observed[k]["observed_subtotal"]) for k in
                                  ("requests", "tokens", "estimate_usd", "billed_usd")]])
    if charges:
        lines += ["### Model charges", "",
                  "Observed subtotals only. Coverage by field is available in the machine report.", ""]
        lines += table(["Arm", "Model", "Role", "Charges", "Complete rosters", "Requests",
                        "Tokens", "Est. USD", "Billed USD"], charges)
    metrics = sorted(report["arms"][report["base"]]["resources"])
    for metric in metrics:
        rows = []
        for name, arm in report["arms"].items():
            raw = arm["resources"][metric]
            baseline = name == report["base"]
            value = arm["point"][metric]
            index_value = (100 if value else None) if baseline else report["ratios"][name]["index:" + metric]
            ci = "—" if baseline else span(report["intervals"]["ratios"][name]["index:" + metric])
            started = arm["planned"] - sum(arm["status"].get(k, 0) for k in ("missing", "unstarted"))
            rows.append([name, f"{raw['known']} / {arm['planned']}", f"{raw['known_started']} / {started}",
                         f"{raw['known_accepted']} / {arm['accepted']}", fmt(raw["observed_subtotal"]),
                         fmt(raw["total"]), fmt(value),
                         fmt(index_value), ci])
        lines += [f"### {metric}", ""] + table(["Arm", "Known / planned", "Known / started",
                                                "Known / accepted", "Known subtotal", "Raw total", "C/W",
                                                "Index", "Nominal index CI"], rows)
    front = report["frontier"]
    stability = front["stability"]
    lines += ["## Observed Pareto frontier", "",
              " · ".join(f"{k} {d}" for k, d in sorted(front["axes"].items())), ""]
    view = front.get("partial", front)
    if not front["complete"]:
        lines += ["Incomplete comparison. No full frontier is displayed.", ""]
        lines.extend(f"- {name} is incomparable and lacks " + ", ".join(metrics) + "."
                     for name, metrics in front["missing"].items())
        lines += ["", "### Partial observed subset", "",
                  "Only fully measured arms are included. This subset cannot establish a ranking "
                  "over the full plan or authorize a decision.", ""]
    lines += ["Undominated within this set · " + (", ".join(view["members"]) or "none") + ".", ""]
    for name, witnesses in view["dominated"].items():
        for w in witnesses:
            lines.append(f"- {w['by']} dominates {name} with strict improvement on "
                         + ", ".join(w["better_on"]) + ".")
    lines.extend(f"- {a} and {b} tie exactly." for a, b in view["ties"])
    if front["complete"]:
        lines.extend(["", f"{stability['valid']} joint draws defined, {stability['undefined']} undefined. "
                      "Frontier frequency measures resampling stability only.", ""])
        lines += table(["Arm", "Frontier appearances"], sorted((stability["appearances"] or {}).items()))
    if front["projections"]:
        lines += ["", "### Two-axis projections", "",
                  "Each projection removes other objectives. No projection fills a missing full-set axis.", ""]
        lines += table(["Axes", "Members", "Incomparable"], [
            [", ".join(p["axes"]), ", ".join(p.get("partial", p)["members"]) or "—",
             ", ".join(sorted(p["missing"])) or "—"] for p in front["projections"]])
    eligible = front["eligible"]
    lines += ["", "### Eligible frontier", "",
              ", ".join(eligible["members"]) if eligible else "No qualified full comparison.", ""]
    lines.extend(f"- {name} excluded · " + ", ".join(reasons)
                 for name, reasons in front["excluded"].items())
    lines += ["", "## Reproduction", "",
              f"Engine {result['engine']}. From the repository root, set `D` to the directory "
              "containing the frozen inputs for this block. For a multi-panel demo, select its "
              "individual panel subdirectory. Use an unused output directory. "
              "The JSON includes the exact plan, attempts, lost pairs, cluster contributions, "
              "leave-one-cluster results, pairwise reversals and every interval.", ""]
    hashes = result["hashes"]
    lines += [f"- {k} `{v}`" for k, v in hashes.items() if v is not None]
    command = ('python3.12 -m agent_scorekit score "$D/plan.json" "$D/receipts.jsonl" '
               '"$D/verdicts.jsonl"')
    if result["state_rechecked"]:
        command += ' --oracle "$D/oracle.json" --artifacts "$D/artifacts.jsonl"'
    if result["plan_pinned"]:
        command += " --pin " + hashes["plan"]
    if result["audit_pinned"]:
        command += " --audit-pin " + hashes["audit"]
    if evidence["seal_sha256"]:
        command += ' --seal "$D/seal.json" --seal-pin ' + evidence["seal_sha256"]
    lines += ["", "```sh", ': "${D:?Set D to the input directory for this block}"',
              command + ' --out "$D/reproduction"', "```", ""]
    return "\n".join(lines)


def historical_markdown(result):
    """Summarize an approved export using only aggregate, non-identifying figures."""
    lines = ["# Offline evidence summary", "", result["scope"], "",
             f"{result['draws']} paired cluster draws with seed {result['seed']}. "
             "Intervals are descriptive. No prespecified non-inferiority margin is available. "
             "Bills and active human seconds are unknown throughout. A dash means unavailable.", "",
             f"## FreeHand · {result['freehand']['slots']} scheduled slots", "",
             "The off arm was unloaded. Estimates are catalog USD. Functional means all tests passed. "
             "The corrected controller is a separate cohort.", ""]
    for panel in result["freehand"]["panels"]:
        lines += [f"### {panel['cohort']} · {panel['model']}", ""]
        report = panel["analysis"]
        if report is None:
            lines += [panel["limitation"] + " " +
                      ", ".join(f"{n} {k}" for k, n in sorted(panel["status"].items())) + ".", ""]
            continue
        lines += [f"{report['clusters']} task clusters. Control A is off.", ""]
        rows = []
        for name, arm in report["arms"].items():
            resources = arm["resources"]
            rows.append([name, arm["planned"], arm["accepted"], arm["functional"],
                         *[fmt(resources[k]["total"]) for k in ("tokens", "estimate_usd", "elapsed_seconds")],
                         fmt(resources["tokens"]["per_acceptance"])])
        lines += table(["Arm", "Slots", "Strict", "Functional", "Tokens", "Est. USD",
                        "Elapsed s", "Tokens / strict"], rows)
        lines += pair_table(report)
        lines += table(["Resource", "Throughput (A = 100)", "Nominal CI"],
                       [[k, fmt(report["ratios"]["on"]["index:" + k]),
                         span(report["intervals"]["ratios"]["on"]["index:" + k])]
                        for k in ("tokens", "estimate_usd", "elapsed_seconds")])
    lines += [f"## Sieve · {result['sieve']['slots']} recorded attempts", "",
              "The final label and procedural success use separate paired outcomes. "
              "An event carries all its length variants. Primary tokens exclude auxiliary work. "
              "Missing usage suppresses totals. No-dispatch auxiliary usage contributes zero.", ""]
    for panel in result["sieve"]["panels"]:
        report = panel["analysis"]
        lines += [f"### {panel['model']} · {report['clusters']} events · {len(panel['lengths'])} lengths", ""]
        rows = []
        for name, arm in report["arms"].items():
            m = arm["resources"]
            rows.append([name, arm["planned"], arm["functional"], arm["accepted"],
                         fmt(m["primary_tokens"]["total"]), m["primary_tokens"]["known"],
                         m["auxiliary_requests"]["total"], fmt(m["auxiliary_tokens"]["total"]),
                         m["auxiliary_tokens"]["known"]])
        lines += table(["Arm", "Slots", "finalCorrect", "success", "Primary tokens", "Known",
                        "Aux. calls", "Aux. tokens", "Known"], rows)
        matched = panel["matched_primary_only"]
        lines += [f"Matched primary-only diagnostic over {matched['pairs']} complete pairs, "
                  f"{fmt(matched['native'])} → {fmt(matched['sieve'])} tokens. "
                  "This excludes auxiliary usage and does not replace all-attempt accounting.", "",
                  "A is native. The paired table uses procedural success.", ""] + pair_table(report)
        lines += [f"Final-label Δ {fmt(report['effects']['sieve']['functional_pp'])} pp "
                  f"{span(report['intervals']['effects']['sieve']['functional_pp'])}.", ""]
    transport = result["trimmer"]
    cache = transport["cache_scenarios"]
    first, second = transport["EXP_009"], transport["EXP_010"]
    lines += ["## Trimmer · transport only", "",
              "Aggregate mock request checks cannot establish model recall, correctness, provider "
              "cache use or billing. No individual attempts were inferred.", "",
              f"EXP_009 covers {first['repeats']} replays per configuration.", ""]
    lines += table(["Arm", "Requests / replay", "Base64 bytes / replay", "JSON bytes / replay",
                    "Hits", "Checks"], first["rows"])
    lines += [f"EXP_010 covers {second['configurations']} configurations and {second['requests']} "
              "requests. Selected paths only.", ""]
    lines += table(["Version", "Path", "Passed", "Tested"],
                   [[r[k] for k in ("version", "path", "passed", "tested")]
                    for r in second["selected_paths_only"]])
    lines += table(["Cache scenario", "Default minus unloaded JSON bytes per replay"],
                   cache["delta_json_bytes"].items())
    lines += [f"Break-even cold share {fmt(cache['break_even_cold_share'])}. "
              f"Illustrative cold share {fmt(cache['cold_share'])} gives a weighted change of "
              f"{fmt(cache['weighted_delta_json_bytes'])} bytes per replay.", "",
              "## Reproduction", "",
              "Set EVIDENCE to the explicitly approved local export. Source references remain inert. "
              "Only the input file digest was checked against the supplied pin.", ""]
    command = ('python3.12 -m harness_score legacy "$EVIDENCE" --sha256 ' + result["input_sha256"]
               + f" --draws {result['draws']} --seed {result['seed']}")
    if cache["cold_share"] is not None:
        command += " --cold-share " + str(cache["cold_share"])
    return "\n".join([*lines, "```sh", command + " --out .local/reproduction", "```", ""])


def save(directory, result, *, harbor_trials=None):
    """Write evidence and derived reports, preserving the sealed JSON contract.

    Args:
        directory: Output directory for byte-identical reruns.
        result: Current or historical report.
        harbor_trials: Optional Harbor evidence for Markdown.
    """
    out = Path(directory)
    historical = result["schema"] == "legacy-report/v1"
    if historical:
        result["engine"] = VERSION
        result["isolation"] = "unknown"
        rows = ({"project": project, "model": panel["model"], "cohort": panel.get("cohort"), **row}
                for project in ("freehand", "sieve") for panel in result[project]["panels"]
                for row in panel["attempts"])
        body = historical_markdown(result) + "\nHistorical review isolation is unknown. Descriptive only.\n"
    else:
        rows = result["attempts"]
        card = scorecard(result)
        body = markdown(result, harbor_trials=harbor_trials, card=card)
    write(out / "report.json", result)
    write(out / "report.md", body)
    write(out / "attempts.jsonl", rows, jsonl=True)
    if not historical and result["isolation"]["seal_sha256"]:
        write(out / "snapshot.json", snapshot(result))
    if not historical:
        write(out / "scorecard.json", card)
        write(out / "report.html", render_html(card))
