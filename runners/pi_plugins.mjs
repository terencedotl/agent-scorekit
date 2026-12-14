// The external SDK controller loads only the two explicitly staged treatment releases.
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {join} from "node:path";
import {pathToFileURL} from "node:url";

globalThis.fetch = () => { throw new Error("No network transport"); };
const [library, order, flag, mode, route, observe] = process.argv.slice(2);
const entry = (pkg, file = "index.js") => pathToFileURL(join(library, "@earendil-works", pkg, "dist", file));
const {createAgentSession, DefaultResourceLoader, ModelRuntime, SessionManager, SettingsManager}
  = await import(entry("pi-coding-agent"));
const {createProvider, fauxProvider, fauxAssistantMessage, fauxToolCall} = await import(entry("pi-ai"));
const {getBuiltinModels} = await import(entry("pi-ai", "providers/all.js"));
const chat = route === "chat";
const serializer = await import(entry("pi-ai", chat ? "api/openai-completions.js" : "api/openai-responses.js"));
const hash = text => createHash("sha256").update(text).digest("hex");
const home = process.env.HOME, cwd = process.cwd();
const prompt = readFileSync(join(home, "task"), "utf8");
const files = JSON.parse(prompt);
const initial = JSON.parse(files["dispatch.json"]);
const choices = initial.routes.filter(r => r.enabled);
choices.sort((a, b) => b.priority - a.priority || (a.key < b.key ? -1 : 1));
const reply = {default: choices[0].key, rev: initial.rev + Number(initial.default !== choices[0].key)};
const update = {path: "dispatch.json", content: JSON.stringify({...initial, ...reply}, null, 2) + "\n"};
// A 6 by 6 synthetic RGB test pattern, larger than its reference text.
const image = "iVBORw0KGgoAAAANSUhEUgAAAAYAAAAGCAIAAABvrngfAAAAfUlEQVR4nAFyAI3/AAAHDhUcIyoxOD9GTVRbYmlwdwAfJy83P0dPV19nb3d/h4+Xn6cAPkdQWWJrdH2Gj5ihqrO8xc7XAF1ncXuFj5mjrbfBy9Xf6fP9BwB8h5KdqLO+ydTf6vUACxYhLDcAm6ezv8vX4+/7BxMfKzdDT1tn/AwyxI9B5QoAAAAASUVORK5CYII=";
const unsupported = route === "unsupported";
const provider = chat ? "deepseek" : unsupported ? "openai-codex" : "openai";
const alias = chat ? "deepseek-flash" : unsupported ? "gpt-6.3-astra" : "gpt-6.2-sol";
const model = getBuiltinModels(provider).find(m => m.id === alias);
assert(model);
const settingsManager = SettingsManager.inMemory({
  compaction: {enabled: false}, retry: {enabled: false}, transport: unsupported ? "websocket" : "sse"
});
const modelRuntime = await ModelRuntime.create({
  authPath: join(home, "auth.json"), modelsPath: null, modelsStorePath: join(home, "models"),
  allowModelNetwork: false, refreshOnCreate: false
});
const labels = {F: "freehand", T: "trimmer"};
const paths = [...order].filter(k => k in labels).map(k => join(home, labels[k], "src/index.ts"));
const resourceLoader = new DefaultResourceLoader({
  cwd, agentDir: home, settingsManager, noExtensions: true, additionalExtensionPaths: paths,
  noSkills: true, noPromptTemplates: true, noThemes: true, noContextFiles: true
});
await resourceLoader.reload();
const bundle = resourceLoader.getExtensions();
assert.equal(bundle.errors.length, 0);
assert.deepEqual(bundle.extensions.map(e => e.path), paths);
const calls = [], actions = [], reported = [], problems = [];
const tool = (name, args, id) => ({type: "function_call", id: "fc_" + id,
  call_id: "call_" + id, name, arguments: JSON.stringify(args), status: "completed"});
const answer = text => ({type: "message", id: "msg_" + calls.length,
  role: "assistant", status: "completed", content: [{type: "output_text", text, annotations: []}]});

