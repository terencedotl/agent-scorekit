---
name: agent-scorekit
description: Plan new benchmark comparisons by goal with the Harbor task catalog. Use for automatic task selection, isolated trial preflight, receipt translation, paired offline scoring and sealed review.
---

# Agent ScoreKit

Work at the repository root with CPython 3.12. Keep this Skill and every reviewer document outside measured sessions, discovery roots and readable mounts. Never install it in a target. [File contract](../../docs/files.md) · [Decision rules](../../docs/design.md) · [Receipt adapters](../../docs/adapters.md) · [Host checks](../../docs/launch.md) · [Harbor](../../docs/harbor.md)

## Start a new benchmark comparison

For a fresh public comparison, run `.venv/bin/python -m runners harbor preflight --out out/comparison` from the checkout with PyYAML installed. Use a fresh path. The planner reads the packaged catalog automatically. Preserve named tasks, supplied TOML selections, direct launches and frozen studies. Skip selection entirely for replay, import and scoring.

Choose [profiles](../../docs/harbor.md#plan-a-fresh-comparison) from the request before calling preflight. Use `daily` (12) for a general comparison. Add `--profile development` for coding or `--profile research` for synthesis and data analysis. For vendor or protocol evidence use `product_research`, for existing-code investigation use `code_investigation`, for simulated-user handoffs use `interactive_development`, for regression tests use `test_writing` and for papers use `paper_work`. Repeat `--profile` to combine goals or use `--task` for specific keys. Never expand a dataset or silently replace an unsupported goal.

Apply `--no-model-judge` or `--no-web-research` as constraints. Research without a judge uses `--profile research --no-model-judge` (3). Keep DeepSynth deterministic. No judge does not guarantee free services. Use `--agents` and `--samples` for requested arms and repetitions. Label default Nop and Oracle as illustrative controls only.

Before execution, show exact keys, exclusions, unique tasks × arms × repetitions, service and capacity blockers, potential fees and native scoring. Keep unknown costs and missing rewards unknown. Retain the preflight pin. Preserve blocked positions and retries on their original assignments. Public plans have zero launches and grant no spending authority. Keep all planning materials, credentials and grading details out of solver contexts. Preserve publisher instructions, tools, simulated messages and limits.

For an explicitly authorized public Docker job with no blockers, use the [public run and verify procedure](../../docs/harbor.md#run-published-git-tasks). Require the retained preflight digest for `run PREPARED --execute-public "$PREFLIGHT_SHA256" --out .local/public-job`. Omit `--task-dir`. Keep the native results private and verify with the returned bundle digest. Report the graded denominator and native rewards separately for each benchmark. Missing rewards remain unknown.

## Score a block

1. Run `python3.12 -m agent_scorekit demo out/agent-scorekit` and `python3.12 -m unittest discover -v` for synthetic controls. Use a new destination for changed content. Never submit data, dereference source fields or run code from an evidence file.
2. Freeze each prospective block with `python3.12 -m agent_scorekit freeze draft.json --out plan.json`. Retain its independent pin. Validate task definitions with `python3.12 -m agent_scorekit validate plan.json --tasks tasks.jsonl`. Keep routes, versions, ordered hooks, controllers, prices, cache conditions, native defaults and fixed-model controls distinct.
3. Require exact slot bindings and independently observed settings. Use `adapt g-harness` with its planned manifest or `adapt harbor` with v1 projected results and explicit evidence. Grades and requested flags alone cannot prove acceptance or activation.
4. Recompute independent final-state outcomes and compare all scheduled work.

```sh
D=out/agent-scorekit
python3.12 -m agent_scorekit grade "$D/plan.json" "$D/receipts.jsonl" --oracle "$D/oracle.json" --artifacts "$D/artifacts.jsonl" --out "$D/verdicts.jsonl"
python3.12 -m agent_scorekit validate "$D/plan.json" "$D/receipts.jsonl" "$D/verdicts.jsonl" --oracle "$D/oracle.json" --artifacts "$D/artifacts.jsonl"
python3.12 -m agent_scorekit score "$D/plan.json" "$D/receipts.jsonl" "$D/verdicts.jsonl" --oracle "$D/oracle.json" --artifacts "$D/artifacts.jsonl" --out out/scorekit-reproduced
```

Open `report.html` locally to inspect Pareto scores, regressions and costs. Use `scorecard.json` for the same measurements. Never infer adoption from a frontier score. Report planned, observed and clean pair counts, discordance, protected losses, critical events, unknown endpoints, independent cluster count, cost subtotals, undefined draws, projections and separate eligible choices. Without independent pins and contemporaneous isolation evidence report descriptive results only. For the paired v1 study require all three TF comparisons against P, T and F to have lower quality bounds above −5 pp and operating cost ratio upper bounds below 0.90. Touching the quality margin is inconclusive. No calibrated confirmation, general default or FT equivalence follows from the CLI diagnostics.

## Review a seal

For a real handoff supply only a redacted sealed snapshot and trusted byte pins to the reviewer. Obtain the seal independently and require `--pin`, `--audit-pin`, `--seal` and `--seal-pin` at scoring time. This entirely synthetic walkthrough creates a separate reviewer charge.

```sh
D=out/sealed
python3.12 -m examples.review "$D"
python3.12 -m agent_scorekit review "$D/snapshot.json" --sha256 "$(shasum -a 256 "$D/snapshot.json" | cut -c 1-64)" --events "$D/events.json" --events-sha256 "$(shasum -a 256 "$D/events.json" | cut -c 1-64)" --out "$D/post"
python3.12 -m unittest tests.test_review -v
```

The reviewer adds no launches or measured charges. Report evaluator costs separately. Missing evidence remains unknown. Pre-cutoff exposure of reviewer content or even metadata invalidates a clean pair. Preserve original spend, verdicts and both assignments. Never transfer prior authorization.

## Check conditional designs

For approved inputs only, use `legacy` for historical cohorts, `replay` for retrospective mechanisms and `bridge "$MATRIX" --sha256 "$MATRIX_SHA" --out .local/bridge` for a distinct conditional design and calibration. Select the release-specific study explicitly. The pilot command uses the supplied regression task names to assign invented gains and losses without starting a task.

```sh
python3.12 -m agent_scorekit bridge "$CURRENT" --study freehand-0.2 --sha256 "$CURRENT_SHA" --out .local/current
python3.12 -m agent_scorekit pilot "$CURRENT" --sha256 "$CURRENT_SHA" --gain "$GAIN_A" --gain "$GAIN_B" --loss "$LOSS" --cold-loss "$COLD_LOSS" --out .local/pilot
```

Do not pool versions, infer missing order, count reserialization as delivery, rank unpriced work or schedule preflight assignments. Keep private inputs and all results under ignored paths.

## Optional Harbor controller

Keep this Skill on the controller. Follow [the Harbor guide](../../docs/harbor.md) for isolated project-local installation, immutable task selection and standard history import. Static preflight and offline verification have no Harbor dependency.

```sh
python3.12 -m runners harbor preflight examples/harbor/local.toml --task-dir examples/harbor/counter --out out/harbor-plan
python3.12 -m runners harbor preflight examples/harbor/terminal-bench.toml --out out/harbor-tb
python3.12 -m runners harbor preflight examples/harbor/swebench-verified.toml --out out/harbor-swe
```

Use `--check-runtime` only with the optional macOS environment for zero-launch schema checks. Never turn a benchmark preflight or a requested Pi grant into execution authority. Treat 0.1.0 as unsupported for 0.2.0 grants. Require the actual observed release, route, activation, separate grant evidence and hook order.

For an explicitly authorized counter run only, set `APPROVAL` to the reviewed, retained counter preflight hash. Use a fresh ignored directory.

```sh
python3.12 -m runners harbor run out/harbor-plan --task-dir examples/harbor/counter --execute "$APPROVAL" --out out/harbor-job
```

Retain both `bundle_sha256` and `seal_pin` independently. Set `BUNDLE` to the retained bundle pin and use the preferred offline report path.

```sh
python3.12 -m runners harbor verify out/harbor-job --pin "$BUNDLE" --out out/harbor-verified
```

Read the original raw reward separately from the functional and strict outcomes. For standalone scoring include the exported `seal.json` with `--seal` and the retained `--seal-pin`. Historical `adapt harbor` accepts a planned mapping plus JSONL or a job directory. A loose ATIF or lock digest is observational. Explicitly represent missing slots and unknown bills.

Docker has a separate `select` and `--execute-docker` gate for an approved local image and task. Do not use it for the counter, public subsets, untrusted images, cloud models or desktop tasks. The optional acceptance suite executes fresh counter trials and must never be invoked for an offline recheck.

## Other external integrations

Export static, unbound Harbor and FrontierHarness fragments with `python3.12 -m runners bindings --out out/bindings`. Those fragments alone establish no execution or observed configuration. Check `kwargs.version`, fixed command arrays and the provided instruction file. Do not run exported configs. Only with separate express authorization for isolated scripted checks on supported macOS, use the following external client commands with managed Pi SDK 1.10.0, Node 24 and Codex 0.177.3. Pi has an in-memory provider. Codex uses one ephemeral loopback port with external connections denied.

```sh
python3.12 -m runners hosts --out out/hosts
python3.12 -m runners verify out/hosts
python3.12 -m unittest runners.acceptance -v
```

For explicit trusted local Git roots and independently approved pins only, the release adapter can test FreeHand 0.2.0 with Trimmer 1.2.1. Use separate disposable homes and fresh grants.

```sh
python3.12 -m runners pi --freehand "$FREEHAND" 0.2.0 "$FH_REF" "$FH_SHA" --trimmer "$TRIMMER" 1.2.1 "$T_REF" "$T_SHA" --out .local/pi-release
python3.12 -m runners pi --freehand "$FREEHAND" 0.2.0 "$FH_REF" "$FH_SHA" --arm F --mode rpc --freehand-mode=feedback:openai/gpt-6.2-sol --out .local/pi-target
```

Inspect `checks.md` and `feedback.json` for off, omitted, local-only, targeted, idle, unsupported, mismatched and observed order results. Compare the same serializer route only. Distinguish prepared annotations, payload counters and exact local copies. These checks do not call a real model or prove remote delivery. Never use them as campaign outcomes.
