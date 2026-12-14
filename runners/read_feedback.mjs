// A passive Pi observer. Neither hook arguments nor task contents leave the host.
import {createHash} from "node:crypto";

const sha = value => createHash("sha256").update(value).digest("hex");
function check(valid) {
  if (!valid) throw Error("Unbound feedback event");
}

function pagination(args) {
  const field = key => {
    if (!Object.hasOwn(args, key)) return "omitted";
    const value = args[key];
    if (value === null) return "null";
    return Number.isSafeInteger(value) && value > 0 ? "pagination" : "invalid";
  };
  return {offset: field("offset"), limit: field("limit")};
}

export function declaredRead(event) {
  return {declared: pagination(event.args ?? {}), nested: event.parentToolCallId !== undefined};
}

export function executedRead(args, bytes) {
  // The transient source digest stays in memory until the finalized result arrives.
  return {effective: pagination(args), source: sha(bytes)};
}

export function finishedRead(start, execution, event) {
  const {content, details, structuredContent} = event.result;
  const block = content?.[0];
  const single = content?.length === 1 && block?.type === "text" && typeof block.text === "string" &&
    !!block.text && block.textSignature === undefined && !block.text.startsWith("Read image file [");
  const effective = execution?.effective ?? null;
  const flags = {...start, effective, nested: start.nested || event.parentToolCallId !== undefined,
    success: event.isError === false, timed: Number.isFinite(event.durationMs) && event.durationMs >= 0,
    plain: single && details === undefined, structured: single && structuredContent === block.text,
    whole: single && !!execution && sha(block.text) === execution.source};
  const tests = [
    [!flags.nested, "nested"],
    [Object.values(flags.declared).every(v => v === "omitted" || v === "null"), "declared_range"],
    [flags.success, "failed"],
    [effective !== null, "missing_execution"],
    [effective && Object.values(effective).every(v => v === "omitted"), "effective_range"],
    [flags.timed, "missing_duration"], [flags.plain, "not_plain_text"],
    [flags.structured, "structured_mismatch"], [flags.whole, "incomplete"],
  ];
  const exclusion = tests.find(([passed]) => !passed)?.[1] ?? null;
  return {...flags, eligible: exclusion === null, exclusion};
}

export function selectBatch(calls, actions) {
  const byId = new Map(actions.map(action => [action.id, action]));
  const order = calls.map(call => sha(call.id));
  check(order.length && byId.size === actions.length && new Set(order).size === order.length);
  let last_whole = null;
  for (const [i, id] of order.entries()) {
    const action = byId.get(id);
    check(action && action.tool === calls[i].name);
    if (action.tool === "read" && action.read.eligible) last_whole = id;
  }
  const last = order.at(-1);
  return {order, last, last_whole, candidate: last === last_whole ? last : null};
}

export function preparedNotes(notes, lookup) {
  return notes.map(note => {
    const message = lookup(note.resultId)?.message;
    check(message?.role === "toolResult" && message.toolName === "read" &&
      message.content.length === 1 && message.content[0].type === "text" && typeof note.line === "string");
    return {call: sha(message.toolCallId), provider: sha(message.toolCallId.split("|")[0]),
      copy: sha(message.content[0].text + "\n" + note.line)};
  });
}

export function wireNotes(body, prepared) {
  const matches = [];
  const seen = new Set();
  for (const item of body.input) {
    if (item.type !== "function_call_output" || typeof item.output !== "string") continue;
    const match = prepared.find(note => note.provider === sha(item.call_id) && note.copy === sha(item.output));
    if (match) {
      check(!seen.has(match.provider));
      seen.add(match.provider);
      matches.push(match);
    }
  }
  check((JSON.stringify(body).match(/\[Pi usage\]/g) ?? []).length === matches.length);
  return matches;
}
