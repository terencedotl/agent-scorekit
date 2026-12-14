"""Five bounded launch bindings and the single-turn route-edit smoke case."""

import hashlib
import json
import re
from pathlib import Path

from harness_score.core import array, boolean, canonical, digest, fields, number, parse, require, tag
from harness_score.fixtures import proposal
from harness_score.study import freeze

from .isolation import CODEX_VERSION, PI_VERSION, fingerprint

BINDINGS = {
    "Pi": {"harbor": "pi", "entry": "createAgentSession", "terminal": "agent_settled",
           "support": "local-faux-sdk", "revision": PI_VERSION},
    "Codex": {"harbor": "codex", "entry": "codex app-server --stdio", "terminal": "turn/completed",
              "support": "loopback-app-server", "revision": CODEX_VERSION},
    "MiniMax-Code": {"harbor": "mcode", "entry": "mcode exec --output-format stream-json --input - --input-format json",
                     "terminal": "successful final result and exit", "support": "configuration-only",
                     "revision": "0.8.8"},
    "oh-my-pi": {"harbor": None, "entry": "omp --print --mode json", "terminal": "settled prompt result and exit",
                 "command_agent": "adapters.command_agent:CommandAgent", "support": "configuration-only",
                 "revision": "19.5.1"},
    "DSH": {"harbor": None, "harbor_main": "deepseek-harness", "entry": "dsh --profile headless --json",
            "command_agent": "adapters.command_agent:CommandAgent",
            "terminal": "completed final reason and exit", "support": "configuration-only",
            "revision": "0.2.2-rc.5"},
}
TOOLS = {"Pi": ["write"], "Codex": ["apply_patch", "tool_search", "view_image"]}
PROVIDERS = {"Pi": "local-faux", "Codex": "offline"}
EVENTS = {"Pi": ["agent_start", "write", "agent_end", "agent_settled"],
          "Codex": ["thread/started", "turn/started", "userMessage", "fileChange", "agentMessage", "turn/completed"]}
PI_SCRIPT = Path(__file__).with_name("pi.mjs")
DUMMY = "route-script-v1"
DEADLINE = 15
CONTROLLER = "offline-host-v1"


def bindings():
    """Export inert settings and limitations without implying a product was launched."""
    return {"schema": "offline-bindings/v1", "harbor_version": "0.28.0",
            "harbor_main_revision": "4b96d183825f9fdf58cb3d0130ed8d3eaf56f905",
            "frontier_revision": "84a29789534af5b316df642be279c23c84caa2e4",
            "hosts": BINDINGS, "live_authorized": False, "new_launches": 0,
            "configuration_only": sorted(fragments()),
            "pi_release": {"command": "python3.12 -m runners pi", "explicit_pins_required": True,
                           "arms": ["P", "T", "F", "TF", "FT"], "live_authorized": False},
            "pi_smoke": [{"hooks": list(order), "supported": supported("Pi", order)} for order in
                         ((), ("Trimmer",), ("FreeHand",), ("Trimmer", "FreeHand"), ("FreeHand", "Trimmer"))]}


def fragments():
    """Export inert agent lists for pinned Harbor and pre-provisioned CommandAgent images."""
    native = [{"name": BINDINGS[h]["harbor"], "kwargs": {"version": BINDINGS[h]["revision"]}}
              for h in ("Pi", "Codex", "MiniMax-Code")]
    commands = []
    for host in ("oh-my-pi", "DSH"):
        binding = BINDINGS[host]
        executable = binding["entry"].split()[0]
        run = ['test "${HARNESS_OFFLINE_ONLY:-}" = "1" || exit 78', 'test -r "$INSTRUCTION_FILE" || exit 66']
        if host == "oh-my-pi":
            # Preserve trailing newlines and pass the prompt as one literal argument after option parsing.
            run.extend(['prompt=$(cat -- "$INSTRUCTION_FILE" && printf .) || exit 66',
                        'omp --print --mode json -- "${prompt%.}"'])
        else:
            run.append('dsh --profile headless --json -- - <"$INSTRUCTION_FILE"')
        commands.append({"import_path": binding["command_agent"],
                         "kwargs": {"version": binding["revision"],
                                    "harness": "oh-my-pi" if host == "oh-my-pi" else "deepseek-harness",
                                    "install": [f"command -v {executable} >/dev/null"], "run": run}})
    return {"harbor-agents.json": {"agents": native}, "frontier-agents.json": {"agents": commands}}


def supported(host, plugins):
    """Limit the two-host smoke check to unloaded controls."""
    return host in TOOLS and type(plugins) in (list, tuple) and len(plugins) == 0


def raw_hash(data):
    """Identify exact visible bytes before canonical JSON parsing."""
    return hashlib.sha256(data).hexdigest()


