# Cross-tool composition: receiving review

The next synthetic scene is a receiving document review, not a database query
or actual inventory write. A logic actor supplies extracted lines, carton count
and declared item count; the MainGuide coordinates category suggestion and
quantity reconciliation. The two existing child capabilities remain
independently registered and authorized.

## Flow and addresses

```
Prepare request
    ↓
Existing document.routing scene (exact registered scene ID "routing")
    ↓ unique category suggestion; otherwise handoff
Existing carton.convert scene (exact registered scene ID "carton")
    ↓ confirmed conversion; otherwise handoff
Inspect category/count receipts and declared quantity
    ↓ if consistent
READY_FOR_RECEIVING_REVIEW → human receiving confirmation
```

The receiving catalog stores child scene IDs, not copies of the category
knowledge, carton conversion rule, child Guide or child implementations.
The trusted adapter validates the fixed allowed child capability identities
and uses the registered exact scene address, not a fresh alias search.
The generic Host's `dispatch_pinned` runs the same verified dispatch path
as ordinary requests, checks actor capability grants separately for each
child, and stops if the publication snapshot changed. It is a synchronous
single-process prototype, not a distributed atomic transaction.
Both children are read-only; no inventory write, email, payment, or actual
physical receiving occurs. The successful final status is a draft for human
review, not CONFIRMED inventory.

## Tests

`cd prototype && python -m unittest test_receiving_tool -v`

- Before publication, and after publication but before trusted runtime
  registration, the new scene is not available. The same running Host
  activates it after registration; original query still returns 3.
- Extracted "Power adapter", three cartons and declared 36 items yield
  category.power and 36 verified items for human review.
- Child question IDs are distinct (R:routing, R:carton); parent receipt
  references both child IDs and the pinned snapshot.
- Quantity mismatch or invalid input produces review/clarification, not
  successful receiving. Ambiguous classification prevents second tool use.
- Grant to receiving does not grant the carton capability; lacking a child
  grant prevents completion. Wrong exact capability identity is rejected.
- A changed reference snapshot between children stops the next child and
  requires refresh/review; prior read-only receipt is not mistaken for
  completion of the composite operation.

All 6 new tests and the 126 existing tests pass (132 total).
The scene manifest is a test fixture `prototype/fixtures/receiving_scene.json`,
not automatically enabled in the default scene directory.
The [DLC governance contract](DLC_GOVERNANCE.md) remains a design note:
Git-style commit, branch owner and merge authorization are not implemented
by this small composition exercise.
