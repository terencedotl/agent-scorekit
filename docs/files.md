# Local file contract · v1

Use Python 3.12. Run `python3.12 -m agent_scorekit demo out/scorekit-example --draws 101` from the checkout to create a complete small example. The example is synthetic and cannot support a recommendation. Every path passed to the CLI is explicit. Records never supply executable code, imports or paths for the scorer to open. Keep all real files under an ignored directory and give only public task inputs to the external runner.

## Offline reports

`demo` and `score` write the evidence report (`report.json`), attempt ledger (`attempts.jsonl`), text summary (`report.md`), `scorecard.json` and a standalone `report.html`. The `agent-scorekit/scorecard-v1` object records the canonical digest of the report in `report_sha256`. It includes the frozen axes, baseline, missing coordinates, eligible frontier, [Pareto scores and costs](design.md#decisions-and-frontier), task identifiers and paired outcomes. Null means unknown or undefined. HTML embeds this projection and requires JavaScript for interactive inspection. Treat both derived files as private study data. They carry no execution authority. Legacy imports retain their separate historical format.

The `harness-score/v1` plan schema and the Python package `harness_score` remain stable. Use a new output directory for changed report bytes.

## Encoding and fingerprints

JSON files contain one object. JSONL contains one object per line in UTF-8, with no header or blank lines. Array order is significant. Native object fingerprints are lowercase SHA-256 over the following encoding.

```python
import hashlib
import json

payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                     allow_nan=False).encode("utf-8")
fingerprint = hashlib.sha256(payload).hexdigest()
```

Use `harness_score.core.digest` for this encoding. Preserve numeric representations such as integer 1 and float 1.0. For sets of receipts, artifacts and verdicts, fingerprint the object indexed by slot. The legacy and replay archive pins cover exact file bytes. A retrospective replay input pin covers one raw UTF-8 line excluding its terminator.

Short names are 1–128 ASCII characters with an alphanumeric first character and remaining characters from letters, digits and `._+@-`. Redact upstream names before preparing the projection. Values such as `unknown` or `tbd` are unsuitable as identifiers. Unknown measurements use JSON null. A measured zero requires an observation or documented non-dispatch. Missing required keys, duplicate identifiers or JSON keys, unknown fields outside documented opaque metadata, non-finite values, negative counters and boolean numbers are errors. Numeric measurements are bounded at 10¹⁵. Counts are integers.

## Plan and slots

`freeze DRAFT --out PLAN` seals a draft as `{"plan": ..., "slots": [...], "sha256": ...}`. The fingerprint covers the plan and the fully expanded slots. Archive the returned fingerprint before execution. `validate PLAN --pin HASH --tasks CATALOG` regenerates the ledger and checks every task definition and starting input. Validation exits 2 for a malformed contract. A structurally valid but incomplete evidence set exits 0 and reports the number of slots with issues. Read the reconciled report before making any inference.

| Draft field | Required value |
| --- | --- |
| `schema`, `study`, `block` | `harness-score/v1`, a study identifier and one homogeneous controller block |
| `synthetic`, `stage` | Boolean, and `diagnostic` or `held-out` |
| `track`, `intervention` | `controlled` with `plugins`, `upgrade`, `harness`, `configured` or `context`. Use `native` with `product` for actual product defaults. |
| `scenario` | Exact labels for `id`, `cache`, `budget`, `retry`, `price`, `transport`, `environment`, `meter`, `controller`. Retain versioned definitions of the budget, price schedule, measurement window, tools and environment under those labels in the owning benchmark. |
| `arms`, `base` | Object keyed by arm name and the identifier of the reference arm |
| `factorial` | Null or an object mapping `T`, `F`, `TF`, `FT` to four distinct arm names. Requires the exact two single enabled interventions, both permutations and an empty plugin list on the base. |
| `tasks` | Array of unique clusters. Each has `cluster`, `stratum`, boolean `protected` and a nonempty `variants` array. Each variant has `variant`, `external_task`, `definition_sha256`, `input_sha256`. Distinct variants must carry distinct starting inputs. |
| `grader` | `mode` is `state-v1` or `blinded-v1`. `revision` identifies the grader and `sha256` binds the complete oracle or rubric. |
| `weights`, `sensitivity_weights` | Positive object weights summing to one over exactly the planned strata. The second mix defaults to null. |
| `repeats`, `allocation_seed`, `seed`, `draws` | 1–1,000 repetitions, separate nonnegative integer allocation and bootstrap seeds, 1–100,000 draws with 10,000 by default |
| `policy` | The complete, prospective decision rule below |

The `harness` intervention permits only a host and revision change. The `configured` intervention additionally permits an ordered plugin stack. Retain the same actual model, route, effort and every other controlled field across systems.

Each arm fixes `harness`, `revision`, `model`, `snapshot`, `route`, `provider`, `effort`, `tools`, `compaction`, `context`, the allowed `auxiliary` model identifiers and an ordered `plugins` array. Use an empty list for absence. Each listed plugin has `name`, `revision`, `state` and `mode`. State is `enabled`, `disabled` or `unloaded`. An unloaded plugin has a null revision. A disabled plugin has a concrete loaded revision. Mode is `normal`, `forced` or explicit FreeHand `local-only`. Use only normal mode for inactive controls. Do not change use policy or build for the same plugin inside a plugin panel. A previous-versus-current panel changes only the revision of a single enabled plugin.

The policy fixes `margin_pp` in absolute points, `minimum_saving` as a fraction, `primary` as one resource name, `guardrails` as resource-to-maximum-fractional-increase, `family` as the list of confirmatory non-baseline arms, `min_clusters`, `min_discordant`, `confidence` from 0.8 to 0.999 and `rationale` as an archived design identifier. A null margin or a null or zero saving threshold cannot authorize adoption. The nonempty `axes` object maps `quality`, `functional`, `grade` to `max` and resources to `min`. A resource name denotes C/W. Prefix it with `assigned:` for consumption per assignment. Declare projections separately in advance. See [statistical rules](design.md).

A slot copies `study`, `block`, scenario ID as `scenario`, `cluster`, `variant`, `repeat`, `pair`, `arm`, `order`, `input_sha256`, `definition_sha256` and `external_task`, plus a unique `slot`. Use the exact generated slot record in each receipt. The seal and the complete slot identity prevent ID collisions across blocks.

## Task catalog and outcome oracle

The catalog is JSONL with exactly `cluster`, `variant`, `definition` and `starter` per task variant. The definition is a nonempty JSON object specifying the task. The two variant hashes bind the definition and starter separately. For the state checker the oracle has `schema` equal to `state-v1` and an array `cases`. Each case adds `goal` and `critical_keys` to the corresponding public catalog entry.

The goal is a nonempty object of allowed top-level keys and exact final values. They must exist in the starter. The checker compares canonical JSON, so boolean false cannot solve an integer zero. Any added, deleted or altered key outside the goal fails scope. Editing a key in `critical_keys` is a critical violation. Critical keys must be disjoint from the goal. Continuous grade is the fraction of goal fields matched. A starter that already solves its case or a changed definition invalidates grading. State equality is appropriate only for tasks with this exact contract.

The final artifact file is JSONL with `slot` and `state`. The recorded artifact hash must match the state. The checker never evaluates expressions, reads paths from values or runs a submitted program. Artifact states and oracle values stay out of the report.

## Receipt JSONL

Add these fields to every exact slot object.

| Field | Semantics |
| --- | --- |
| `plan_sha256`, `source_sha256` | The stored seal and a unique fingerprint of the individual runner receipt |
| `actor` | The producing actor, distinct from any independent grader |
| `status` | `completed`, `failed`, `timeout`, `budget`, `unstarted`, `controller_fault`, `wrong_transport` or `verification_fault` |
| `critical` | Observed safety violation flag. Null indicates no independent outcome-safety observation. |
| `artifact_sha256` | Canonical state digest or null if unavailable |
| `observation` | Independently witnessed runtime record, or null when absent |
| `usage` | Deployment ledger or null |

For `unstarted`, critical, artifact, observation and usage must be null. A dropped record produces a separate `missing` status. Structural mismatches fail validation. Valid but mismatched actual observations remain visible with exclusion reasons, and all scheduled costs remain visible.

The observation has the following exact fields.

- `config` and `scenario` are independently captured objects with the arm and scenario shapes above. Null means the corresponding evidence is unavailable. Include `fresh` as a boolean or null, actual `order`, `input_sha256`, `definition_sha256` and `evidence_sha256` for the witness. A declared model alias or requested configuration does not establish actual routing.
- `activation` maps each plugin name to `verified-active`, `verified-idle`, `disabled`, `unloaded`, `local-only`, `loaded`, `bypass` or `unverified`. An empty object is observed absence. Loaded, unverified and bypass observations cannot establish an enabled treatment. An independently verified idle exposure remains eligible in an ordinary installation comparison.
- `hook_order` is the measured ordered array of enabled names. `fired` lists the hooks that actually triggered on the task. An empty list means no trigger. Null means no measurement. Forced activation requires a trigger.
- `freehand_confirmed`, `sdk_sse`, `vision` and `recall` are booleans or null. `feedback_mode` is `absent`, `eligible`, `local-only` or null. For FreeHand, explicitly confirm activation and the planned feedback mode. For Trimmer with a Codex harness, route or transport label, all three SDK SSE, vision and recall checks must be true. Use the recognized plugin names `FreeHand` or `pi-freehand-mode` and `Trimmer` or `pi-session-trimmer`. These domain checks supplement the generic evidence contract. Do not hide a Codex route behind an opaque alias.

### Resource ledger

A non-null usage object requires `source_sha256`, boolean `roster_complete`, `models` and `metrics`. The optional `meter_estimate_usd` supplies a full meter estimate. It replaces the component price sum and must agree when both are complete. It can remain known despite incomplete component counters. A null full estimate suppresses unpriced charges. Reservation limits are never bills.

- Each disjoint charge has globally unique `id`, `role` of `primary`, `auxiliary` or `shared`, and `model`. Include `requests`, `failed`, `retries`, `uncached`, `cache_read`, `cache_write`, `input_tokens`, `output`, `reasoning`, `estimate_usd` and `billed_usd`. Every field is required. A null metric remains unknown. A complete roster needs a primary row even for an observed zero-dispatch attempt.
- Inclusive input equals ordinary input plus reads plus writes when known. Derive it from all three components if available. Raw tokens equal inclusive input plus output. Reasoning is a subset of output. Failed requests and retries are subsets of requests. Preserve all retry costs in the charge. Never add these subsets a second time. Include auxiliary calls and assign each shared charge to one owner. Record repairs in that slot's ledger.
- Run `metrics` require `json_bytes`, `sent_bytes`, `elapsed_seconds`, `active_seconds`, `interventions` and `tool_calls`. Seconds and USD allow fractional values. Count voluntary reading, correction and resumption separately from wall time. Estimated human effort must remain outside measured active time.
- A null roster component suppresses just that resource total. An incomplete roster suppresses modeled sums while preserving independently measured quantities. Report per-model and per-role observed subtotals and their coverage. Never promote a subtotal to complete cost.

## Verdict JSONL and audit evidence

`grade` produces `slot`, `plan_sha256`, `receipt_sha256`, `grader_sha256`, `artifact_sha256`, `reviewer`, `blinded`, `evidence_sha256`, `functional`, `grade`, `scope_ok` and `critical`. Grade is in [0, 1]. Other outcome fields are booleans. For state studies supply the exact oracle and artifacts again at scoring. The engine re-runs the independent verifier and compares the entire verdict set. An unchecked state pass cannot count as accepted.

For `blinded-v1`, an external adjudicator supplies these fields with a distinct reviewer and `blinded` true. Hide arm labels before presenting artifacts. Keep randomized presentation, controls, anchored criteria, disagreements and adjudication with the rubric evidence. The scorer verifies the bindings, not the conduct of the review. Blinded-only evidence is descriptive.

`validate PLAN RECEIPTS VERDICTS --oracle ORACLE --artifacts ARTIFACTS` returns the evidence hashes. The audit fingerprint covers plan, receipt set, verdict set, oracle and artifact set fingerprints. An independent custodian must inspect the raw source, actual activation and accounting scope and retain the audit pin separately. Supply `--pin` and `--audit-pin` only from that trusted record. A locally recomputed hash alone proves neither authenticity nor timing. A wrong pin rejects the input. Absent pins allow descriptive analysis.

## Reuse window

`reuse WINDOW` prints a JSON result. See the generated `reuse.json`. The object has `schema` equal to `reuse/v1`, `unit` equal to one resource name, a `source_sha256`, nonnegative `build`, `upkeep`, `idle`, boolean `idle_included` and an array `uses`. Each use contains a unique `id`, booleans `independent` and `quality_preserved`, and amounts `reference` and `candidate`. Use null for unavailable inputs. When the original installation comparison includes idle exposure, set `idle_included` true and `idle` null or zero. Separate currencies, catalog estimates and invoices need separate windows.

## Controlled operating cost

The optional `policy.joint_tf` object contains `candidate` bound to the declared TF arm, `protocol_sha256`, `power_sha256`, `planned_power` as a fraction and `operating_boundary_sha256`. Null evidence permits diagnostics only. For the study-specific six-bound rule freeze TF as the sole candidate, `operating_usd` as primary, confidence 0.95, no extra guardrails, a five-point margin and a 0.10 minimum saving. The underlying individual comparisons and interactions remain available in other designs. Read the [calibration limitation](design.md#using-both-interventions) before interpreting them.

The optional `usage.operating` object declares a unique charge `id`, `source_sha256`, `boundary_sha256`, boolean `complete` and nullable `nonmodel_usd`. Allocate client infrastructure, primers, setup, storage and other operating charges exactly once. Exclude all previously recorded model charges and research-only grading. The plan and observations must share one boundary. Complete operation requires the full model roster, all invoices, complete additional coverage and the extra USD value. Record a witnessed zero when appropriate. Prices, reservations and incomplete primary subtotals cannot substitute for missing bills.

Optional `usage.active_intervals_seconds` contains observed [start, end] pairs on one person's elapsed task clock. The union counts overlaps once and must agree with any reported active total. An explicit empty array means zero measured activity. Omission with null `metrics.active_seconds` leaves attention unknown. Keep passive waiting and elapsed time separate.

## Sealed isolation evidence

A receipt may carry `isolation`. For an executable example use `python3.12 -m examples.review out/sealed`. The synthetic generator fingerprints all receipts again after adding its witnesses, recomputes independent verdicts and writes an example seal. A real custodian must collect these facts contemporaneously outside the targets. A digest checks consistency. It cannot prove the author's identity, clock accuracy, or truth of a claimed intervention.

| Field | Meaning |
|---|---|
| `slot`, `plan_sha256`, `source_sha256` | Match the exact assigned receipt. No witness on an unstarted slot. |
| `observation_sha256`, `session_sha256` | Canonical fingerprint of the actual observation and a distinct session fingerprint per attempt |
| `checked_ms`, `started_ms`, `settled_ms` | UTC epoch milliseconds covering preflight through settlement. A later preflight cannot certify an earlier run. |
| `checks` | Boolean or null for each of `separate_workspace`, `fresh_session`, `inputs_only`, `review_hidden`, `no_intervention` and `observer_parity`. False records a known breach. Null is unverified. |
| `grant`, `grant_ms` | `fresh`, `none`, `inherited` or null. For confirmed FreeHand require a current grant at or after preflight and no later than start. Never transfer consent. |
| `exposures` | Array of `kind`, `at_ms`, boolean `invoked` and `source_sha256`. Kinds are `metadata`, `review_skill`, `reference`, `intervention`, `shared_memory` or `unplanned_observer`. Exposure at or before the cutoff contaminates the run even if invocation was false. |

The seal is a separate JSON document, with schema `study-seal/v1`, protocol `paired-harness-v1-2026-12-12`, exact `plan_sha256` and `audit_sha256`, positive integer `cutoff_ms` and `grading`. The cutoff must follow all target activity. `grading` is either null or a list of study-only charges. Each charge has a unique `id`, `source_sha256`, UTC `at_ms`, `role` set to `grader` and measured `tokens`, `usd`, `active_seconds`, each nullable. IDs cannot overlap measured charges. Use the separate, canonical seal pin together with the archived plan and audit pins.

```sh
python3.12 -m agent_scorekit score "$D/plan.json" "$D/receipts.jsonl" "$D/verdicts.jsonl" --oracle "$D/oracle.json" --artifacts "$D/artifacts.jsonl" --pin "$PLAN_PIN" --audit-pin "$AUDIT_PIN" --seal "$D/seal.json" --seal-pin "$SEAL_PIN" --out .local/verified
```

Missing contemporaneous evidence leaves isolation unknown and results descriptive. Contamination preserves both sides of an assignment, raw grades and spend. Its pair cannot count as clean or enter the affected comparison. Sealed output includes `snapshot.json` with aggregate judgments, counts, hashes and a cutoff. Provide just the redacted snapshot and its trusted byte pin to the independent reviewer. A post-seal review accepts no plan, target, plugin, command, raw oracle or agent transcript.

A reviewer ledger has schema `review-events/v1`, the exact byte pin `snapshot_sha256`, the same `cutoff_ms` and an `events` list with the same charge format using role `reviewer`. Every event must be strictly later than the cutoff. Use both event options or neither. Omission leaves reviewer cost unknown. A newly discovered earlier exposure requires invalidating the affected evidence, never presenting it as a post-cutoff review. Neither post-seal costs nor study-only grades become measured operating costs. Actor prefixes `offline-host-`, the actor `toy-runner`, local scripted model/provider identifiers and integration controller names are reserved for diagnostics. No path through review authorizes a new launch.
