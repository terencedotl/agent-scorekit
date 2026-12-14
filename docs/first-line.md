# Whole-file feedback for FreeHand 0.2.2

Use `runners/first_line.mjs` at the Pi tool declaration, execution and result hooks and `runners.first_line.assess` in the independent grader. Keep both on the same version. The existing `read_feedback` entry points retain their own contract.

Record the declared categories before validation. Capture the effective categories and a transient digest of the authorized file immediately before execution. A numeric first line must still be the first line at execution. An omitted or null start must execute without an offset. The declared limit must be omitted or null and the effective limit must be absent. An explicit string, range rewrite, later start or positive limit cannot qualify, even when the returned bytes match. The observer retains categories and equality flags without the numeric values or source text.

Whole-file equality, a successful direct plain-text result, matching structured output and a measured duration are required. Only the final declared tool in a batch may receive a new annotation. The grader independently checks the order, digest link to that call, exact serialized copies and corresponding response receipts. A legacy explicit offset with no first-line distinction leaves eligibility and delivery unknown. A prepared note without a serialized copy establishes preparation only.

Run the local synthetic checks from the repository root.

```sh
node --test tests/test_first_line.mjs tests/test_read_feedback.mjs
python3.12 -B -m unittest tests.test_first_line tests.test_read_feedback
```
