// Synthetic hooks and final payloads. No provider, file access or plugin required.
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import test from "node:test";
import {declaredRead, executedRead, finishedRead, selectBatch, preparedNotes, wireNotes} from "../runners/read_feedback.mjs";

const sha = value => createHash("sha256").update(value).digest("hex");
const text = "synthetic full file";
const base = {isError: false, durationMs: 0, result: {content: [{type: "text", text}], structuredContent: text}};
const read = (raw, effective = {}, end = base) =>
  finishedRead(declaredRead({args: raw}), executedRead(effective, Buffer.from(text)), end);
const full = read({offset: null, limit: null});
const page = read({offset: 2}, {offset: 2});
const failed = read({}, {}, {...base, isError: true});

test("observe null and omitted before validation, then distinguish effective ranges and incomplete text", () => {
  assert.deepEqual(full.declared, {offset: "null", limit: "null"});
  assert.deepEqual(full.effective, {offset: "omitted", limit: "omitted"});
  assert.equal(full.eligible, true);
  assert.equal(read({}).eligible, true);
  assert.equal(read({limit: null}).eligible, true);
  assert.equal(read({offset: null}, {limit: 1}).exclusion, "effective_range");
  assert.equal(read({limit: 1}, {}).exclusion, "declared_range");
  assert.equal(read({offset: "2"}).declared.offset, "invalid");
  assert.equal(failed.eligible, false);
  assert.equal(finishedRead(declaredRead({args: {}}), executedRead({}, Buffer.from("other")), base).eligible, false);
  assert.equal(read({}, {}, {...base, result: {...base.result, details: {truncated: true}}}).eligible, false);
  assert.equal(read({}, {}, {...base, result: {...base.result, structuredContent: "other"}}).eligible, false);
  assert.equal(read({}, {}, {...base, durationMs: undefined}).eligible, false);
  assert.equal(JSON.stringify(full).includes("synthetic"), false);
});

test("the last declared tool alone can receive a note, including reversed completion", () => {
  const calls = ["first", "second"].map(id => ({id, name: "read"}));
  for (const [a, b, last, chosen] of [[full, full, "second", true], [page, full, "second", true],
    [full, page, "first", false], [full, failed, "first", false], [failed, full, "second", true],
    [page, page, null, false]]) {
    const actions = [a,b].map((read, i) => ({tool: "read", id: sha(calls[i].id), read})).reverse();
    const batch = selectBatch(calls, actions);
    assert.deepEqual(batch.order, [sha("first"), sha("second")]);
    assert.equal(batch.last_whole, last && sha(last));
    assert.equal(batch.candidate, chosen ? sha("second") : null);
    assert.throws(() => selectBatch(calls, actions.slice(1)));
    assert.throws(() => selectBatch([calls[0], calls[0]], actions));
  }
  const edit = {name: "edit", id: "edit"};
  assert.equal(selectBatch([calls[0], edit], [{tool: "read", id: sha("first"), read: full},
    {tool: "edit", id: sha("edit")}]).candidate, null);
});

test("only the linked final serialized pair counts, including note removal", () => {
  const suffix = "[Pi usage] fixture";
  const prepared = preparedNotes([{resultId: "id", line: suffix}], () =>
    ({message: {role: "toolResult", toolName: "read", toolCallId: "call|item", content: [{type: "text", text}]}}));
  const output = {type: "function_call_output", call_id: "call", output: text + "\n" + suffix};
  const linked = wireNotes({input: [output]}, prepared);
  assert.equal(linked.length, 1);
  assert.equal(linked[0].call, sha("call|item"));
  assert.deepEqual(wireNotes({input: [{...output, output: text}]}, prepared), []);
  assert.throws(() => wireNotes({input: [{...output, call_id: "wrong"}]}, prepared));
  assert.throws(() => wireNotes({input: [output, output]}, prepared));
  assert(!JSON.stringify(prepared).includes("call|item"));
  assert(!JSON.stringify(prepared).includes(suffix));
});