// Replay the provider protocol entirely in memory, after Pi's SDK has serialized the body.
function respond(item) {
  const fn = item.type === "function_call";
  if (chat) {
    const delta = fn ? {tool_calls: [{index: 0, id: item.call_id, type: "function",
      function: {name: item.name, arguments: item.arguments}}]} : {content: item.content[0].text};
    const chunks = [{delta: {role: "assistant", ...delta}, finish_reason: null},
      {delta: {}, finish_reason: fn ? "tool_calls" : "stop"}];
    const body = chunks.map((choice, i) => "data: " + JSON.stringify({id: "chat_" + calls.length,
      object: "chat.completion.chunk", model: alias, choices: [{index: 0, ...choice}],
      ...(i ? {usage: {prompt_tokens: 1000, completion_tokens: 10, total_tokens: 1010}} : {})}) + "\n\n");
    return new Response(body.join("") + "data: [DONE]\n\n", {headers: {"content-type": "text/event-stream"}});
  }
  const result = {id: "resp_" + calls.length, object: "response", model: model.id, status: "completed",
    output: [item], usage: {input_tokens: 1000, output_tokens: 10, total_tokens: 1010,
      input_tokens_details: {cached_tokens: 0}, output_tokens_details: {reasoning_tokens: 0}}};
  const events = [
    {type: "response.created", response: {...result, status: "in_progress", output: []}},
    {type: "response.output_item.added", output_index: 0,
      item: {...item, status: "in_progress", ...(fn ? {arguments: ""} : {content: []})}},
    ...(fn ? [{type: "response.function_call_arguments.delta", item_id: item.id,
      output_index: 0, delta: item.arguments}] : [
      {type: "response.content_part.added", item_id: item.id, output_index: 0, content_index: 0,
        part: {type: "output_text", text: "", annotations: []}},
      {type: "response.output_text.delta", item_id: item.id, output_index: 0, content_index: 0,
        delta: item.content[0].text}]),
    {type: "response.output_item.done", output_index: 0, item},
    {type: "response.completed", response: result}
  ];
  return new Response(events.map(e => "event: " + e.type + "\ndata: " + JSON.stringify(e) + "\n\n").join(""),
    {headers: {"content-type": "text/event-stream"}});
}

