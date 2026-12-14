# Receipt adapters and historical diagnostics

The scorer does not launch a harness. See [external adapters](launch.md) for the separate opt-in integration checks. Supply redacted local projections from the owning benchmark. Keep raw traces and credentials elsewhere. All executable examples below use invented data. Run them at the checkout root.

## From a runner receipt to a scored study

Generate either demonstration and run the appropriate adapter. A new directory is required if the files would differ.

```sh
D=out/g
python3.12 -m examples.receipts g-harness "$D"
python3.12 -m agent_scorekit adapt g-harness "$D/plan.json" "$D/mapping.json" "$D/trials.jsonl" --manifest "$D/manifest.json" --out "$D"
python3.12 -m agent_scorekit grade "$D/plan.json" "$D/receipts.jsonl" --oracle "$D/oracle.json" --artifacts "$D/artifacts.jsonl" --out "$D/verdicts.jsonl"
python3.12 -m agent_scorekit score "$D/plan.json" "$D/receipts.jsonl" "$D/verdicts.jsonl" --oracle "$D/oracle.json" --artifacts "$D/artifacts.jsonl" --out "$D"
```

```sh
D=out/harbor
python3.12 -m examples.receipts harbor "$D"
python3.12 -m agent_scorekit adapt harbor "$D/plan.json" "$D/mapping.json" "$D/trials.jsonl" --out "$D"
python3.12 -m agent_scorekit grade "$D/plan.json" "$D/receipts.jsonl" --oracle "$D/oracle.json" --artifacts "$D/artifacts.jsonl" --out "$D/verdicts.jsonl"
python3.12 -m agent_scorekit score "$D/plan.json" "$D/receipts.jsonl" "$D/verdicts.jsonl" --oracle "$D/oracle.json" --artifacts "$D/artifacts.jsonl" --out "$D"
```

The demonstrations deliberately supply overly optimistic upstream grades. Only the separate state checker can confer a state pass. Inspect `diagnostics.jsonl` for upstream counts, reward gaps and reservations. The normalized `receipts.jsonl` uses the [native schema](files.md). A runner projection can be valid and still lack enough measured evidence to score. A valid manifest, a shell flag and a loaded plugin never establish observed treatment by themselves.

### Explicit mapping

A mapping object requires `schema` of `g-harness/v1` or `harbor/v1`, `run_id`, `plan_sha256` and an array `entries`. The g-harness object additionally binds the canonical runner manifest with `manifest_sha256`. Require exactly one entry for every planned slot, a unique runner trial identifier and complete manifest coverage. Each entry specifies the following.

- `trial_id` matches the external trial ID. `slot` matches the generated local assignment. `slot_sha256` hashes the complete generated slot. `result_sha256` hashes the individual upstream object, or is null if no result arrived.
- `evidence` is null or an object containing `actor`, `observation`, `artifact_sha256` and `critical` as defined in [the receipt contract](files.md). A null observation prevents comparability. Never copy the intended configuration into observed evidence without a separate witness. An absent trial has null result hash and evidence and becomes an explicit missing slot.
- A g-harness entry specifies its `cell`. All repeats of an arm use one cell, and cells cannot cross arms. The optional `sidecars` object is an independent source hash `source_sha256` and a `models` array of disjoint auxiliary or shared charges. An empty array certifies observed absence of sidecar calls. Without this ledger the full component roster remains unknown.
- A Harbor entry specifies `trial_name` and `config_sha256`. Preserve distinct trial names. Bind the complete config object, including any opaque runner settings. Never follow a task URI or evaluate a config expression.

Use `harness_score.core.digest` as shown in the [file contract](files.md). Mapping entries remain local to the custodian. The adapter records a mapping fingerprint for reproducibility. Any change to the assignment, input, grader, receipt or outcome state requires a corresponding new analysis. Never merge independent study blocks.

## g-harness-evals subset