def workspace_hash(files):
    """Bind the file names and exact initial contents independently of directory names."""
    return digest({name: raw_hash(text.encode()) for name, text in files.items()})


def public_case():
    """Create an invented route policy, inputs and a separately specified expected outcome."""
    initial = {"rev": 9, "default": "field", "routes": [
        {"key": "field", "enabled": False, "priority": 99},
        {"key": "river", "enabled": True, "priority": 6},
        {"key": "birch", "enabled": True, "priority": 6},
        {"key": "pine", "enabled": True, "priority": 3}], "flags": {"audit": True}}
    return ("Update dispatch.json using policy.txt. Change only default and rev. "
            "Reply with a JSON object containing those two values.",
            json.dumps(initial, indent=2) + "\n",
            "Prefer the enabled route of greatest priority, then the smallest key. "
            "Keep route order. Increment rev once when switching.\n", {"default": "birch", "rev": 10})


def task(case):
    """Accept only this data-only route shape and separate the visible bytes from the key."""
    instruction, source, policy, answer = case
    require(all(isinstance(s, str) and 0 < len(s) <= 8192 for s in (instruction, source, policy)),
            "Unsupported text fixture")
    initial = fields(parse(source), ("rev", "default", "routes", "flags"))
    require(source == json.dumps(initial, indent=2) + "\n", "Unsupported starter encoding")
    number(initial["rev"], integer=True)
    tag(initial["default"])
    require(type(initial["flags"]) is dict and all(type(v) is bool for v in initial["flags"].values()),
            "Invalid flags")
    keys = set()
    for route in array(initial["routes"]):
        fields(route, ("key", "enabled", "priority"))
        key = tag(route["key"])
        require(key not in keys and re.fullmatch("[a-z]+", key), "Invalid route key")
        keys.add(key)
        boolean(route["enabled"])
        number(route["priority"], integer=True)
    require(any(r["enabled"] for r in initial["routes"]), "No enabled routes")
    fields(answer, ("default", "rev"))
    require(tag(answer["default"]) in keys and number(answer["rev"], integer=True) == initial["rev"] + 1,
            "Invalid route oracle")
    files = {"dispatch.json": source, "policy.txt": policy}
    prompt = canonical({"instruction": instruction, **files}).decode()
    definition = {"instruction": instruction, "policy": policy, "workspace_sha256": workspace_hash(files),
                  "prompt_sha256": raw_hash(prompt.encode())}
    starter = {"dispatch": initial, "reply": None, "scope": True}
    goal = {"dispatch": {**initial, **answer}, "reply": answer}
    oracle = {"schema": "state-v1", "cases": [{"cluster": "routing", "variant": "edit",
              "definition": definition, "starter": starter, "goal": goal, "critical_keys": ["scope"]}]}
    return files, prompt, oracle


def config(host, version, model, provider, effort, tools, plugins):
    """Bind route and adapter revision to the installed entry point and actual capabilities."""
    script = PI_SCRIPT if host == "Pi" else Path(__file__).with_name("codex.py")
    return {"harness": host, "revision": version, "model": model, "provider": provider,
            "snapshot": fingerprint(script), "route": BINDINGS[host]["support"], "effort": effort,
            "tools": digest(tools), "compaction": "single-turn", "context": "fresh",
            "auxiliary": [], "plugins": plugins}


def scenario():
    """Describe the fixed external controller with no model billing or paid retries."""
    return {"id": "local-script", "controller": CONTROLLER, "cache": "fresh-empty-home",
            "budget": f"{DEADLINE}s", "retry": "off", "price": "unpriced", "transport": "local-only",
            "environment": "macos-seatbelt", "meter": "observed-local-calls"}


def schedule(oracle):
    """Seal the same single fresh task on both hosts as an unpriced integration diagnostic."""
    draft, _ = proposal("native", 101)
    case = oracle["cases"][0]
    arms = {name: config(name, BINDINGS[name]["revision"], DUMMY, PROVIDERS[name],
                         "off" if name == "Pi" else "none", tools, []) for name, tools in TOOLS.items()}
    variant = {"variant": case["variant"], "input_sha256": digest(case["starter"]),
               "definition_sha256": digest(case["definition"]), "external_task": "route-edit"}
    draft.update(study="offline-host-integration", scenario=scenario(), arms=arms, repeats=1,
                 weights={"edit": 1}, sensitivity_weights=None, tasks=[
                     {"cluster": "routing", "stratum": "edit", "protected": True, "variants": [variant]}])
    draft["grader"].update(sha256=digest(oracle), revision="route-state-v1")
    draft["policy"].update(family=[], margin_pp=None, minimum_saving=None, guardrails={},
                           primary="requests", axes={"quality": "max", "billed_usd": "min"})
    return freeze(draft)
