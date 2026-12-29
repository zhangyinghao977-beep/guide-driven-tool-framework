# Base game / DLC / expansion · 本体、DLC、资料片

The base must be playable: it implements a common mechanism once, rather than
asking each business expansion to invent a dispatcher, knowledge graph or FSM.
The evidence directory is a fourth, non-runtime layer: experimental controls
may deliberately implement alternate algorithms, but are not installable engines.

| Layer | Current reference implementation |
| --- | --- |
| Base | `knowledge_graph.py`, `bitmap_graph.py`, `knowledge_catalog.py`: explicit knowledge, dependency, reference-scoped usage, bounded set-constraint composition (`MaskConstraints`) and Guide/Tool contracts. `framework.py`: MainGuide transitions, exception, cleanup and detached node input. `unified_host.py`: registered runtime, publication and dispatch. `recovery_ledger.py` + `request_ledger.py`: one event/transition ledger with request admission. |
| Reusable DLC | Actual Tool implementations and optional optimizations: SQL parsing/execution, OCR or routing, compact indexes, specialized policies. A capability is installed independently of publication or authorization. |
| Expansion | Business knowledge, field-use constraints, permissions, declared Guides and recovery evidence; e.g. library query, document routing, reservation and receiving. `graph_query.py` implements the bounded query Tool, reused by the library, invoice and JOIN field-use scenes (including its compatibility import of Graph), not a second knowledge runtime. |

## Six shared runtime primitives: current implementation vs. design

| Primitive | Current boundary |
| --- | --- |
| Progress | MainGuide step traces and request phases; durable per-node checkpoint/resume is not implemented. |
| Registration | Typed Guide/Tool and capability registration, append-only request events; distributed durable publication and item-level orchestration remain separate experiments. |
| Error handling | Explicit transitions, exception and cleanup outcomes, and bounded step budget. Unsupported SQL scope is rejected in the implemented grammar. |
| Identity and versions | Server-assigned request ID, bound requester, immutable admitted request and selected publication snapshot for recovery. Authentication is a trusted fixture input, not an implemented network service. |
| Receipts and evidence | Business outcome and lifecycle state are distinguishable; query result values are not stored in the request ledger; bounded machine-readable conflict codes survive replay. Materials repair vs. business clarification and delivery completeness need fuller integration. |
| Continuation and handoff | Reservation has a registered readback-only recovery Guide; unknown outcome does not authorize redispatch. Complete clarification-revision protocol and worker-loss supervision are not yet implemented. |

The client can propose a plan but cannot grant itself permission. The service's
formal access check is distinct from discovery/precheck. A later revocation
does not retroactively cancel an operation already authorized under the
prototype's explicit snapshot policy. Scope checking is relative to registered
knowledge; an internally consistent but wrong business rule still needs
independent external evidence.

## Request lifecycle

The trusted host receives an authenticated requester and a client correlation
nonce, issues the question ID, and binds it to the immutable admitted request.
The nonce is not an access grant; repeat begin retrieves the same ID, changed
content is rejected, and a new request uses a new nonce. The request ledger
reuses the existing revision-checked append-only event transitions. The
requester and internal checkpoint owner are separate roles.

`UnifiedHost.begin(actor, nonce, scene_term, request)` →
`execute_request(actor, question_id)` uses the **same registered dispatcher**
as the historical trusted `dispatch` adapter. Claim once, check live grants
at dispatch, then persist receipt metadata (not query results). Replays report
state, not a new SQL result or write. Pause/unknown/terminal state is separate
from the business status. For uncertain writes, `reconcile_request` routes a
registered recovery Guide through the same MainGuide, pinned to the originally
selected publication snapshot and checked against current access. Reservation
demonstrates an explicit readback-only Guide. Missing evidence stays UNKNOWN.

Inputs to each node are detached copies. Only declared Step outputs update the
flow; original request and ID are reserved. This is protection against
accidental mutation by registered adapters, not arbitrary untrusted Python
execution or operating-system sandboxing. The ledger is local SQLite; the
default in-memory store is only a demo, with a persistent path supported.
Authentication, worker-loss supervision, distributed exactly-once writes,
clarification revision/resume, external evidence truth, sensitive request
retention and item-level receipt integration need separate design/verification.
A RUNNING request lacking proof of worker termination is not rerun.

## Knowledge usage and fixed reference frames

`usage_of` attaches a leaf to its field or table. A metric or dimension chooses
an explicit `uses_usage` leaf; operation and scenario frame must agree. Table
leaves supply mandatory rules only within their registered frame. Unknown scope
and missing field use are rejected, not substituted with every adjacent rule.
Dependency edges are typed, and a trusted capability may separately declare
which additional types are dependencies. Published graphs expose detached
node reads and sealed relation maps; changing the source requires a new
publication. This is protection from ordinary incidental edits, not Python
sandboxing.

The additive `invoice_usage_knowledge.json` reuses the existing query Guide
and Tool contracts. Its scenarios declare their root and access field; the
independent SQL reader checks the actual bound SQL against that registered
scope. The original library sample retains its legacy root contract.
One query selects one measure (COUNT, COUNT DISTINCT or SUM) and at most one
grouping field. The example uses synthetic invoice rows: valid amount 100,
non-refund count 2, refund-audit amount 400. A field-local active condition
must not leak into the count or audit reference. The catalog is not a universal
SQL compiler; multi-measure SQL with separate local predicates and arbitrary
multi-table composition still need verified support.

