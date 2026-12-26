# Request lifecycle: base game, DLC, expansion (design experiment)
 
This is an isolated experiment against the existing MainGuide and reservation
SubGuide, not a new production server or a change to the main runtime.

| Layer | Responsibility |
| --- | --- |
| Base / 本体 | Knowledge, registered tool/guide interfaces, generic dispatch, server-issued request ID, immutable admitted request, owner binding, state transitions, single claim and receipt routing. |
| DLC / 单项工具 | Implement reusable capabilities: query execution, reservation insert, read-back, OCR. These are not entire business workflows. |
| Expansion / 业务资料片 | Compose registered tools and Guides with business knowledge, access scopes, permitted transitions, receipt semantics and recovery decisions. No core rewrite for one scenario. |

## Design
A client sends its request and a correlation nonce (not an identity or a
permission). An authenticated server allocates questionid and binds it to the
original request, authenticated owner and registered capability. Repeating the
same begin after a lost reply returns the same questionid. Reusing a nonce
with changed content does not overwrite the admitted request. A new request
has a new nonce and questionid. A clarification could append an explicit
request revision; no revision protocol is implemented here.

The independent access decision is taken at the first dispatch permission
check, not when allocating a questionid. The nonce and questionid confer no
authority. The authenticated identity and authorization callback are trusted
fixture inputs; there is no network/session authentication implementation.
Node adapters receive detached data; only existing Step updates are propagated.
This prevents incidental mutations of shared Python context, not arbitrary
malicious Python code or access to independently held resources.

The generic local ledger claims NEW -> RUNNING once. A known result becomes
CONFIRMED/DENIED/etc.; an uncertain dispatch becomes UNKNOWN. Repeated dispatch
of an existing request reports its lifecycle state, not re-execution. The
expansion can register authorized reconciliation: query business evidence and
confirm a previously committed write, or leave UNKNOWN. Lack of a remote
record is never proof that another write is safe. The query expansion does
not retain result values in the lifecycle ledger. A new query can retrieve new
data with its own ID and access check. A status receipt is not a cached query
result.
 
The reservation expansion calls the current repository's reservation SubGuide
with server-bound actor information and existing readback logic; it uses a
separate synthetic SQLite side-effect database. The query expansion is a small
SQL demonstration targeting this lifecycle contract, not a re-test of the
9,000-table schema index or existing full query compiler.

Known boundaries: local transactional claim only, not distributed leases,
actual process-crash detection or external exactly-once semantics. If a worker
dies after claiming but before recording the outcome, RUNNING must not be
blindly retried. A trusted worker supervisor must establish that the previous
worker cannot still execute before routing that request to UNKNOWN and
business recovery. This experiment does not implement that supervisor or
prove the truth of business evidence. Reconciliation of an ABSENT observation
stays UNKNOWN, including eventual consistency. Explicit native idempotency
and separately authorized receipt access belong to their respective service
and business contracts. Do not interpret the test as production security.

## Reproduce
From the root:
```bash
python experiments/request_lifecycle/run.py
```
Six separately defined cohorts of 3,000 request cases each; a separate cohort
of 300 pairs of competing SQLite connections checks full dispatch, and one
restart control checks an unfinished claim without proof of worker loss.
The query fixture always returns 3 if correctly scoped; the other branch
contains 90. Results are synthetic, not cumulative with other experiments.
See [results.json](results.json). No database artifacts or business data
are committed.
