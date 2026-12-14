# External agent adapters

The file-only scorer and the optional host checks have separate entry points. A local checkout needs only CPython 3.12 for scoring, offline examples, configuration export and synthetic tests. These operations never start an agent. Do not install the scoring Skill, reviewer material, oracle, reference state or measurement code in a target.

The [optional Harbor backend](harbor.md) has its own task selection, approval, real trial sandbox and sealed recheck. Start a [fresh comparison](harbor.md#plan-a-fresh-comparison) with manifest-free preflight. Keep existing selections and direct launches on their original paths. The inert agent fragments below are separate configuration references.

## Export executor fragments

```sh
python3.12 -m runners bindings --out out/bindings
python3.12 -m unittest tests.test_launch.LaunchTests.test_inert_agents -v
```

The export writes an inert capability catalog and two JSON fragments. Each fragment has an `agents` list with a version pin in `kwargs.version` as required by the [Harbor agent configuration](https://github.com/harbor-framework/harbor/blob/v0.28.0/src/harbor/models/trial/config.py#L66-L168). Select the required entry in an independently prepared executor environment. No job, task, environment, provider URL, account, secret, model or automatic dispatch is included. The test checks the exported shape and fixed command text without importing or launching any upstream project.

| System | Executor binding | Locally exercised scope |
|---|---|---|
| Pi 1.10.0 | `harbor-agents.json` names `pi`. Use the separate SDK client for explicit treatment releases. | Direct SDK, isolated native tools, two local provider types |
| Codex 0.177.3 | `harbor-agents.json` names `codex`. Direct client uses `codex app-server --stdio`. | Direct app-server and native file change via a loopback fixture |
| MiniMax Code 0.8.8 | `harbor-agents.json` names `mcode`. The documented one-turn entry is `mcode exec --output-format stream-json --input - --input-format json`. | Configuration and historical receipts only |
| oh-my-pi 19.5.1 | `frontier-agents.json` selects CommandAgent and `omp --print --mode json`. | Configuration only |
| DSH 0.2.2-rc.5 | `frontier-agents.json` selects CommandAgent and `dsh --profile headless --json`. | Configuration only |

The native fragment targets [Harbor v0.28.0](https://github.com/harbor-framework/harbor/tree/v0.28.0/src/harbor/agents/installed). Its [Pi launch](https://github.com/harbor-framework/harbor/blob/v0.28.0/src/harbor/agents/installed/pi.py#L510-L574) uses print and JSON. The [option schema](https://github.com/harbor-framework/harbor/blob/v0.28.0/src/harbor/agents/options.py#L50-L90) and [flag compiler](https://github.com/harbor-framework/harbor/blob/v0.28.0/src/harbor/agents/installed/base.py#L883-L903) do not expose arbitrary Pi plugin paths or grants at the reviewed releases. Treat the stock Pi entry as unverified for these treatments. Do not turn a requested flag into evidence of activation. DSH's [native adapter](https://github.com/harbor-framework/harbor/commit/49eae778380cee95ce66a8e3ba70d8ae927b0a01) appears on [a later revision](https://github.com/harbor-framework/harbor/tree/4b96d183825f9fdf58cb3d0130ed8d3eaf56f905/src/harbor/agents/installed) as `deepseek-harness`. The v0.28.0 fragment omits DSH and oh-my-pi.

The [CommandAgent contract](https://github.com/frontier-harness-eval/eval/blob/84a29789534af5b316df642be279c23c84caa2e4/adapters/command_agent.py#L20-L79) and [suite](https://github.com/frontier-harness-eval/eval/blob/84a29789534af5b316df642be279c23c84caa2e4/suites/baseten-eval.json) are the basis of the other fragment. Both `kwargs.install` and `kwargs.run` are arrays of fixed command lines. The install step only checks executable presence. The executor supplies `INSTRUCTION_FILE`. DSH reads that quoted file on stdin after `-- -`. The oh-my-pi fragment preserves trailing newlines and passes a single quoted text argument after `--`. No task text becomes shell code. The external image owner must verify package versions, fixed profile, isolated tools, local provider, prompt size and outbound denial before setting the explicit guard `HARNESS_OFFLINE_ONLY=1`. The guard is an opt-in check only. The fragments have not been validated by running Harbor, FrontierHarness or the three configuration-only hosts. They provide no containment. Never connect an unbound fragment to a job.

A MiniMax failure event may arrive in a successful iterator. Require terminal success and process exit. An oh-my-pi acknowledgment or synchronous command cannot prove task completion. DSH needs a successful final reason, child settlement where relevant, exit status and independent request coverage. Record discarded attempts, tool failures and any provider composition changes. A launch, a valid task outcome and a qualified comparison are separate claims. Feed verified receipts through the [file adapters](adapters.md).

## Verify two real hosts locally

Run only as an explicitly authorized diagnostic. The supported setup uses macOS with `/usr/bin/sandbox-exec`, CPython 3.12, Node 24, the managed Pi 1.10.0 installation with both SDK packages, and Codex CLI 0.177.3 on PATH outside this checkout. No dependencies are fetched. A missing runtime or containment check blocks the affected launch. Use a fresh destination for each launch.

```sh
python3.12 -m runners hosts --out out/hosts
python3.12 -m runners verify out/hosts
python3.12 -m unittest runners.acceptance -v
```

The first command uses two fresh workspaces and the same public route task. The Pi SDK uses a native write tool against a scripted in-memory provider. Codex uses [a local Responses fixture](https://github.com/openai/codex/blob/rust-v0.177.3/sdk/python/tests/app_server_harness.py#L249-L264), a native patch and a same-thread terminal turn. Its catalog label `gpt-5.5` selects a tool contract. No such model serves responses. Pi uses zero network requests. Codex makes two unauthenticated local HTTP requests during normal completion. macOS denies external connections, allowing Codex only the selected IPv4 loopback port. A preflight tests denial of access to a protected sibling, socket binding and another port. Both hosts run without inherited credentials, shell access or reviewer files. The supervisor stages a verified unsolved workspace and checks the resulting state. The provider prescribes operations without writing files. The host performs the edit. A workspace hash detects extra files and changes outside the target. This controlled exercise cannot attest all transient effects in a general-purpose environment.

Inspect `launches.jsonl`, `receipts.jsonl`, `verdicts.jsonl`, `attempts.jsonl`, `report.md` and the sealed aggregate `snapshot.json`. Digests bind input, workspace, sessions, tool events, terminal, timing and final state. Verification rereads stored files and checks the scored report with zero new launches. The explicit integration tests also stall both providers to prove deadline enforcement. Normal launch timeout is 15 seconds. The native smoke test has no installed treatment in its disposable homes. Token usage, human timing and bills are unknown. The fixture is ineligible for live ranking.

## Measure an explicitly authorized Pi release

Use only independently trusted repositories, full 40-hex commit IDs and supplied content pins. Each SHA-256 is the [canonical fingerprint](files.md#encoding-and-fingerprints) of a mapping from `package.json` and top-level `src/*.ts` names to lowercase SHA-256 digests of their exact Git blob bytes. The client verifies repository root, release identity, version, regular-file layout, entry point, object identities and content pin before staging a private temporary copy. It neither installs extensions nor follows paths from a plan. The scoring process never imports this code. The opt-in host command executes the explicitly selected treatment code in its disposable Pi environment. Do not use untrusted repositories. Never put source copies or real run outputs in Git.

```sh
python3.12 -m runners pi --freehand "$FREEHAND" 0.2.0 "$FH_REF" "$FH_SHA" --trimmer "$TRIMMER" 1.2.1 "$T_REF" "$T_SHA" --out .local/pi-release
python3.12 -m runners pi --freehand "$FREEHAND" 0.2.0 "$FH_REF" "$FH_SHA" --arm F --mode rpc --freehand-mode=feedback:openai/gpt-6.2-sol --out .local/pi-target
python3.12 -m runners pi --freehand "$FREEHAND" 0.2.0 "$FH_REF" "$FH_SHA" --arm F --mode rpc --route chat --freehand-mode=on --out .local/pi-chat
```

The full suite uses a fixed synthetic image, a second routing task, SDK 1.10.0 and script-only provider responses. The two grant modes use the same Responses serializer, catalog label, high effort setting, enabled tools and action sequence within each comparison. The caller provides explicit extension paths with discovery disabled, then sets the registered flag before the first JSON or RPC binding. This follows the upstream [explicit-path option](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/cli/args.ts#L294-L304) and [extension flag forwarding](https://github.com/earendil-works/pi/blob/v1.10.0/packages/coding-agent/src/main.ts#L827-L832). The SDK client does not install an evaluator extension. It observes invocation of existing context handlers externally and repeats both orders without instrumentation. Unobserved order remains null.

- P loads neither plugin. T enables the Trimmer image reference and recall tool. F enables FreeHand. TF and FT supply those paths in opposite order. Only the matched RPC slots enter the independent task score. Separate negative probes test disabled and omitted authorization, wrong provider or model, idle feedback and unsupported transport. Omitting Trimmer selects only the P and F comparison.
- `--arm` runs one challenge. Use `--mode json` or `--mode rpc`. Omit the grant to test no activation, use `off` for explicit disablement, `on` for local statistics, or `feedback:openai/gpt-6.2-sol` for the exact controlled alias. `--route idle` checks an eligible grant without a read trigger. `--route chat` accepts local-only F on a DeepSeek Chat fixture. `--route unsupported` is F-only and uses the Codex WebSocket descriptor with no client connection. The precise negative grant is `feedback:openai-codex/gpt-6.3-astra`. No TUI or subscription route is exercised.
- `checks.jsonl` records requested grants, load order, observed hooks, `pi-freehand.mode` and `pi-freehand.run` fields, shortened guidance, prepared counts, payload notes and exact copies. The controlled provider replaces fetch in memory after the real serializer runs. A non-secret sentinel permits client construction. The observer matches the read result plus the exact meter text at that boundary. A prepared note can appear in several requests. The unsupported fallback has no measured final request body, so copies remain null.
- `feedback.json` compares same-route serialized bytes against the matching local controls. A route mismatch, missing order or missing body observation suppresses the delta. Recovery compares exact synthetic image content in subsequent tool output. Script-prescribed recall does not demonstrate autonomous discovery. No local response, request body or reserialization establishes provider receipt, calibrated token costs, outcome generalization or equivalence.