Reproduce the same registered Host demonstration:
```bash
python prototype/demo_unified.py
USAGE_SCOPE_DOMAINS=3000 python -m unittest discover -s prototype -p test_usage_rules.py -v
```
The larger test uses 9,000 actual physical tables (45,000 synthetic rows),
3,000 domain coordinates, and four independent cohorts of 3,000 requests.
Three authorized cohorts execute 9,000 real SQL queries through the existing
QueryService with independent Python oracles; wrong-frame requests execute
none. One Host demonstration independently checks publication and dispatch.

## Relationship field-use composition

A registered pairwise JOIN may constrain the shared table role and operation
(projection, aggregate, filter, JOIN key). Its `field_use_rules` are children of
the registered relationship, referencing existing field IDs. For each
(table role, operation), the base `MaskConstraints` combines allowed sets by
intersection, required and forbidden sets by union, and subtracts forbidden
bits within that known universe. The request's actual uses must be contained
in the feasible set and include the required set. An omitted allow set means
unrestricted within the universe; an explicit empty set does not.

The Query Tool derives the actual field-use atoms from the selected metric,
dimension, predicates and JOIN keys. The
[additive JOIN field catalog](../prototype/join_field_knowledge.json)
registers the particular business rules. A contradictory candidate is
legitimate knowledge of an infeasible combination: the published expansion
can offer x, y and z as candidate fields, while Inspect confirms only the
combined use of y. Selecting x or z yields `CONSTRAINT_CONFLICT`,
`REGISTERED_JOIN_FIELD_CONFLICT`, no SQL; replays preserve the reason code.
Invalid field identifiers or malformed rule scopes still reject publication.
The caller's independent checked grant and final SQL scope verifier remain
mandatory; a business-rule allow mask is not a grant.

The example uses two explicitly registered relationships rooted in B. A-B
allows x/y and C-B allows y/z: their projection intersection is y. A separate
use requires x and forbids x after composition. A projection prohibition on x
does not by itself ban an explicitly permitted WHERE use of x. Rules on other
table roles do not intersect B's universe. The same installed Query Tool and
Guide execute the lawful plan; no alternative runtime or general automatic
query-route invention is introduced.

Semantic vectors can suggest a mapping for an unregistered phrase or local
jargon, but do not prove its meaning, infer an unknown erroneous fact, or
authorize the retrieved relationship. A confirmed alias may be registered in
a new knowledge revision. The learned retrieval and exact Boolean-vector
comparisons are [separate evidence](../benchmarks/reference_frames/20261227/README.md),
not core dependencies or general LLM-agent results.

## Evidence and subtraction rule

The independent request-lifecycle experiment is preserved on the
[experiment branch](https://github.com/zhangyinghao977-beep/guide-driven-tool-framework/tree/experiment/request-lifecycle);
its standalone dispatcher is not merged. The real registered query and
reservation paths are now exercised by `prototype/test_request_lifecycle.py`.
Reproduce large independent request cohorts:
```bash
LIFECYCLE_CASES=3000 LIFECYCLE_RACES=300 python -m unittest discover -s prototype -p test_request_lifecycle.py -v
```
Earlier `benchmarks/` are isolated diagnostics and comparison evidence, not
additional runtimes. Some still have local resolvers and compilers; those are
not proof that the current base implements every feature. Scoped table/field usage is now integrated for single-measure queries. The
previous experiments covering mixed measures, arbitrary multi-table composition and row-cardinality contracts,
durable publication and branch governance, and item-receipt semantics remain
independently verified concepts, not all integrated in this runtime. Promote a common primitive once and re-test it through a registered
expansion before claiming it is part of the base. Keep historical counterexamples
and independent test oracles independent.

## Internal-only scene entry (shared runtime)

A complete business Guide may need an installed child capability without permitting
ordinary callers to skip the parent workflow. Optional manifest
`visibility: "internal"` excludes the scene from public alias matching;
omitted/public retains existing behavior. A trusted parent adapter still uses
`dispatch_pinned` with the exact registered scene address, checked capability,
actor and snapshot. This is an entry-policy boundary, not a second runtime or
an untrusted-code sandbox. The [connected three-act invoice expansion](EXPENSE_RECON_READONLY.zh.md)
uses the existing capability-grant sets as exact scope coordinates and the
Query Tool's checked row scope. A PAUSED request remains non-resumable in the
current ledger; per-item evidence and external-write recovery are later work.

## Optional execution DLC contract

The expense example admits a trusted query-capability factory at installation.
Its registered graph, Guide and access checks do not depend on Wren. The
[flagship showcase](FLAGSHIP_SHOWCASE.zh.md) demonstrates a Wren refSql execution
adapter that independently verifies a closed transparent projection wrapper
around the already authorized parameterized SQL. This is narrower than
arbitrary native Wren semantic-plan equivalence. Optional experiments have
separately installed dependencies; the base remains stdlib-only.

## Meeting reschedule / 会议改期资料片

The [meeting-reschedule evidence](../benchmarks/meeting_reschedule/README.md) binds a registered Guide to a reusable resource monitor. The business notice sequence and rescheduling conditions are expansion content; the generic resource-pool mechanism is a reusable capability. Admission, current effective head, actual occupation, and acknowledgement remain distinct. The synthetic scenario is not a production UnifiedHost publication.
