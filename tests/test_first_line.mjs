// Offline FreeHand 0.2.2 observer contract.
import assert from "node:assert/strict";
import test from "node:test";
import {declaredRead, executedRead, finishedRead} from "../runners/first_line.mjs";

const text = "two\nlines";
function read(args, effective, output = text) {
  const result = {content: [{type: "text", text: output}], structuredContent: output};
  return finishedRead(declaredRead({args}), executedRead(effective, Buffer.from(text)),
    {result, isError: false, durationMs: 1});
}

test("only an unchanged numeric first line extends the whole-file contract", () => {
  assert.throws(() => declaredRead({}));
  const first = read({offset: 1, limit: null}, {offset: 1});
  assert.equal(first.eligible, true);
  assert.deepEqual(first.declared, {offset: "first", limit: "null"});
  assert.deepEqual(first.effective, {offset: "first", limit: "omitted"});
  assert.equal(read({}, {}).eligible, true);
  assert.equal(read({offset: null}, {}).eligible, true);
  assert.equal(read({offset: "1"}, {offset: 1}).declared.offset, "invalid");
  assert.equal(read({offset: 2}, {offset: 2}).declared.offset, "later");
  assert.equal(read({offset: 1}, {offset: 1}, "lines").exclusion, "incomplete");
  assert.equal(JSON.stringify(first).includes(text), false);
});

test("equal text cannot override a range or a policy rewrite", () => {
  for (const [a,b] of [[{}, {offset: 1}], [{offset: 1}, {}], [{offset: 2}, {offset: 1}],
    [{offset: 1}, {offset: 2}], [{offset: 1}, {offset: 1, limit: 1}], [{offset: null}, {offset: null}],
    [{offset: "1"}, {offset: 1}], [{offset: 0}, {offset: 1}], [{limit: 9999}, {limit: 9999}]]) {
    const info = read(a,b);
    assert.equal(info.whole, true);
    assert.equal(info.eligible, false);
    assert(!JSON.stringify(info).includes("9999"));
  }
});
