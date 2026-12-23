# 分项回执与跨个体继承 / Item-level receipt reuse

**2026-12-23 · Isolated synthetic experiment.** All sample data and rules
here are fictional. No external service, company data, real permissions,
model inference, or production execution is involved.

## Design

A single question may contain multiple independently checkable requirements.
A completed tool call is not proof that every requirement is met. Register
each requirement's identity, whether it is required for completion, its
dependency references, and the trusted verifier source. The receipt records
the question, item, journal revision, author, observed dependency versions,
verdict and evidence reference. It does not store raw output rows.

```text
immutable question plan -> item evidence -> append-only receipts
                                  |
       current dependency versions + current item grants
                                  |
                        receipt projection
                                  |
              workflow decision / remaining checks
```

The SQLite implementation extends the existing recovery journal rather than
copying the prior actor's reasoning. A normal ownership transfer or separately
authorized exceptional takeover preserves prior receipts. A successor only
sees items for which the supplied current grant permits review. Assignment
does not itself prove that the new individual has acknowledged the handoff.

An item can be verified, conflicting, unknown, or undefined. Pending means
no receipt yet. Recheck means the historical receipt exists but is not valid
under the supplied current dependency versions. These statuses describe
evidence; the sample completion policy requires all items marked required
to be currently verified. Optional items may remain unresolved. A different
plan can mark an item required without changing the engine; real Guide
policies may choose other review/escalation outcomes.

An affected dependency invalidates only the registered dependent receipts,
not the whole question. A missing version fails to establish validity.
All receipts remain in the journal. The latest receipt is used; it is not
replaced in place. Proof for another question, item, source or dependency
version is rejected. Recording and final completion check the journal revision
within a SQLite transaction. Reuse does not create data or execution access.

## Executable fixture and results

```bash
cd prototype
python -m unittest test_item_receipts -v
python -m unittest discover -s . -p 'test_*.py' -q
```

A fictional packing slip has ten registered checks. Actor A verifies eight;
actor B opens a separate SQLite connection and inherits their receipts. B performs
only two remaining checks: amount and an optional undefined note. This is ten
fixture verification calls in total, versus eighteen if B repeated the eight
already verified checks as well. It is a count of check calls, not measured
wall-clock savings. Nine required items are verified.

The independent fixture changes the unit rule from 7 items per box to 8.
Only unit and quantity require rechecking; both now conflict with the slip.
The gate refuses completion. When a new registered rule version restores
7 items per box, precisely those two checks are repeated and the gate accepts.
The seven other required receipts keep their original author and evidence.
The optional note remains undefined. Total check calls after both version
changes: 14, with the original journal entries preserved. The test also
rejects recording additional evidence on the completed task.

| Test | Outcome |
| --- | --- |
| Normal handoff | 8 prior receipts reused, 2 remaining checks |
| Dependency change | Only unit and quantity require recheck |
| Missing dependency version | No affected receipt is treated as current |
| Restricted/revoked item | No visible receipt for that item; required-item completion blocked |
| Stale revision / old owner | Rejected |
| Wrong question, item, verifier or dependency version | Rejected |
| Conflict / unknown / undefined | Distinct, not silently converted to success |
| Immutable plan; optional vs required | Second question uses a different plan; first unchanged |
| Exceptional takeover | Preserves prior receipts; legacy advance path rejected |
| Independent fixture verification | Two local conflicts detected, rework only affected items |

**10 new tests passed; 148/148 standard-library regression tests passed.**

## Boundaries and further work

This is an isolated checkpoint experiment, not a deployed MainGuide runtime
integration. The enclosing workflow starts in a checking state. The sample
gate completes the journal task; it does not execute an external effect.
Actor identity, current dependency tokens, item grants and verifier evidence
are trusted inputs. The fixture checks real arithmetic and literal conditions
in Python, not unrestricted formulas, arbitrary SQL or LLM-generated evidence.
The dependency list must itself be correctly registered; omitted dependencies
can cause unsafe reuse. The current version tokens must represent the relevant
input, definition and execution context, not merely an overall release number.
Per-item proof authorization, authentic version/read receipts, revocation
across independent systems and race-free external execution are not proved
by the SQLite transaction. The inherited raw journal access is for trusted
fixture code, not a public actor-facing API. The latest item projection does
not erase historical evidence, and it does not retroactively reopen a closed
operation when an external state changes.

Next: register Guide actions that route verified, conflict, missing and stale
items to the appropriate tools; verify declared dependencies independently;
separate handoff delivery, acceptance and resolution; and test the final
execution authorization independently from evidence reuse.
