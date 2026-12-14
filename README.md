# Agent ScoreKit

[简体中文](README_zh.md) · [Design and reuse](docs/design.md) · [File contract](docs/files.md) · [Receipt adapters](docs/adapters.md) · [Host checks](docs/launch.md) · [Harbor backend](docs/harbor.md)

Agent ScoreKit 1.0.0 compares agent harnesses and plugin configurations on the same assignments. It freezes the plan, checks what ran, verifies final states independently and reports strict pass rates, costs and Pareto scores. Offline scoring needs no network, model calls, reviewer Skill or service. Runners execute the tasks. The source checkout includes optional host checks and a Harbor backend.

## Install from npm

The CLI needs Node.js, npm and CPython 3.12 on your PATH. The launcher calls `python3.12` on macOS and Linux and `py -3.12` on Windows. The release was tested on Apple Silicon macOS with Node.js 24 and CPython 3.12. Linux and Windows have not been verified.

```sh
npm install -g agent-scorekit@1.0.0
agent-scorekit --version
agent-scorekit demo out/comparison --panel configured
```

Open `out/comparison/report.html` in a browser. The demo writes its files and exits. Run `agent-scorekit --help` for all commands and `npm uninstall -g agent-scorekit` to uninstall. You can also download [the release archive](https://github.com/terencedotl/agent-scorekit/releases/tag/v1.0.0) and install it with `npm install -g ./agent-scorekit-1.0.0.tgz`.

The npm package contains the offline scorer. Substitute `agent-scorekit` for `python3.12 -m agent_scorekit` in the scoring commands below. The [source repository](https://github.com/terencedotl/agent-scorekit) also contains the example generators, optional Harbor executor, host checks and project Skill. The source retains the `python3.12 -m harness_score` entry point and existing data schemas.

## Run from source

For scoring and the synthetic demo use a local checkout and CPython 3.12. No pip packages, Node runtime, API keys or setup scripts are required for these commands. Run these commands at the repository root in a POSIX shell. The program finishes after writing its files. There is no server or URL. Interrupt an active command with Ctrl+C.

```sh
python3.12 --version
python3.12 -m agent_scorekit --version
python3.12 -m agent_scorekit --help
python3.12 -m agent_scorekit demo out/agent-scorekit
python3.12 -m unittest tests.test_scorecard tests.test_cli
```

Open `out/agent-scorekit/report.html` directly in a browser. Select a configuration name for the score details, **Lost** for regressions against the baseline or **Per pass** for costs. Changing the resource changes only the display. Use `scorecard.json` for the same data, `report.md` for a text summary and `report.json` and `attempts.jsonl` for the full analysis and ledger. The synthetic demo uses 10,000 resamples. Choose a new directory when inputs or the report version change. Reruns require byte-identical output. HTML embeds task identifiers and costs. Keep real studies and reports under the ignored `out/` or `.local/` directories.

## Reproduce a study

The demo creates every file used below. For a real study, define the tasks, treatment controls, margin, primary resource, guardrails, axes, weights, family, seeds and stopping rule **before** execution. Retain the printed plan fingerprint independently. Give the external runner the slots and public task catalog. Keep the oracle private.

```sh
D=out/agent-scorekit
python3.12 -m agent_scorekit freeze "$D/draft.json" --out "$D/plan.json"
python3.12 -m agent_scorekit validate "$D/plan.json" --tasks "$D/tasks.jsonl"
python3.12 -m agent_scorekit grade "$D/plan.json" "$D/receipts.jsonl" --oracle "$D/oracle.json" --artifacts "$D/artifacts.jsonl" --out "$D/verdicts.jsonl"
python3.12 -m agent_scorekit validate "$D/plan.json" "$D/receipts.jsonl" "$D/verdicts.jsonl" --oracle "$D/oracle.json" --artifacts "$D/artifacts.jsonl"
python3.12 -m agent_scorekit score "$D/plan.json" "$D/receipts.jsonl" "$D/verdicts.jsonl" --oracle "$D/oracle.json" --artifacts "$D/artifacts.jsonl" --out out/scorekit-reproduced
cmp "$D/report.json" out/scorekit-reproduced/report.json
cmp "$D/report.md" out/scorekit-reproduced/report.md
cmp "$D/report.html" out/scorekit-reproduced/report.html
cmp "$D/scorecard.json" out/scorekit-reproduced/scorecard.json
cmp "$D/attempts.jsonl" out/scorekit-reproduced/attempts.jsonl
python3.12 -m agent_scorekit reuse "$D/reuse.json"
```

The state checker compares declared fields, scope and critical effects without running submitted code. Supply a separate external blinded verdict for subjective work. Blinded-only studies remain descriptive. Missing slots and verification faults remain visible. Execution failures, timeouts and budget stops count as strict failures. Validation checks structure and reports evidence issues. Exit status 0 alone cannot establish comparability.

For an independently audited held-out study, supply `--pin`, `--audit-pin`, `--seal` and `--seal-pin` to `score` using separately retained evidence. The [contract](docs/files.md) explains their trust boundary. Generating a local fingerprint cannot authenticate a runner. Synthetic, historical, unverified and insufficiently powered panels cannot authorize adoption.

## Independent review

The ordinary demo leaves isolation unknown. This separate example creates synthetic, receipt-bound observations, a cutoff seal, a redacted snapshot and a reviewer ledger. The fixture prints two byte fingerprints. The following POSIX commands use `shasum` to check a local round trip.

```sh
D=out/sealed
python3.12 -m examples.review "$D"
python3.12 -m agent_scorekit review "$D/snapshot.json" --sha256 "$(shasum -a 256 "$D/snapshot.json" | cut -c 1-64)" --events "$D/events.json" --events-sha256 "$(shasum -a 256 "$D/events.json" | cut -c 1-64)" --out "$D/post"
python3.12 -m unittest tests.test_review -v
```

Inspect `out/sealed/post/review.json`. Rerunning the same review launches no tasks and changes no measured costs. Study-only grader costs and later reviewer costs remain separate. For real evidence use trusted pins obtained independently. Omit both event flags if reviewer costs are unavailable. Pre-cutoff exposure of reviewer metadata, a Skill or an answer disqualifies the affected pair even without invocation. Keep the original grades and costs. Missing contemporary evidence is descriptive only. See [sealing and review](docs/files.md#sealed-isolation-evidence).

## Comparisons and imports

```sh
python3.12 -m agent_scorekit demo out/panels --panel all
python3.12 -m examples.calibration
python3.12 -m examples.receipts g-harness out/g
python3.12 -m agent_scorekit adapt g-harness out/g/plan.json out/g/mapping.json out/g/trials.jsonl --manifest out/g/manifest.json --out out/g
python3.12 -m examples.receipts harbor out/harbor
python3.12 -m agent_scorekit adapt harbor out/harbor/plan.json out/harbor/mapping.json out/harbor/trials.jsonl --out out/harbor
TOY_SHA=$(python3.12 -m examples.pi_replay out/toy.zip)
python3.12 -m agent_scorekit replay out/toy.zip --sha256 "$TOY_SHA" --out out/toy-replay
```

Choose one `--panel` from `pi`, `dsh`, `native`, `harness`, `configured`, `context` or `upgrade`. For a faster diagnostic run, add `--draws 101` and use a different directory. Pi includes absence, disabled, Trimmer, FreeHand, both hook orders, SoL-Pi and Pi-CLM. DSH uses generic fictitious plugins. Controlled cross-harness and native product examples cover Pi, Codex, MiniMax Code, oh-my-pi and DSH. The pure harness panel fixes the plugin stack. The configured panel permits Pi, Pi+TF and Pi+FT alongside other hosts at one fixed actual model, snapshot and route. Native defaults cannot isolate model-independent causality. All demonstrations are hypothetical. The calibration shows how one missing price preserves quality while blocking a complete cost claim.

The [adapter walkthrough](docs/adapters.md) covers the supported g-harness manifest and trial projection, Harbor v1 projection, explicit sidecars, independent grading and unsupported shapes. To add a runner, produce the native sealed-slot receipt format or add a bounded file translator and adversarial tests. No upstream grade confers acceptance. Usage reservations stay separate from bills. The replay ZIP is a distinct mechanism diagnostic with no outcome ranking.

For already approved private files, set the following shell variables to the explicit local inputs and their independently supplied SHA-256 fingerprints. Skip these commands for the public demo.

```sh
python3.12 -m agent_scorekit legacy "$EVIDENCE" --sha256 "$EVIDENCE_SHA" --cold-share 0.5 --out .local/history
python3.12 -m agent_scorekit replay "$REPLAY" --sha256 "$REPLAY_SHA" --out .local/mechanism
python3.12 -m agent_scorekit bridge "$MATRIX" --sha256 "$MATRIX_SHA" --out .local/bridge
```

`legacy` separates FreeHand controller cohorts, Sieve label and procedure outcomes, and Trimmer transfer summaries. The cold share is a hypothetical workflow mix. `replay` verifies five-arm slot joins, input line hashes, plugin versions, measured order and request summaries. Observer-off order stays null. Expected bypasses can pass mechanism checks. Neither diagnostic implies accepted work, served model identity or real savings.

`bridge` checks a separate preflight and calibration ZIP. Read `slots.jsonl` for conditional, unauthorized assignments and `attempts.jsonl` for a different historical cross-harness calibration. It checks the first synthetic factorial oracle without paired inference. These ledgers never enter a common score. See [binding a future panel](docs/adapters.md#preflight-and-cross-harness-calibration).

Select the approved FreeHand 0.2.0 ZIP separately. The following synthetic check also needs the four task names designated in the study’s regression instructions. The two gains share a cluster. Use a single loss and a cold-only loss on distinct other clusters.

```sh
python3.12 -m agent_scorekit bridge "$CURRENT" --study freehand-0.2 --sha256 "$CURRENT_SHA" --out .local/current
python3.12 -m agent_scorekit pilot "$CURRENT" --sha256 "$CURRENT_SHA" --gain "$GAIN_A" --gain "$GAIN_B" --loss "$LOSS" --cold-loss "$COLD_LOSS" --out .local/pilot
```

The release bridge checks ordered revisions, controls and grants against the profiles without launching any assignment. The pilot check uses the actual planned pairing, invented results and separately checked grader examples. Read `pairs.jsonl`, `draws.jsonl` and `report.md` for equal-assignment and equal-cluster summaries. Keep the two release namespaces separate. `python3.12 -m unittest tests.test_pilot -v` needs no private input.

## Plan a fresh Harbor comparison

In a source checkout, start with [catalog preflight](docs/harbor.md#plan-a-fresh-comparison). The planning agent selects profiles from the goal. Preflight automatically reads the pinned catalog and defaults to `daily` (12 tasks). Reuse the Harbor environment or install just PyYAML in a separate CPython 3.12 environment for offline planning.

```sh
python3.12 -m venv .local/planner
P=.local/planner/bin/python
"$P" -m pip install PyYAML==6.0.4
"$P" -m runners harbor preflight --out out/daily
"$P" -m runners harbor preflight --profile research --no-model-judge --out out/research
"$P" -m runners harbor preflight --profile development --profile test_writing --out out/dev-tests
"$P" -m runners harbor preflight --task deepsynth/11 --samples 2 --out out/one
```

Repeat `--profile` or `--task` for an ordered union. The restrictive profiles `no_model_judge` and `no_web_research` intersect the selection. Research without a judge has 3 tasks. Use `--agents arms.toml` for the requested arms. The default Nop and Oracle planning controls give 24 daily assignments at one repetition. Review the exact tasks, counts, unknown fees, service blockers and native rewards. Keep `preflight.json` and its printed pin on the controller. Preflight pins Git revisions and task directories and starts zero trials. It grants no execution or spending authority. Existing manifest preflight and offline scoring require no PyYAML.

### Run and verify published Git tasks

Follow the [public execution guide](docs/harbor.md#run-published-git-tasks) to prepare `arms.toml` and an isolated Docker environment. Repeat `--task` to name an exact subset. Run these commands separately. Review the first result. Only with execution approval, no blockers and `explicit-public-gate`, set `PREFLIGHT_SHA256` to the retained preflight digest. The second command downloads tasks, runs native verification and can incur charges. Set `BUNDLE_SHA256` to its returned `bundle_sha256` for offline verification.

```sh
.venv/bin/python -m runners harbor preflight --task deepsynth/11 --agents arms.toml --check-runtime --out out/public-plan
.venv/bin/python -m runners harbor run out/public-plan --execute-public "$PREFLIGHT_SHA256" --out .local/public-job
python3.12 -m runners harbor verify .local/public-job --pin "$BUNDLE_SHA256" --out out/public-verified
```

The private job directory retains original evidence. Inspect `report.json` for per-task native rewards and per-benchmark summaries. Missing or invalid outcomes stay unknown. Model agents require dedicated credentials. Personal logins stay outside the runtime. The preflight lists specific blockers for unavailable judges, simulators and other environment requirements.

## Optional Harbor 0.28.0 backend

[Installation and execution guide](docs/harbor.md) · [Local Docker tasks](docs/harbor.md#select-an-operators-local-task) · [External history](docs/harbor.md#import-standard-harbor-job-history)

Static preflight, receipt import and sealed verification work without Harbor. The optional execution and runtime checks require macOS arm64, CPython 3.12, Seatbelt and the [pinned packages](requirements-harbor.txt) installed once with `uv` into a local `.venv`. Follow the [isolated installation steps](docs/harbor.md#installation-and-boundaries). Use fresh output paths. Omit `--check-runtime` for a standard-library manifest preflight.

```sh
F=examples/harbor
D=out/harbor-counter
mkdir -p "$D"
python3.12 -m runners harbor preflight "$F/local.toml" --task-dir "$F/counter" --check-runtime --out "$D/plan" > "$D/check.json"
cat "$D/check.json"
```

Inspect the frozen task, agents, plan and fingerprint. Only after explicit approval use this separate gate to run three real Harbor trials on the synthetic counter with networking denied. No service, live model, plugin or Docker workload is involved.

```sh
APPROVAL=$(python3.12 -c 'import json,sys; print(json.load(sys.stdin)["preflight_sha256"])' < "$D/check.json")
python3.12 -m runners harbor run "$D/plan" --task-dir "$F/counter" --execute "$APPROVAL" --out "$D/job" > "$D/run.json"
cat "$D/run.json"
```

Retain `bundle_sha256` and `seal_pin` from the original output. Prefer `verify` to recheck the sealed trial originals and regenerate the Harbor report offline. It launches zero trials.

```sh
BUNDLE=$(python3.12 -c 'import json,sys; print(json.load(sys.stdin)["bundle_sha256"])' < "$D/run.json")
P="$D/verified"
python3.12 -m runners harbor verify "$D/job" --pin "$BUNDLE" --out "$P"
```

Read `out/harbor-counter/verified/report.md` for raw rewards, functional checks, protected changes, strict outcomes and ATIF availability. Only Oracle passes strictly. Billing and human attention stay unknown. [Independent scoring](docs/harbor.md#preferred-offline-recheck) uses the exported `seal.json` and original `seal_pin`. Without that seal, isolation is unknown. `python3.12 -m unittest runners.harbor_acceptance -v` explicitly runs another three counter trials.

The [frozen Terminal-Bench 2.0 and SWE-bench Verified 1.0 subsets](docs/harbor.md#frozen-public-subsets) use the same public execution gate. `select` binds an operator's local task to native Oracle or a fixed offline image agent. Docker requires its own `--execute-docker` approval and a cached image. This path was checked through configuration parsing and gate tests only. Stock Pi cannot prove FreeHand activation. The [grant checks](docs/harbor.md#plugin-evidence) require separate evidence. OSWorld-Verified desktop execution is outside this release.

## Optional external host checks

The [host guide](docs/launch.md) describes the isolation boundary, fixed entry points and limitations. The first command below exports only an inert catalog, a Harbor v0.28.0 `agents` fragment and a FrontierHarness CommandAgent fragment. These exported fragments are configuration examples. All version pins use `kwargs.version`. CommandAgent receives fixed command arrays and the quoted `INSTRUCTION_FILE`. The image must be verified for local-only operation before enabling its guard. No upstream job is bound.

```sh
python3.12 -m runners bindings --out out/bindings
```

Only with explicit authorization, macOS `sandbox-exec`, CPython 3.12, Node 24, managed Pi SDK 1.10.0 and Codex CLI 0.177.3, run the following separate checks. Use a new output directory for each launch. Both real hosts receive identical synthetic input and make a native file change. Pi uses an in-memory provider. Codex uses an ephemeral local IPv4 loopback port. External networking is denied. Verification reuses the sealed output with zero launches. The integration tests exercise deadlines too.

```sh
python3.12 -m runners hosts --out out/hosts
python3.12 -m runners verify out/hosts
python3.12 -m unittest runners.acceptance -v
```

### Local Pi release checks

For separately trusted local Pi sources, set the repository roots, full commit IDs and independent content fingerprints as described in the [release instructions](docs/launch.md#measure-an-explicitly-authorized-pi-release). The disposable SDK client directly supplies explicit paths and grants. This opt-in command executes only the specified treatment releases in isolation.

```sh
python3.12 -m runners pi --freehand "$FREEHAND" 0.2.0 "$FH_REF" "$FH_SHA" --trimmer "$TRIMMER" 1.2.1 "$T_REF" "$T_SHA" --out .local/pi-release
python3.12 -m runners pi --freehand "$FREEHAND" 0.2.0 "$FH_REF" "$FH_SHA" --arm F --mode rpc --freehand-mode=feedback:openai/gpt-6.2-sol --out .local/pi-target
```

The suite checks P, T, F, TF, FT and separate controls. Inspect `checks.md` and `feedback.json` for JSON and RPC grants, `off`, omitted, local `on`, targeted feedback, mismatches, idle activation, Chat and unsupported routes, measured order, exact recall and serialized local copies. Catalog aliases select serializers only. There are no real model calls, paid traffic, proof of remote delivery or official pilot results.

## Read the report

**Pareto scores** apply only within one panel. A peer dominates a configuration if it matches or beats it on every frozen objective and improves on at least one. The score is the percentage of other configurations that do not dominate it. Every frontier member scores 100. A missing coordinate withholds scores for the full panel. Critical violations and protected regressions can still block adoption.

**Cost per strict pass** divides weighted all-attempt consumption by weighted strict passes. **Shared-pass cost** gives equal weight to each valid pair in which both configurations strictly passed. Failure costs are raw totals. Partial measurement retains a known subtotal and shows a dash for unavailable totals or ratios.

- Check assignment coverage, actual configuration, verified activation, missing evidence, functional results and strict outcomes first. Keep fresh blocks for different controller, cache, budget and price conditions.
- Read paired both, A-only, B-only, neither and unknown counts. Inspect lost passes, cluster contributions, seeded stratified bootstrap intervals, undefined draws and sensitivity. The report separates individual, main, interaction and order effects.
- C/W includes all attempted work, retries, auxiliary calls and shared overhead once. Each resource has its own baseline-100 throughput index. Unknown stays null. Keep tokens, bytes, catalog estimates, invoices, elapsed seconds and active attention separate. The optional reuse window needs independent uses and same-unit costs.
- The observed frontier compares only the declared dimensions on identical assignments. Missing coordinates prevent a complete ranking. Quality clearance, practical savings, critical failures, protected cases and multiplicity determine a separate eligibility decision. Two-axis projections and eligible points are separate. See [the decision rules](docs/design.md).
- The paired study v1 rule requires TF versus each of P, T and F to clear six simultaneous bounds. Every lower quality difference must exceed −5 pp and every upper operating USD per success ratio must be below 0.90. Touching the quality margin is inconclusive. Only an upper bound below −5 pp establishes loss. The CLI reports diagnostic percentiles without confirmatory calibration. No formal joint choice, order equivalence or general default follows.

## Local usage Skill

Read [skills/agent-scorekit/SKILL.md](skills/agent-scorekit/SKILL.md) in this checkout as controller-side instructions. Keep it out of every tested session and its discovery roots. The Skill uses the same offline CLI. No global registration or installation is needed.

## License

Agent ScoreKit is licensed under [Apache-2.0](LICENSE). External benchmarks, models, plugins and services have their own licenses and terms.
