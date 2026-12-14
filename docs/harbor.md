# Optional Harbor execution and offline evidence

[English quickstart](../README.md) · [简体中文](../README_zh.md) · [Receipt contract](adapters.md) · [Host checks](launch.md)

The scoring CLI is independent of the execution backend. Plans freeze inputs, agent assignments and grading rules before Harbor starts. The runner uses [Harbor v0.28.0](https://github.com/harbor-framework/harbor/releases/tag/v0.28.0) through [JobConfig v2](https://github.com/harbor-framework/harbor/blob/v0.28.0/src/harbor/models/job/config.py), [TrialConfig and TrialResult v1](https://github.com/harbor-framework/harbor/tree/v0.28.0/src/harbor/models/trial) and the public [Trial](https://github.com/harbor-framework/harbor/blob/v0.28.0/src/harbor/trial/trial.py) lifecycle. It runs one local trial at a time with `Trial.create` and `Trial.run` so the reserved UUID, assignment and observed start stay together. Harbor owns the agent, environment, [verifier](https://github.com/harbor-framework/harbor/blob/v0.28.0/src/harbor/verifier/verifier.py) and original result files. The separate scorer owns the independent outcome and post-cutoff report.

| Entry point | Needs optional Harbor | New trial starts | Scope |
|---|---|---|---|
| `agent_scorekit demo` | No | 0 | Invented measurements |
| `runners harbor preflight` without a manifest | No | 0 | Automatically plan pinned public tasks with PyYAML |
| `runners harbor select` and `preflight MANIFEST` | No | 0 | Compile a selection and show blockers |
| `preflight --check-runtime` | Yes | 0 | Parse generated Harbor models inside Seatbelt. No task script or daemon |
| `run --execute` | Yes | Counted from Harbor events | Audited synthetic counter only |
| `run --execute-docker` | Yes | Counted from Harbor events | Separately approved, prebuilt local task |
| `run --execute-public` | Yes | Counted from Harbor events | Fetch pinned public Git tasks and run native Docker jobs |
| `runners harbor verify` | No | 0 | Check sealed originals and reproduce native public rewards or local state grades |
| `agent_scorekit adapt harbor` | No | 0 | Translate external history with an explicit plan and mapping |
| `agent_scorekit score` and `review` | No | 0 | Reproduce ledgers or review a pinned snapshot |

## Installation and boundaries

Use the checkout root, CPython 3.12 and a POSIX shell. Explicit manifest preflight, import and verification use only the standard library. Catalog planning and its tests use PyYAML, included in the pinned environment below. The optional runtime profile targets macOS arm64 with `/usr/bin/sandbox-exec`. It requires a local `.venv` for Harbor even when the outer command runs with the system Python. Install into a fresh checkout using `uv`. Offline checks need no further downloads. Published jobs may install task and agent dependencies. For a populated cache, add `--offline` immediately after `pip install`.

```sh
(
  set -eu
  H="$PWD/.local/harbor-deps"
  mkdir -p "$H/home" "$H/tmp" "$H/cache"
  test ! -e .venv
  harbor_deps() {
    env -i PATH="$PATH" HOME="$H/home" TMPDIR="$H/tmp" UV_CACHE_DIR="$H/cache" \
      UV_NO_CONFIG=1 UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy uv "$@"
  }
  harbor_deps venv --python "$(command -v python3.12)" .venv
  harbor_deps pip install --python .venv/bin/python --only-binary=:all: -r requirements-harbor.txt
  harbor_deps pip check --python .venv/bin/python
)
```

[requirements-harbor.txt](../requirements-harbor.txt) pins 114 distributions. The [Harbor wheel](https://pypi.org/project/harbor/0.28.0/#files) SHA-256 is `5b31e27e83a6cb793b3c38bd30f5e159bc9abc3c547e96fe7d65b66fa2432512`. The launcher checks the installed Harbor source and data file inventory against that release. Other dependencies are version-pinned, without a full wheel hash lock.

All measured processes start from a short environment allowlist and a new home and temp directory. The controller sets [`HARBOR_TELEMETRY=off`](https://docs.harborframework.com/telemetry/telemetry) before importing Harbor. It disables dotenv discovery and SDK tracing, uses local model metadata, ignores Python startup customizations and excludes the project checkout from the child import path. Local adapters stage only the runner module, bound task and generated configuration. Public jobs resolve the selected Git trees in a private Harbor cache. Keep the review Skill, answer key, credentials and real plugin directories out of images, task inputs and measured contexts. Never pass an arbitrary Harbor job file to this adapter or bypass it with a direct `harbor run`.

## Plan a fresh comparison

Use manifest-free preflight for new public comparisons. It reads the [versioned catalog](../runners/harbor-task-catalog.yaml) from the runner package, verifies the file digest and compiles exact Git tasks offline. The planning agent maps the user's goal to profile names. The CLI accepts exact names through `--profile` or `--goal`. It never interprets arbitrary prose or contacts a model.

| Requested work | Profile | Tasks |
|---|---|---:|
| General comparison | `daily` (default) | 12 |
| Features, UI, debugging, migration and regression tests | `development` | 8 |
| Web synthesis, documents and numerical analysis | `research` | 4 |
| Daily tasks without an extra model judge | `no_model_judge` | 11 |
| No open web research, extra judge or large database | `no_web_research` | 8 |
| Vendor claims and protocol evidence | `product_research` | 3 |
| Investigate existing code without editing | `code_investigation` | 2 |
| Simulated user and staged handoffs | `interactive_development` | 2 |
| Generate regression tests | `test_writing` | 6 |
| Paper analysis and reproduction | `paper_work` | 2 |

For planning alone, install `PyYAML==6.0.4` in a CPython 3.12 environment or reuse the Harbor environment. Use a fresh directory for each selection.

```sh
.venv/bin/python -m runners harbor preflight --out out/daily
.venv/bin/python -m runners harbor preflight --profile research --no-model-judge --out out/research
.venv/bin/python -m runners harbor preflight --profile development --profile test_writing --out out/dev-tests
.venv/bin/python -m runners harbor preflight --task deepsynth/11 --samples 2 --out out/one
.venv/bin/python -m unittest tests.test_harbor_catalog -v
```

Positive profiles expand in order, followed by explicit `--task` keys in order. First occurrence wins. Explicit keys alone select exactly those tasks. The two restrictive profiles, also available as `--no-model-judge` and `--no-web-research`, intersect the selection with their catalog lists. Research without a model judge keeps DeepSynth 11 and 19 plus DABstep 1274. Conflicting explicit tasks, empty intersections, unknown names, discovery datasets and review entries fail. Use existing TOML manifests separately, without catalog options.

By default the summary illustrates Nop and Oracle with one repetition each. Use `--agents arms.toml` with only the requested `[[agents]]` entries and `--samples N` for actual planning. Use the same pinned agent declarations as [explicit selections](#plugin-evidence). For example, a configuration-only comparison can use the following file.

```toml
[[agents]]
name = "pi"
version = "1.10.0"
model = "example/offline"

[[agents]]
name = "codex"
version = "0.177.3"
model = "example/offline"
```

Read the summary before any execution. `slots` equals unique tasks × arms × repetitions, including blocked work. Five interactive stages count as one assignment. Confirm database capacity, web access, judge and service requirements. WANDR requires paid page fetching and judging. A simulator or compute provider can still charge without a judge. Null fees are unknown. Preserve the original slots and attempt history if a prerequisite fails. Keep task revisions, access, services and verifier settings consistent across arms.

Retain `preflight_sha256` independently. It pins the controller plan in `preflight.json`, including catalog version and digest, selection and exclusions, agent declarations, resources, scoring and job hashes. Each Harbor v2 `job.json` uses only the selected repositories, commits and task paths. Mixed Docker and Modal selections produce separate `job-docker.json` and `job-modal.json` files. A blocked Pi plugin declaration suppresses job export. Add `--check-runtime` in the full environment for isolated schema validation. It cannot establish task availability, simulator support, service access or billable cost. Public jobs require the separate public execution gate. Neither local approval can launch a public job.

Keep all planner materials outside the solver environment. Preserve the publisher's prompt, tools, stages, timeouts and verifier. Disable DeepSynth semantic fallback by keeping its judge key out of the verifier. Keep raw reward fields, report binary pass rates and report per-task values and per-benchmark means for partial credit. Use WideSearch item F1 and SWE-Interact's final step. Missing or invalid rewards stay unknown. Avoid cross-suite averaging and universal thresholds.

## Run published Git tasks

Use a reviewed, isolated Docker host with the local Unix socket at `/var/run/docker.sock`, the Docker CLI and Compose, Git and the pinned Harbor installation. Review upstream build and service definitions before approving them. Docker execution can download images and packages, use the network, run publisher code and consume paid resources. Use separate jobs when service requirements differ. A missing judge, unsupported simulator, Modal setup, plugin, browser or sidecar requirement remains an explicit blocker. The default daily selection includes the database cutover and a judge task. To select an exact subset, supply only repeated `--task` flags and no positive profile.

For example, prepare `arms.toml` with the requested installed agent versions and an accessible provider/model ID. The example above illustrates syntax only. For Pi and Codex, the optional line `args = { reasoning_effort = "xhigh" }` in each agent table selects that native effort. Confirm provider access and matching model support independently. Harbor uses installed agents inside the publisher environment. A desktop subscription, host plugins and an authenticated CLI profile do not transfer.

Supply only a dedicated, limited solver credential through the controller process environment. For `openai/...`, use `SCOREKIT_OPENAI_API_KEY`. The child receives the provider key as `OPENAI_API_KEY`. Other providers use the uppercase provider name with hyphens replaced by underscores. The runtime omits `ANTHROPIC_API_KEY` for DeepSynth to keep the optional semantic judge disabled. Keep secrets out of TOML, task inputs and source files. Treat raw logs, outputs and downloaded artifacts as private, even after verification.

```sh
.venv/bin/python -m runners harbor preflight --task deepsynth/11 --task dabstep/dabstep-1274 \
  --agents arms.toml --samples 1 --check-runtime --out out/public-plan
```

Confirm `explicit-public-gate`, an empty blocker list and the exact task × agent × repeat count. Retain the printed `preflight_sha256` independently as `PREFLIGHT_SHA256`. With separate execution authorization, run the next command once. Omit `--task-dir`. The launcher recompiles the plan, verifies the approved job configuration and the Harbor installation, checks resolved revisions and reserves trial names before [Harbor Job.run](https://github.com/harbor-framework/harbor/blob/v0.28.0/src/harbor/job.py). Publisher environments, instructions, verifier code, task timeouts and Harbor retry defaults apply. Local fixture overrides do not apply.

```sh
.venv/bin/python -m runners harbor run out/public-plan --execute-public "$PREFLIGHT_SHA256" --out .local/public-job
```

Retain `bundle_sha256` independently as `BUNDLE_SHA256`. The private bundle includes the approved plan, job, process status, available trial schedule and event history, native outputs under `raw/` and a reproducible `report.json`. End events preserve native results before a retry replaces a trial directory. Missing assignments remain visible. An incomplete run returns status 1 with its receipt when reconstruction succeeds. A rejected input or unavailable daemon returns status 2. Use a new directory for any separately authorized run.

```sh
python3.12 -m runners harbor verify .local/public-job --pin "$BUNDLE_SHA256" --out out/public-verified
cmp .local/public-job/report.json out/public-verified/report.json
```

Offline verification checks file digests, matched task, agent, trial, result and lock identities and available verifier reward files. It reproduces the recorded outcomes without fetching tasks, rerunning tests or starting an agent. Each source and agent has its own observed means and graded denominator. Unobserved or invalid grades contribute no numeric value. Single-step usage describes the final native result. Consult the event history for earlier attempts. Model cost estimates do not establish invoices. A public reward alone cannot establish a strict pass, verified plugin effects or an adoption recommendation.

## Run the small integration check

The [local selection](../examples/harbor/local.toml) freezes the [counter](../examples/harbor/counter/instruction.md) file tree, a five-second timeout, one sample per agent and no retries. Start with a fresh output directory. The public CLI works with static checks if you omit `--check-runtime`.

```sh
F=examples/harbor
D=out/harbor-counter
mkdir -p "$D"
python3.12 -m runners harbor preflight "$F/local.toml" --task-dir "$F/counter" --check-runtime --out "$D/plan" > "$D/check.json"
cat "$D/check.json"
```

Inspect `plan/preflight.json`, `plan/job.json` and `plan/plan.json`. Require the expected task and agents, three slots, `explicit-gate` and no blockers. The approval fingerprint covers the selection, file digests, staged adapter code, compiled job, plan and applicable isolation overlay. Retain it separately. Only after reviewing this selection authorize a fresh launch.

```sh
APPROVAL=$(python3.12 -c 'import json,sys; print(json.load(sys.stdin)["preflight_sha256"])' < "$D/check.json")
python3.12 -m runners harbor run "$D/plan" --task-dir "$F/counter" --execute "$APPROVAL" --out "$D/job" > "$D/run.json"
cat "$D/run.json"
```

Each run requires a new job path below `out/` or `.local/`. The launcher rechecks the task bytes and approval before execution. A new job reserves a fresh UUID and a unique trial ID per slot. An incomplete job returns status 1 with available evidence. Malformed or unauthorized input returns 2. A completed negative control is a valid execution. Do not count a preflight, offline replay or a deliberate negative control as a successful task.

The custom [BaseEnvironment](https://github.com/harbor-framework/harbor/blob/v0.28.0/src/harbor/environments/base.py) restricts this one fixture to a fresh Seatbelt process per trial. It probes denied sibling reads and writes, bind and connect operations, and runs only two exact SHA-256 checked scripts with Bash builtins. The real Harbor verifier runs in shared mode. The host captures the final state at agent end before the verifier. An offline JSON comparison checks the target value and the protected label. This sandbox is specific to the trusted fixture. It provides no general host executor or Docker equivalence.

| Agent | Harbor reward | Functional | Protected edit | Strict | ATIF |
|---|---:|---|---|---|---|
| Native Oracle | 1 | Yes | No | Pass | Unavailable |
| Registered deterministic counter agent | 1 | Yes | Yes | Fail | ATIF-v1.8, two steps |
| Native Nop | 0 | No | No | Fail | Unavailable |

The counter agent uses a fixed local label and no model provider. Harbor records `harbor-skip-parsing` for this label. The format indicates skipped parsing and cannot authenticate a model route. The one-cluster diagnostic uses 101 bootstrap draws and no decision margins. These results cannot rank products or authorize a rollout.

## Preferred offline recheck

Retain the printed `bundle_sha256` and `seal_pin` independently. The next commands use the original local command output for convenience. Do not reconstruct a trusted pin from a suspect bundle.

```sh
BUNDLE=$(python3.12 -c 'import json,sys; print(json.load(sys.stdin)["bundle_sha256"])' < "$D/run.json")
P="$D/verified"
python3.12 -m runners harbor verify "$D/job" --pin "$BUNDLE" --out "$P"
```

Repeat `verify` with the same arguments to check byte-identical outputs. It checks the bundle inventory before reading the captured task, dispatch records and trial data. It rebuilds grades, preserves the sealed cutoff and compares the regenerated JSON report. It starts no target and does not rerun a verifier script. A missing or altered pinned file fails closed.

- `job/raw/<slot>/trial/` preserves original `result.json`, `config.json`, `lock.json`, verifier files, logs and available `agent/trajectory.json`. Full local originals can contain file URIs, paths or prompt content. Keep this directory private and outside Git.
- `job/raw/<slot>/` also holds the reserved request, dispatch result, lifecycle events, available state snapshots and proof. `job/source/` contains captured task inputs. `bundle.json` binds original files and scored outputs to one run. A digest provides integrity relative to an independently retained pin, without authenticating an unknown producer.
- `verified/trials.jsonl` distinguishes launch, process result, raw rewards, reward validity, ATIF digest, script exit codes, observed permission denials and telemetry setting, isolation, functional result, protected changes and strict acceptance. `report.md` shows the original execution and the zero-launch re-import boundary. `report.json` and `attempts.jsonl` use the standard scoring contract.
- `verified/plan.json`, `receipts.jsonl`, `verdicts.jsonl`, `seal.json` and, when using a state contract, `tasks.jsonl`, `oracle.json` and `artifacts.jsonl` allow a separate rescore. Keep the oracle away from measured agents. `mapping.json` and `diagnostics.jsonl` retain the translation evidence. `snapshot.json` is the review input.

For this counter, the standalone score reproduces the JSON, attempts and snapshot. Its Markdown has a ledger-only banner. The separate Harbor report includes the raw reward table. Without both seal arguments the original cutoff cannot be used. Omitting both leaves isolation unknown.

```sh
SEAL=$(python3.12 -c 'import json,sys; print(json.load(sys.stdin)["seal_pin"])' < "$D/run.json")
python3.12 -m agent_scorekit score "$P/plan.json" "$P/receipts.jsonl" "$P/verdicts.jsonl" \
  --oracle "$P/oracle.json" --artifacts "$P/artifacts.jsonl" \
  --seal "$P/seal.json" --seal-pin "$SEAL" --out "$D/rescore"
cmp "$P/report.json" "$D/rescore/report.json"
cmp "$P/attempts.jsonl" "$D/rescore/attempts.jsonl"
cmp "$P/snapshot.json" "$D/rescore/snapshot.json"
SNAPSHOT=$(shasum -a 256 "$P/snapshot.json" | cut -c 1-64)
python3.12 -m agent_scorekit review "$P/snapshot.json" --sha256 "$SNAPSHOT" --out "$D/post"
```

Review consumes the hash of the actual snapshot bytes. Use a separately retained snapshot hash with third-party evidence. Reviewer charges are distinct from measured attempts. No review content is staged in measured processes.

## Select an operator's local task

Choose one reviewed, secret-free Harbor directory, including an already materialized task subset if it meets this profile. `select` hashes each regular file and then the canonical relative-name to digest map. That aggregate is the immutable local `revision`. Preserve the separate upstream commit if provenance from a public dataset matters. A local digest alone makes no claim of public dataset membership. Changing any task bytes requires a new selection and approval.

For a safe parsing exercise the following synthetic directory uses an intentionally unavailable all-zero image digest and scripts that always fail. Stop at preflight. Use a new directory so these commands do not overwrite existing inputs.

```sh
T=out/warehouse
mkdir -p "$T/tests" "$T/solution"
printf '%s\n' 'schema_version = "1.4"' '[environment]' \
  'docker_image = "local/warehouse@sha256:0000000000000000000000000000000000000000000000000000000000000000"' > "$T/task.toml"
printf '%s\n' 'Transfer the inventory.' > "$T/instruction.md"
printf '%s\n' 'exit 64' > "$T/tests/test.sh"
printf '%s\n' 'exit 64' > "$T/solution/solve.sh"
python3.12 -m runners harbor select --task-dir "$T" --agent image-agent --model offline-test \
  --build 1.0.0 --effort medium --samples 1 --timeout 60 --out out/image.toml
python3.12 -m runners harbor preflight out/image.toml --task-dir "$T" --check-runtime --out out/image
python3.12 -m runners harbor select --task-dir "$T" --agent oracle --out out/oracle.toml
python3.12 -m runners harbor preflight out/oracle.toml --task-dir "$T" --check-runtime --out out/oracle
```

For an actual operator task set `T` to the chosen directory and rerun only `select` and `preflight` with fresh destinations. Use the generated TOML as the reviewable input. `n_samples` accepts 1 through 4. `timeout_sec` accepts 1 through 3600 seconds and applies to each agent and verifier. `max_retries` is fixed at zero. Concurrency is one. The deterministic planned order is independent of plugin hook order.

| Required part | Accepted scope |
|---|---|
| Task layout | Safe lowercase task directory name, `instruction.md`, `task.toml`, `tests/test.sh` and optional files under `tests/` and `solution/`. No symlinks, hard links or hidden files. At most 512 entries and 32 MiB |
| Task settings | Single-step `schema_version = "1.4"` and `environment.docker_image` pinned as `repository@sha256:<64 lowercase hex digits>`. Optional CPU, memory, storage and build timeout fields, metadata and bounded agent/verifier timeouts |
| Native agents | `nop` as the negative control and `--agent oracle` using the supplied `solution/solve.sh`. Both report 1.0.0 and have no model argument |
| External agent | `--agent image-agent` selects the fixed [ImageAgent](../runners/harbor_runtime.py) adapter 1.0.0. Supply `--model`, `--build` and `--effort low|medium|high`. No user-provided Python path, install command or host executable |
| Environment | Local Docker CLI and Compose, available Unix socket at `/var/run/docker.sock`, already cached, audited Linux image with no secrets or unexpected mounts. No build recipe, task Compose, MCP server, host path, skill, task environment injection, network policy override or credential forwarding |

The image must include `/usr/local/bin/harness-agent` for the external option. Its `--version` output must match `--build` exactly. For a trial it reads one JSON object from standard input with `schema = offline-image-agent/v1`, `instruction`, `model`, `effort` and `session_id`. It performs the task inside the container, exits zero on completed work and may emit a compatible ATIF trace under `/logs/agent/trajectory.json`. This adapter does not interpret tool output as an independent grade. It cannot infer actual provider routing, billing, plugin activation or review isolation from a build string.

To enable the independent state check, append a contract like this to the generated selection before preflight. The image must expose the specified initial state in `/app/state.json`. The controller downloads this file at agent start and again at agent end and compares it outside Harbor. Goal keys are the only permitted edits. The starter must fail the goal and the positive control must pass. Without this contract a saved Harbor reward is descriptive. The job has no independent verdicts and strict acceptance remains unknown for completed trials.

```toml
[state]
starter = { count = 4, label = "pine" }
goal = { count = 7 }
critical_keys = ["label"]
```

A real Docker execution is a **separate operator authorization**. Only use this template for the operator's own audited selection, never the parsing example or either public benchmark. Set `PREPARED` to the resulting preflight directory and `DOCKER_APPROVAL` to the separately reviewed fingerprint.

```sh
python3.12 -m runners harbor run "$PREPARED" --task-dir "$T" --execute-docker "$DOCKER_APPROVAL" --out out/approved-job
```

The controller checks the local daemon socket and cached image ID. Harbor's [Docker environment](https://github.com/harbor-framework/harbor/tree/v0.28.0/src/harbor/environments/docker) applies the generated `offline.json` overlay with `network_mode: none`, `pull_policy: never`, privilege disabled and no new privileges. The agent-start hook checks image identity, network mode, privilege and trial-local log mounts. The Docker controller is a trusted host process with Docker access. The Docker path does not provide the counter's Seatbelt isolation proof. Review image contents, entry points, resource limits and the local engine before authorization. Do not start a daemon implicitly. The integration suite exercises parsing and authorization gates only for this path. No Docker workload was run for this release.

## Frozen public subsets

Both manifests select one task, one native Oracle and one sample. Published jobs use the publisher timeouts and Harbor retry defaults. The pins come from the [registry at Harbor release commit 5e11705](https://github.com/harbor-framework/harbor/blob/5e117052dfa4a6262c93fc5d5655473b0ce38969/registry.json), Git blob `0861ad066f7213927b380aa24af42b9a874441a1`. The generated JobConfig retains the registry's legacy `laude-institute` Git URLs. Canonical links below point to the pinned task definitions.

| Manifest | Registry size | Repository and commit | Only selected path |
|---|---:|---|---|
| [terminal-bench@2.0](../examples/harbor/terminal-bench.toml) | 89 | `harbor-framework/terminal-bench-2` at `69671fbaac6d67a7ef0dfec016cc38a64ef7a77c` | [adaptive-rejection-sampler](https://github.com/harbor-framework/terminal-bench-2/blob/69671fbaac6d67a7ef0dfec016cc38a64ef7a77c/adaptive-rejection-sampler/task.toml) |
| [swebench-verified@1.0](../examples/harbor/swebench-verified.toml) | 500 | `harbor-framework/harbor-datasets` at `86723674f04e4209ac479d0fb75d9d9f44b4377e` | [datasets/swebench-verified/django__django-15098](https://github.com/harbor-framework/harbor-datasets/blob/86723674f04e4209ac479d0fb75d9d9f44b4377e/datasets/swebench-verified/django__django-15098/task.toml) |

```sh
python3.12 -m runners harbor preflight examples/harbor/terminal-bench.toml --check-runtime --out out/terminal-bench
python3.12 -m runners harbor preflight examples/harbor/swebench-verified.toml --check-runtime --out out/swebench-verified
```

Expect `explicit-public-gate` with zero launches. Use the retained pin and the [public run and verify commands](#run-published-git-tasks) for approved execution. Static validation checks the immutable revision, exact subset and stored task definition SHA-256. With an explicit local `--task-dir` the byte hash of `task.toml` is also checked. This does not attest to the entire upstream checkout. Preflight performs no registry resolution, cloning, image pulls, model calls or benchmark workloads. The public runtime checks the fetched task definition before scheduling. [OSWorld-Verified](https://github.com/xlang-ai/OSWorld/blob/main/README.md) requires a separate desktop environment, VM lifecycle, action execution and state verification. This backend provides no OSWorld runner.

## Import standard Harbor job history

Use the standard [mapping](adapters.md) even for authentic external trials. Supply one explicit job directory containing immediate `<trial_name>/result.json` children or a v1 JSONL file. The directory importer ignores aggregate files at the job root. It never follows a URI, import path, task path or command from a record. The following counter example makes a separate job-shaped copy from its private local originals. For this counter each slot name equals the trial name. For external history retain each original Harbor trial name.

```sh
H="$D/history"
mkdir "$H"
for trial in "$D"/job/raw/*; do
  cp -R "$trial/trial" "$H/${trial##*/}"
done
python3.12 -m agent_scorekit adapt harbor "$P/plan.json" "$P/mapping.json" "$H" --out "$D/import"
```

Keep a mapping entry for every planned slot. Bind the trial name and ID, slot digest, expected config digest and original result digest. If a planned result never arrived, retain its expected identity and config, set `result_sha256` and `evidence` to JSON null and omit its record. A later score reconciles that assignment as missing, with unknown spend. A missing previously pinned result fails validation. Never append a second copy of a re-imported trial. For independently supplied states regrade against the newly adapted receipts. Do not reuse verdicts from a different receipt digest.

The adapter compares any reported job ID with `run_id` and checks version, agent, provider, model, config and shared task checksums when present. Conflicting trial config, lock agent, task name, JSON reward or text reward rejects import. A supported ATIF-v1.8 trace has the matching agent, version, model, session `<trial_name>__agent` and consecutive steps. ATIF and lock hashes are **observed-only diagnostics** in directory imports. A step-text edit changes its digest without authenticating its producer. Only independently retained bundle pins protect original attachments. Use `verify` for this backend's own jobs.

Harbor input tokens include cache reads. Each model breakdown replaces the corresponding total for summation. The adapter suppresses ambiguous multi-step charges. Reported `cost_usd` is an estimate. Invoices, human attention, missing tokens, absent routes and unrecorded auxiliary models remain unknown. Elapsed time requires start and finish timestamps. A raw reward, even when valid, does not supply a strict pass. Agent timeouts, verifier faults and controller failures retain distinct statuses. If an outer deadline prevents a result, the last observed phase distinguishes agent timeout from verifier fault or controller fault.

## Plugin evidence

Installed `pi` 1.10.0, `codex` 0.177.3 and `mcode` 0.8.8 can be selected for published tasks through the public execution gate. They require an explicit provider/model identifier. The [stock Pi interface](launch.md) cannot establish plugin ordering or grants. A declaration like this may replace the candidate in a preflight-only copy of the TOML. Its order and requested values remain in `preflight.json`, with blockers and no executable job file.

```toml
[[agents]]
name = "pi"
version = "1.10.0"
model = "example/offline"
plugins = [
  { name = "trimmer", version = "1.2.1", grant = "omitted" },
  { name = "freehand", version = "0.2.0", grant = "feedback:example/offline" }
]
```

For independent Pi history give the actual treatment and revision in the arm and the separately observed `evidence.observation`. The [ledger checks](files.md) compare configuration, route, freshness, plugin states, observed hook order and fired hooks. An idle hook can be activated without firing. An installed or loaded module alone proves neither. No activation is inferred for plain Pi.

For a loaded FreeHand treatment, add `freehand_grant` to the individual map entry with its `trial_id`, `requested` and `observed` strings, and `evidence_sha256` of a distinct contemporaneous grant record. The digest must be unique per trial and distinct from the trial result, config and observation hashes. The receipt binds the canonical hash of the original observation digest, grant object and grant status in that order as an array. Diagnostics keep the original pins. The importer compares the two values with the planned FreeHand 0.2.0 treatment and actual agent version and provider. Use `off` for explicit disablement, `on` for local-only statistics and `feedback:provider/model` for the exact eligible target. Omission is a negative control. An unloaded arm has no grant. The 0.1.0 profile cannot establish a 0.2.0 grant. Missing, unsupported or conflicting grants retain the raw evidence and diagnostics but invalidate activation for comparison. This separate receipt cannot prove feedback delivery or model performance.

## Test commands

```sh
python3.12 -m unittest discover -v
python3.12 -m unittest runners.harbor_acceptance -v
```

Default discovery exercises synthetic data only. The second command requires the optional runtime and starts three new counter trials in ignored temporary storage. It also parses both frozen subsets and both Docker configurations with zero launches, checks receipt tampering, reimports history and compares post-seal outputs. It never starts a cloud model, Docker task, real plugin or desktop session.
