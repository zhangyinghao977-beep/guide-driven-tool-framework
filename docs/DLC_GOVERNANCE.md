# DLC / Git-style knowledge governance (design note)

This is a design contract, not a working Git-backed knowledge service.
The existing additive publication registry and verified snapshot retention
are useful foundations, but do not implement the full workflow below.

## Separation of responsibilities

A logic actor (a person, LLM, or other reasoning system) decides what to
investigate, proposes a new definition or patch, chooses a branch within
its scope and supplies evidence. A Guide describes the operation and
exception handling. Tools provide read, registration, comparison,
validation and publication functions. None of these functions can grant
the logic actor additional approval or data access.

Original observations and published knowledge records are retained.
Corrections are appended as versioned patches; reference projections
may change without rewriting the old source. A merge is a publication
decision, not a new observation or proof of a fact.

## Git-style boundaries

| Object | Responsibility |
|---|---|
| Main | protected, reviewed public/shared definitions; no direct unreviewed write |
| Department DLC branch | independently owned and scoped local definitions and additions |
| Individual DLC branch | personal shorthand, preferences and proposed rules; not automatically promoted into Main |
| Commit | immutable change set with parent(s), author, evidence references, scope and affected definitions |
| Merge proposal | source/target commit IDs, diff, declared scope, required review and check receipts |
| Release | pinned combined knowledge snapshot and derived reference indexes |

A local commit is not a merge. A successful merge does not grant data
access, new tools, or cross-department authority. Cross-scope publication
requires authorization from the relevant owners and an independent
service access check remains mandatory at query/operation time.

The workflow should retain a protected Main, scoped branch creation,
commit ancestry, three-way merge comparison, reviewer and merge
authorization, and explicit publication/rollback to a prior release.
The term Git refers to this behavior, not only version numbers. A future
implementation may use actual Git objects or an equivalent persistent
ledger but should preserve these semantics.

## Proposed Guide operations

1. **Prepare**: logic asks for relevant knowledge and its current versions;
   the tool returns only scoped source IDs and applicable conditions.
2. **Propose**: logic registers an additive patch or superseding relation
   on its authorized DLC branch. Unknown/conflicting semantics stay pending.
3. **Inspect** the complete candidate merged snapshot, not just each branch
   independently: check references, rule conjunctions, cyclic/ungrounded
   evidence, JOIN cardinality and field requirements, scope and permissions.
4. **Review**: independent reviewers approve the exact source and target
   commits. A changed source or target invalidates stale approval.
   Personal aliases are never automatically overwritten or promoted by
   same-name public definitions; incompatible mappings require confirmation.
5. **Publish** only after all required check and approval receipts agree.
   Reject conflicts, keep current release active and record the reason.
   Readers pin a published release; derived index updates use its references.
6. **Audit/rollback**: preserve original records, commit lineage, scope,
   checks and publication receipts. Roll back a release pointer, not history.

A human or LLM can drive this workflow. No tool autonomously asserts that
a proposed correction is true. RAG can retrieve related or conflicting
material for the logic actor; post-retrieval verification and structured
registration are distinct operations.

## Current implemented boundary

The prototype supports additive scene manifests, separately installed
runtime bindings and caller grants; rejected publications retain the
previous snapshot. Synthetic tests demonstrate shared-reference reuse,
new relation conflicts rejected before activation and unchanged old results.
See [heterogeneous reuse](../benchmarks/reference_frames/HETEROGENEOUS_REUSE.md).
A durable branch ledger, real multi-owner review, commit-level merge leases,
full dependency/semantic conflict policy and independent user identity
management remain future work. Do not claim the current prototype has
implemented those protections.


## Independent implementation evidence / 隔离实现验证 (2026-12-24)

See the [scoped branch and durable publication experiments](../benchmarks/reference_frames/20261224/README.md) for a 300-branch synthetic projection/merge exercise and single-node SQLite transaction fault tests. The experiments do not implement production authentication or replace this governance design.
