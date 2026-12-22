# Cross-individual continuation: configurable recovery experiment

This is an isolated prototype, not an integrated distributed workflow
scheduler or a claim that individual agents have been tested.

The framework should retain a question identifier, current workflow
checkpoint, reference release and observed receipts. A different authorized
logic actor can read that state and propose the next operation without
receiving the previous actor's private reasoning. The chosen recovery policy
is knowledge, not a fixed behavior embedded in the dispatcher.

## Implementation

- `prototype/recovery_ledger.py`: an append-only SQLite event journal with
  question ID, monotonically increasing revision, current responsible actor,
  state, reference release, policy content hash, action and proof reference.
  Revision and ownership are validated inside a transaction.
- `prototype/fixtures/recovery_policy.json`: one example of registered
  recovery state/action/evidence/next-state constraints; a logic actor
  chooses among the available registered actions rather than automatically
  being forced down a universal retry path.
- Normal handoff is accepted from the current owner to an authorized successor.
  Exceptional takeover needs an independently supplied coordinator authority
  and incident record. The recipient cannot simply claim an active task.
  This does not implement the higher-level rotation or collective decision
  process. Those choices belong outside this ledger.
- The policy snapshot is immutable by content hash. The next attempt is only
  allowed if the declared condition, evidence and reference check agree.
  A receipt about an already committed action may be recorded even if the
  reference changed, but a new operation needs revalidation. Observing no
  external result is not proof that dispatch never occurred.

## Six executable tests

Run `cd prototype && python -m unittest test_recovery_ledger -v`.

1. Synthetic external service writes a row into its own SQLite database.
   Actor A stops before recording the receipt. Actor B uses a different
   journal connection, receives a coordinator-authorized takeover, reads
   the actual persisted service result, and completes the next step.
   A stale revision and a blind second dispatch are rejected. Exactly
   one external-effect row exists.
2. No row observed during a pending dispatch remains unknown. A negative
   readback cannot be used as proof of non-dispatch. The sample policy
   allows waiting or escalating without resending.
3. Explicit trusted non-dispatch proof permits returning to ready;
   a changed reference must be reviewed before new dispatch.
4. The fixture permits retry of a read-only step, then normal handoff
   preserves the completed checkpoint and does not restart the read.
5. A second registered policy removes waiting and adds a specialist handoff
   action. The same ledger engine accepts that different action without
   modifying the first operation's pinned policy or history.
6. A proof for another question ID cannot advance this question.

## Boundaries

This uses synthetic identities, a trusted fixture evidence adapter and separate
SQLite files, not actual inter-agent authentication or a real remote service.
The interruption is simulated by omitting a receipt, not by crashing the
process at every possible instruction. The service readback is a fixture,
and the non-dispatch proof is explicitly supplied by a trusted test helper;
negative readback is never promoted to that proof. One effect per question
is modeled; a full implementation must additionally identify distinct
effect nodes and dispatch attempts, independently authenticate their evidence,
revalidate real grants, and handle duplicate/in-flight messages and partial
external failures. The ledger checks a proposed transition, not the truth
of arbitrary caller-supplied evidence.

The current MainGuide runtime remains unchanged. This is a bounded
experiment to guide future persistent checkpoint/receipt interfaces,
not a fixed recovery behavior that every workflow or individual must use.
