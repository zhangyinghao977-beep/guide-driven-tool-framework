# Base game / DLC / expansion · 本体、DLC、资料片

The base must be playable: it implements a common mechanism once, rather than
asking each business expansion to invent a dispatcher, knowledge graph or FSM.

| Layer | Current reference implementation |
| --- | --- |
| Base | `knowledge_graph.py`, `bitmap_graph.py`, `knowledge_catalog.py`: explicit knowledge, dependency and Guide/Tool contracts. `framework.py`: MainGuide transitions, exception, cleanup and detached node input. `unified_host.py`: registered runtime, publication and dispatch. `recovery_ledger.py` + `request_ledger.py`: one event/transition ledger with request admission. |
| Reusable DLC | Actual Tool implementations and optional optimizations: SQL parsing/execution, OCR or routing, compact indexes, specialized policies. A capability is installed independently of publication or authorization. |
| Expansion | Business knowledge, field-use constraints, permissions, declared Guides and recovery evidence; e.g. library query, document routing, reservation and receiving. `graph_query.py` is the bounded library-query implementation (including its compatibility import of Graph), not a second knowledge runtime. |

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
not proof that the current base implements every feature. In particular the
table-level/field-use tree and multiple metric scopes, complete multi-table
composition, durable publication and branch governance, and item receipt
semantics are independently verified concepts, not all integrated in this
runtime. Promote a common primitive once and re-test it through a registered
expansion before claiming it is part of the base. Keep historical counterexamples
and independent test oracles independent.
