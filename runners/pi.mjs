// The Pi SDK and its built-in Faux provider run inside the same isolated process.
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {join} from "node:path";
import {pathToFileURL} from "node:url";

const entry = name => pathToFileURL(join(process.argv[2], "@earendil-works", name, "dist/index.js"));
const {createAgentSession, createExtensionRuntime, ModelRuntime, SessionManager, SettingsManager}
  = await import(entry("pi-coding-agent"));
const {fauxProvider, fauxToolCall, fauxAssistantMessage} = await import(entry("pi-ai"));
const hash = text => createHash("sha256").update(text).digest("hex");
const modelRuntime = await ModelRuntime.create({
  authPath: join(process.env.HOME, "auth.json"), modelsPath: null,
  modelsStorePath: join(process.env.HOME, "models"), allowModelNetwork: false, refreshOnCreate: false
});
const fake = fauxProvider({provider: "local-faux", models: [{id: "route-script-v1"}]});
modelRuntime.registerNativeProvider(fake.provider);
const cwd = process.cwd();
const {session} = await createAgentSession({
  cwd, agentDir: process.env.HOME, model: fake.getModel(), thinkingLevel: "off", modelRuntime,
  tools: ["write"], sessionManager: SessionManager.inMemory(cwd),
  settingsManager: SettingsManager.inMemory({compaction: {enabled: false}, retry: {enabled: false}}),
  resourceLoader: {
    getExtensions: () => ({extensions: [], errors: [], runtime: createExtensionRuntime()}),
    getSkills: () => ({skills: [], diagnostics: []}), getPrompts: () => ({prompts: [], diagnostics: []}),
    getThemes: () => ({themes: [], diagnostics: []}), getAgentsFiles: () => ({agentsFiles: []}),
    getSystemPrompt: () => undefined, getSystemPromptSource: () => undefined,
    getAppendSystemPrompt: () => [], getAppendSystemPromptSources: () => [],
    extendResources: () => {}, reload: async () => {}
  }
});
try {
  const prompt = readFileSync(join(process.env.HOME, "task"), "utf8");
  const events = [];
  const sessionId = session.sessionId;
  let reply;
  fake.setResponses([
    async context => {
      const user = context.messages.find(message => message.role === "user");
      assert.equal(user.content[0].text, prompt);
      console.log(JSON.stringify({session_sha256: hash(sessionId), prompt_sha256: hash(prompt)}));
      if (process.argv[3] === "--stall-control") {
        await new Promise(resolve => setTimeout(resolve, 30000));
      }
      const files = JSON.parse(user.content[0].text);
      const state = JSON.parse(files["dispatch.json"]);
      const choices = state.routes.filter(route => route.enabled);
      choices.sort((a, b) => (b.priority - a.priority) || (a.key < b.key ? -1 : 1));
      if (state.default !== choices[0].key) {
        state.default = choices[0].key;
        state.rev++;
      }
      reply = {default: state.default, rev: state.rev};
      const action = fauxToolCall("write", {path: "dispatch.json", content: JSON.stringify(state, null, 2) + "\n"});
      return fauxAssistantMessage(action, {stopReason: "toolUse"});
    },
    () => fauxAssistantMessage(JSON.stringify(reply))
  ]);
  session.subscribe(event => {
    if (event.type === "tool_execution_end") {
      assert.equal(event.toolName, "write");
      assert.equal(event.isError, false);
      events.push("write");
    } else if (["agent_start", "agent_end", "agent_settled"].includes(event.type)) {
      events.push(event.type);
    }
  });
  await session.prompt(prompt);
  assert.equal(session.sessionId, sessionId);
  assert.equal(session.extensionRunner.getExtensionPaths().length, 0);
  const last = session.messages.at(-1);
  assert.equal(last.role, "assistant");
  assert.equal(last.stopReason, "stop");
  console.log(JSON.stringify({
    session_sha256: hash(sessionId), prompt_sha256: hash(prompt), events,
    model: session.model.id, provider: session.model.provider, effort: session.thinkingLevel,
    tools: session.getActiveToolNames(), plugins: [], requests: fake.state.callCount,
    reply: JSON.parse(last.content[0].text)
  }));
} finally {
  session.dispose();
}