The projection follows the [trial contract](https://github.com/garrytan/g-harness-evals/blob/main/runner/contracts.ts) and the reviewed public revision `1c0492722074dc3dd3eb6cd490f433dcb9677433`. Use the fields below and remove unrelated upstream metadata before fingerprinting. The adapter rejects unsupported shapes.

| Object | Required projection |
| --- | --- |
| Planned manifest | `run_id`, `cells` containing `id`, `harness`, `model`, and `trials` containing `id`, `cell`, `task` |
| Trial JSONL | `trial_id`, `cell`, `task`, `harness`, `model`, `termination`, `grade`, boolean `consent_violation` and `cap_stop`, nullable `usage` and nullable integer `wall_ms` |
| Usage | `requests`, `failed`, `input_tokens`, `output_tokens`, `cached_tokens`, `usd`, `unpriced`, `by_model`. Optional `cache_write_tokens` and `usd_reserved`. The model map is keyed by model identifier and each entry has the same numeric fields without a nested map. Unpriced accepts a flag or a nonnegative count. |

Grades `pass`, `fail` and `n/a` are diagnostic. Map `completed` and `timeout` directly. Record `approval_stop`, `harness_error` and `model_error` as failed, `infra_error` as controller fault, `exam_fault` as verification fault and `request_cap` as budget stop. A cap flag also stops strict success. A consent violation is critical.

The [budget ledger](https://github.com/garrytan/g-harness-evals/blob/1c0492722074dc3dd3eb6cd490f433dcb9677433/runner/ledger/budget-ledger.ts#L2009-L2036) and [cost split](https://github.com/garrytan/g-harness-evals/blob/1c0492722074dc3dd3eb6cd490f433dcb9677433/scripts/anatomy/cost-split.ts#L123-L147) include cache reads and writes in input. With 100 input, 60 read, 10 written and 20 output, ordinary input is 30 and harness tokens are 120. Missing write counts leave ordinary input unknown. Reconcile the model counters. The [trial proxy](https://github.com/garrytan/g-harness-evals/blob/1c0492722074dc3dd3eb6cd490f433dcb9677433/runner/trial/proxy.ts#L251-L272) excludes sidecar calls from harness counts while the full meter includes their USD charge. Preserve the meter estimate once. Suppress unpriced totals. No invoice follows from the meter or a reservation.

## Harbor TrialResult v1 subset

Use one [trial result](https://github.com/harbor-framework/harbor/blob/v0.28.0/src/harbor/models/trial/result.py) projection per JSONL line. Version 1 accepts integer 1, string "1", or the omitted v1 default. Keep `id`, `trial_name`, `task_name`, nonempty `config`, `agent_info`, nullable `agent_result`, nullable `verifier_result` and nullable `exception_info`. The adapter checks reported task checksums and job IDs for consistency and uses both timestamps for elapsed time. It accepts source, trial URI, task ID, execution, environment setup, agent setup, verifier metadata and environment mode without dereferencing them. Source links are never opened.

Alternatively supply one [Harbor job directory](harbor.md#import-standard-harbor-job-history). A history import emits observations only and starts no trials. It checks available verifier files against the result. Use [sealed verification](harbor.md#preferred-offline-recheck) on an original Agent ScoreKit bundle. For a loaded Pi FreeHand treatment supply the per-entry [independent grant record](harbor.md#plugin-evidence).

- `agent_info` has `name`, optional `version` and optional `model_info` with `name` and optional `provider`. Verify supplied names and agent config against the planned arm. Without a confirmed model or attributable breakdown, suppress model totals.
- `agent_result` includes `n_input_tokens` and `n_output_tokens`, plus optional `n_cache_tokens`, `cost_usd`, `model_usage`, `metadata` and `additional_metrics`. Cached tokens are a subset of input. Read 100 input including 70 cache and 5 output as 105 tokens. Do not manufacture ordinary input or cache write counts. Cost is an estimate and billing remains null.
- `model_usage` can be a map by model or a list keyed by distinct `model_name`. Rows contain the same input and output counters, optional cache count, provider and cost. These components include subagents. Reconcile them with aggregate totals and count the components once. Undeclared models invalidate comparisons. A declared auxiliary roster without a breakdown leaves component coverage uncertain.
- If `step_results` contains multiple objects, retain the reported aggregate and breakdown as diagnostics only. Suppress ambiguous local consumption and estimates. A single-step projection uses the top-level result only.
- `verifier_result.rewards` is a nullable object of finite signed rewards or null entries. Preserve missing observations. No default grade is supplied. A false `reward_valid` without an exception marks a verification fault. Non-null `rollout_details` is outside this projection. For an exception, inspect only the supplied `exception_type`. Agent timeout and agent error are execution failures. Verifier timeout and verifier error are verification faults. Unknown exceptions are conservatively assigned to controller faults.

## Retrospective imports

`legacy FILE --sha256 HASH --out DIRECTORY` accepts the explicitly approved historical plugin export. Use separate FreeHand cohort/model panels and preserve unstarted and wrong-transport rows. Test correctness and scoped strict acceptance have different meanings. Sieve uses one cluster per event, length variants, label correctness and procedural success. Keep primary and auxiliary usage separate. Report matched primary-only subtotals as a secondary diagnostic. They cannot stand in for all-attempt system costs. Trimmer experiments and cache scenarios remain aggregate transfer checks. An optional `--cold-share` gives an illustrative mixture. The historical adapter strips filenames, source locations, task labels and free text. Original source digests are declarations. The pinned export alone cannot verify the original sessions.

`replay ARCHIVE --sha256 HASH --out DIRECTORY` accepts the retrospective five-arm Pi ZIP. It reads only `evidence/{plan,attempts,checks,replay-inputs,observed,no-observer}.jsonl`. It never extracts an archive or opens a source field. Duplicate or missing members, mismatched planned slots, invalid row references, changed versions, unknown actual facts, mismatched request totals, fabricated outcome eligibility and false measured-order claims are rejected. Input hashes bind exact line bytes. Each attempt references a line number in one of the two fixed summaries. Reconcile all lines once.

The composite slot binds study, variant, scenario, block, task cluster, pair, repeat, arm and fixed run position. Cross-check loaded revisions and actual context order against the plan and raw handler initials. The observer-off case retains null order. Only observed traces contribute to signed byte contrasts. The report prints both TF minus FT and FT minus TF. Positive values mean more bytes in the first named order. Report JSON and mock fetch body bytes separately. No observer-off sample augments the observed pass.

A handler that passed its activation check can remain idle. An ordinary Codex path or missing recall tool may silently bypass projection. A local-only feedback mode has no sent notes. A prepared note can recur in multiple requests. Group markers, projected text and exact restorations distinguish grouping from recovery. Scripted recall may add requests. A successful mechanism check can document any expected bypass. Retrospective checks cannot establish model performance, network savings, non-inferiority, real costs or an outcome frontier.

## Adding a runner

Start from `examples/receipts.py`. Publish an explicit projection of planned trials and normalized observed records, retain the upstream hash, reconcile every scheduled assignment and bind a separately witnessed configuration and outcome. Prefer producing native JSONL directly. If a new external shape needs a translator, add one bounded reader beside the existing adapters and test missing, duplicated, mismatched and interrupted trials plus cache and cost conventions. Reuse the same grader and scorer. Never interpret a source field as a filename or load a runner plugin.

The public `python3.12 -m examples.calibration` counterexample is isolated from study data. One reference observation has no price. Its independent quality survives while complete cost, index and full frontier remain unavailable. A distinct provider reference subtotal cannot fill the local gap.

## Preflight and cross-harness calibration

Run `python3.12 -m agent_scorekit bridge "$MATRIX" --sha256 "$MATRIX_SHA" --out .local/bridge` on a separately approved local ZIP and its externally supplied byte fingerprint. This bounded adapter reads only `design/plan.jsonl`, `design/rules.json`, the three JSONL members `plan`, `attempts`, `checks` under `calibration/flash/`, and `oracle/decision-cases.json`. It never loads a task, template, credential, session or executable from the archive.

- **Preflight.** Each `slot_id` is the exact composite of scenario, task, cache, repeat and arm. Verify unique slots, full per-pair arm sets, positions, reversed blocks and repeated arm order, task-to-cluster membership, input hash consistency, cache primers, explicit plugin sequence, profile and version. R, A and D are requested fixed-model panels with different candidate sets. N retains unbound native model, route and effort. S and C use separate same-build controls. X compares additional ordered profiles. No requested binding certifies observed compatibility. The rules file is inert. Report its diagnostic and confirmatory settings separately, including the one-sided family. The preflight does not evaluate a decision. The scorer separately computes the [three joint comparisons](design.md#using-both-interventions) on paired native evidence. A valid plan remains unauthorized with no prospective results.
- **Historical calibration.** Join the three records by identical `slot_id`. Validate one-to-one coverage, repeat reversal, prompt and starter digest consistency, deployed versions, independent patch checks, stop reason and inclusive input. Preserve the distinction between a verified patch and strict acceptance. Count all recorded costs including budget stops. Keep catalog and time-band estimates separate from the missing invoice, full operating cost and active time. Different tools and thinking settings, uncontrolled cache and an unobserved provider build prevent causal comparison. Original benchmark sources remain with their owner. Repeated digests establish consistency only.
- **Aggregate arithmetic.** The first synthetic factorial case exercises the same contrast, C/W, index and dominance functions. Validate both interactions, the TF minus FT order difference, costs, elapsed time, index and frontier against the declared expectations. No pair-level uncertainty can be recovered from totals.

`slots.jsonl` contains opaque assignment fingerprints and no observations. `attempts.jsonl` contains only historical rows. The report stores the two populations and the aggregate control separately. Match a custodian's original slot by computing `digest(original["slot_id"])` and comparing it with `slot_id_sha256` in the prospective ledger or `slot` in the historical ledger. Compare `digest(original)` to `plan_row_sha256` to reject substitutions. No original source path is read.

A later, independently authorized design needs a newly frozen native plan per homogeneous intervention, host version, route and cache condition. Bind actual model snapshots, profiles, treatment checks, input and oracle hashes, prices and metering before collection. Use the native planned slot IDs and retain a separate one-to-one mapping to original IDs only where the entire identity, including measured execution position, agrees. Different allocation orders or statistical rules require a new design. Never relabel existing observations to match a regenerated slot. Feed later explicitly supplied records through `validate`, independent `grade` and `score` as documented in [the file contract](files.md). This command cannot authorize work or convert a plan into trial evidence.

## Release-specific plan and synthetic protocol checks

```sh
python3.12 -m agent_scorekit bridge "$CURRENT" --study freehand-0.2 --sha256 "$CURRENT_SHA" --out .local/current
python3.12 -m agent_scorekit pilot "$CURRENT" --sha256 "$CURRENT_SHA" --gain "$GAIN_A" --gain "$GAIN_B" --loss "$LOSS" --cold-loss "$COLD_LOSS" --out .local/pilot
python3.12 -m unittest tests.test_bridge tests.test_pilot -v
```

Set `CURRENT` to the approved study ZIP and `CURRENT_SHA` to its independently retained byte fingerprint. The versioned bridge reads just `freehand-0.2/plan.jsonl` and `freehand-0.2/profiles.json`. The default `--study design` uses the other namespace and its separate calibration. Do not use a common output directory or combine these studies.

The release check requires inactive authorization and zero approved spend. It cross-checks complete roster, task scope, cache and repeat assignments, reversal, ordered plugin revisions, product versions, tool profiles, requested grants and transport-related flags. R includes the five primary Pi arms, conditional other hosts and the F-local, TF-local and FT-local controls. X additionally crosses optional text projection. A requires distinct SDK and Trimmer SSE evidence. D uses local statistics on Chat. N requires interactive confirmation and leaves the actual route unbound. Configured grants establish no activation, order or feedback delivery.

The `pilot` command never creates attempts. Use the two task names from one shared cluster for `GAIN_A` and `GAIN_B`, a different single-task cluster for `LOSS` and another for `COLD_LOSS`. The named gains fail P only, the loss fails TF only and the cold loss fails TF only in cold assignments. Both pass elsewhere. The source layout must already pass release preflight. Pair P and TF within study and pair ID. Both cache levels and both repeats are required for each task. The command reports the equal-assignment counts, equal-cluster estimate, cache sensitivity, leave-one-cluster-out changes and the 95% diagnostic interval. Each shared cluster has one vote split evenly across its tasks, caches and repeats. The bootstrap uses one pooled stratum and 10,000 draws with seed 20261212. Each row in `draws.jsonl` preserves a draw ID and the cluster multiplicities in the declared order. The separate schedule seed controls launch positions only.

For the bounded grader regression the command also reads `design/rules.json`, `protocol.md`, `freehand-0.2.md`, `oracle/answers.json`, `oracle/grader-cases.jsonl`, `fixtures/dispatch.json` and `oracle/dispatch.expected.json` from the same pinned ZIP. Text references in these cases select only one of two fixed, already loaded example objects. No dynamic opening, extraction or code execution occurs. The checker independently derives the routing change, verifies nested state, validates strict JSON, intermediate turns, tool scope, recorded writes, launch integrity, required boundaries and termination. It computes each verdict before comparing to the supplied label. A mismatch returns exit status 1. The checks establish agreement on the declared examples only. They cannot recover an unrecorded transient write, reconstruct autonomous reasoning or validate a live campaign. The output records opaque case and slot digests without storing answers.

## Read-only Codex turn supervision

`runners.codex_turn.NativeSession` consumes the 0.177.3 app-server stdio protocol. The caller supplies a private, already authorized thread with experimental raw events, a bounded pipe, an absolute monotonic deadline, a durable event sink, an admission check and a single read-only operation. No provider client, credentials or launch command lives in this module. Use one instance per isolated session. Close the process group on any exception. Fence the assignment before the first turn and never reconstruct its execution from an interrupted trace.

A retry announcement leaves the turn active unless a safety condition intervenes. The consumer sends one start per turn. It associates tool requests with the original namespace, declared call and subsequent receipt. It rejects duplicate calls, stale turns, unexpected capabilities, unsafe account changes and ambiguous further effects. A successful answer requires a matching completed turn and a new receipt after any tool use. The caller grades the answer independently.

The error projection retains only phase, category, documented code, optional typed HTTP status, correlation digest, terminal state and bounded counters. The caller adds monotonic elapsed time. Raw completion usage is inclusive of cache and reasoning. Cumulative thread counters contribute no additional usage. Missing values stay null. A retry notification cannot establish a second send. A recovered native completion cannot establish the provider's hidden attempt count or its backoff.

The conservative product stops are 4,096 observed output tokens, four response or recovery reservations per turn and twelve per session. They supplement the caller's time and spending controls. They cannot certify a native pre-dispatch output limit or parity with an SDK transport. The adapter has no external retry loop.

Run `python3.12 -m unittest tests.test_codex_turn` for finite, credential-free transcripts. No trial, network or host process is started.

## Whole-read feedback

The Pi observer in `runners/read_feedback.mjs` records categories at declaration and effective tool result separately. A raw omitted or null field can qualify only when the successful read actually runs without pagination. The observer compares the final unsigned text with the scoped source in memory, checks the structured result and records only flags and digests. It preserves the order declared by the assistant. A batch whose last tool is a page, a failed read or an edit cannot transfer eligibility to an earlier whole read.

Use `runners.read_feedback.assess` outside the measured host. It recomputes eligibility from the independent flags, checks the grant and binds each prepared note to its call, serialized output and wire digest. A response must match the request position, body, encoded bytes, model and byte count. Multiple copies can share one preparation. Missing receipts stay unknown. Functional grading remains independent.

Run `node --test tests/test_read_feedback.mjs` and `python3.12 -m unittest tests.test_read_feedback` for local observer and negative grading controls. Both use synthetic data only.
