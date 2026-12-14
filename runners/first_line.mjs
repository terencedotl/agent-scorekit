// FreeHand 0.2.2 needs the original and effective first-line distinction.
import * as base from "./read_feedback.mjs";
export {selectBatch, preparedNotes, wireNotes} from "./read_feedback.mjs";

function classify(shape, args) {
  if (shape.offset === "pagination") shape.offset = args.offset === 1 ? "first" : "later";
}

export function declaredRead(event) {
  if (!event.args || typeof event.args !== "object" || Array.isArray(event.args)) throw Error("Missing read arguments");
  const observation = base.declaredRead(event);
  classify(observation.declared, event.args);
  return observation;
}

export function executedRead(args, bytes) {
  const observation = base.executedRead(args, bytes);
  classify(observation.effective, args);
  return observation;
}

export function finishedRead(start, execution, event) {
  const {declared} = start;
  const effective = execution?.effective ?? null;
  if ([declared.offset, effective?.offset].includes("pagination")) throw Error("Unknown start line");
  if (declared.offset !== "first") return base.finishedRead(start, execution, event);

  // Reuse the full-file checks only after testing that the explicit start survived validation.
  const original = {...start, declared: {...declared, offset: "omitted"}};
  const actual = execution && {...execution, effective: {...effective,
    offset: effective.offset === "first" ? "omitted" : "invalid"}};
  return {...base.finishedRead(original, actual, event), declared, effective};
}