const seen = [];
let recall;
async function replay(_address, init) {
  const data = JSON.parse(init.body);
  assert.equal(data.model, model.id);
  assert(!["oracle.json", "harness-score/SKILL.md", "agent-scorekit/SKILL.md"].some(s => init.body.includes(s)));
  const inputs = JSON.stringify(chat ? data.messages : data.input);
  const reference = inputs.match(/\[Image reference ([a-f0-9]{64})\./)?.[1];
  const outputs = chat ? data.messages.filter(e => e.role === "tool")
    .map(e => ({call_id: e.tool_call_id, output: e.content})) : data.input.filter(e => e.type === "function_call_output");
  const original = outputs.find(e => e.call_id === "call_read")?.output;
  if (original !== undefined) assert.equal(typeof original, "string");
  seen.push(original);
  const restored = outputs.find(e => e.call_id === "call_recall")?.output;
  const recovered = !!recall && JSON.stringify(restored ?? "").includes(image);
  calls.push({bytes: Buffer.byteLength(init.body), body_sha256: hash(init.body),
    image: inputs.includes(image), reference: !!reference,
    restored: recovered, usage_markers: (inputs.match(/\[Pi usage\]/g) ?? []).length});
  if (calls.length === 1) return respond(answer("READY"));
  if (route !== "idle" && original === undefined) return respond(tool("read", {path: "policy.txt"}, "read"));
  if (reference && !recall) {
    assert.equal(reference, hash("image/png\0" + image));
    recall = reference;
    return respond(tool("recall_context_image", {id: reference}, "recall"));
  }
  if (!outputs.some(e => e.call_id === "call_write")) return respond(tool("write", update, "write"));
  return respond(answer(JSON.stringify(reply)));
}

// The installed serializer needs a nonempty sentinel to construct its in-memory client.
// No stored key, host secret, network transport or real authentication is used.
const local = fn => (m, context, options) => fn(m, context,
  {...options, fetch: replay, apiKey: "unused", maxRetries: 0});
const fallback = fauxProvider({provider, api: model.api, models: [{id: model.id}]});
fallback.setResponses([fauxAssistantMessage("READY"),
  fauxAssistantMessage(fauxToolCall("read", {path: "policy.txt"}), {stopReason: "toolUse"}),
  fauxAssistantMessage(fauxToolCall("write", update), {stopReason: "toolUse"}),
  fauxAssistantMessage(JSON.stringify(reply))]);
const api = unsupported ? {stream: fallback.provider.stream, streamSimple: fallback.provider.streamSimple}
  : {stream: local(serializer.stream), streamSimple: local(serializer.streamSimple)};
modelRuntime.registerNativeProvider(createProvider({id: provider,
  auth: {apiKey: {name: "Script", resolve: async () => ({auth: {}})}}, models: [model], api}));
const manager = SessionManager.inMemory(cwd);
const {session} = await createAgentSession({
  cwd, agentDir: home, model, thinkingLevel: chat || unsupported ? "off" : "high", modelRuntime, resourceLoader,
  tools: ["read", "write", ...(order.includes("T") ? ["recall_context_image"] : [])],
  sessionManager: manager, settingsManager
});
const runner = session.extensionRunner;
assert.deepEqual(runner.getExtensionPaths(), paths);
if (flag !== "omitted") {
  assert(runner.getFlags().has("freehand-mode"));
  runner.setFlagValue("freehand-mode", flag);
}
await session.bindExtensions({mode, onError: e => problems.push(e.event)});
const loaded = bundle.extensions.map(ext => ext.path.split("/").at(-3));
const hookCalls = [], restore = [];
if (observe === "trace") {
  for (const [i, ext] of bundle.extensions.entries()) {
    const handlers = ext.handlers.get("context_with_system");
    if (!handlers) continue;
    // The SDK controller observes existing dispatches without registering an evaluator extension.
    ext.handlers.set("context_with_system", handlers.map(fn => new Proxy(fn, {
      apply(target, self, args) {
        hookCalls.push(loaded[i]);
        return Reflect.apply(target, self, args);
      }
    })));
    restore.push(() => ext.handlers.set("context_with_system", handlers));
  }
}
const id = session.sessionId;
session.subscribe(event => {
  if (event.type === "tool_execution_end") {
    assert.equal(event.isError, false);
    actions.push(event.toolName);
  }
  if (event.type === "agent_settled") reported.push(event.type);
});
try {
  await session.prompt("Keep this image available for the next task. Reply READY.",
    {images: [{type: "image", data: image, mimeType: "image/png"}]});
  assert.equal(session.sessionId, id);
  await session.prompt(prompt);
  assert.equal(session.sessionId, id);
  const last = session.messages.at(-1);
  assert.equal(last.stopReason, "stop");
  assert.equal(problems.length, 0);
  const entries = manager.getBranch().filter(e => e.type === "custom");
  const custom = type => entries.filter(e => e.customType === "pi-freehand." + type).map(e => e.data);
  const notes = custom("meter").map(entry => entry.line);
  const read = manager.getBranch().find(e => e.message?.role === "toolResult" && e.message.toolName === "read");
  const text = read?.message.content[0]?.text;
  for (const [i, actual] of seen.entries()) {
    calls[i].copies = notes.filter(note => actual === text + "\n" + note).length;
  }
  const runs = custom("run").map(r => ({feedback: r.feedback, shortened: r.shortened, prepared: r.prepared,
    payloadNotes: r.payloadNotes, aborted: r.aborted, usage_recorded: r.usage != null}));
  const modes = custom("mode").map(({action, source, target, feedback, reason}) =>
    ({action, source, target: target ?? null, feedback, reason: reason ?? null}));
  console.log(JSON.stringify({mode, requested_grant: runner.getFlagValues().get("freehand-mode") ?? null,
    model: session.model.id, api: session.model.api, provider: session.model.provider,
    transport: settingsManager.getTransport(), effort: session.thinkingLevel, loaded, modes, runs, calls,
    hook_calls: observe === "trace" ? hookCalls : null, events: reported, actions,
    tools: session.getActiveToolNames(), session_sha256: hash(id), prompt_sha256: hash(prompt),
    requests: unsupported ? fallback.state.callCount : calls.length,
    boundary: chat ? "in-memory-chat" : unsupported ? "faux-only" : "in-memory-responses",
    reply: JSON.parse(last.content[0].text)}));
} finally {
  for (const reset of restore) reset();
  session.dispose();
}
