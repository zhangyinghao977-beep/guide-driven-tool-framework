# Actual SQL access-scope validation / 实际 SQL 访问范围校验

2026-12-26 · Research prototype. The prior reference is
`3c10d5dc0084bb2bf2c8cebfa7c0b9ad3eeb7793`. No production data, deployment, or
real authentication is used.

## Boundary

In the previous core, Verify checked the structured plan. Execute then
compiled SQL, so a deliberately faulty trusted compiler could drop a required
row predicate without being caught. The fix checks the actual artifact,
not just the proposed plan or the resulting number.

- Access captures an immutable authorization snapshot on the first actual
  permission check, not when binding Prepare. If a Guide omits Access, the
  first remaining permission check captures it. Per the chosen policy,
  changes **before** that check affect the current request; revocation
  after the check affects subsequent operations, without cancelling a
  previously authorized query. This is a local operation-level policy, not
  a real concurrent transaction or remote revocation guarantee. The earlier
  independent fallback experiment tested a stricter immediate-revocation
  policy; its historical observations remain unchanged.
- Verify validates the proposed plan, compiles once and independently parses
  the emitted closed SQL grammar. The verifier derives the expected access and
  use contract from the confirmed order, authoritative knowledge and checked
  grant, not from compiler-generated text.
- Execute rechecks authorization against the same grant and independently
  validates the same frozen SQL and bound parameters before database access.
  A Guide that skips Verify cannot bypass this boundary.
- The actual physical tables, projections, aggregate/grouping grain, JOIN
  links, predicate placement (WHERE / ON / EXISTS), scope and typed parameters
  must match. Equivalent conjunction ordering is accepted; unsupported syntax
  or additional/missing clauses are rejected conservatively. Rejected SQL is
  not recorded as executed; internal audit identifies SQL_SCOPE_MISMATCH.

This is [a deliberately limited structural verifier](../prototype/sql_scope.py)
for the [current graph query](../prototype/graph_query.py), not an arbitrary
SQL AST parser or proof of semantic equivalence. The original flat v1
data-query example remains a historical control; today's change applies to
the current graph-query execution path. The trusted knowledge authority can
still be internally consistent and wrong. The separate known issues of
content binding to release labels, table-level usage branches and explicit
multi-metric/composition contracts are not resolved by this change.

## Reproduce

```bash
python -m unittest discover -s prototype -p "test_sql_scope.py" -v
python -m unittest discover -s prototype -p "test_*.py" -q
```

The six test methods include isolated faults: omitted row scope, switched or
widened branch parameters, wrong month, unregistered field/table, OR instead
of AND, extra syntax/parameters, missing JOIN/EXISTS predicates, changed key
or grouping, and bypass of Verify. Legal AND order changes pass and the
compiler runs once per operation. Before-check revocation is denied;
after-check revocation permits the already-authorized operation and denies
the next. An in-place change of a mutable grant fixture does not change the
frozen grant.

### Physical database scale (independent cohorts)

```bash
GUIDE_SQL_SCOPE_DOMAINS=3000 python -m unittest discover -s prototype -p "test_sql_scope.py" -v
```

PowerShell: first set `$env:GUIDE_SQL_SCOPE_DOMAINS="3000"`, then run unittest.
On the default CI run the scale fixture has three domains. In the full replay,
3,000 independently named domains have 9,000 actual physical SQLite tables,
48,000 synthetic rows, and a separately registered graph per domain. Each
cohort contains 3,000 requests; the SQLite trace, not only the application
receipt, is checked to confirm whether SQL ran.

| Cohort | Expected and observed disposition | SQL statements executed |
| --- | ---: | ---: |
| Authorized North aggregate | 3,000 correct results (3 per request) | 3,000 |
| Registered three-table query | 3,000 correct results (Fiction: 1 per request) | 3,000 |
| Wrong branch binding, otherwise legal SQL | 3,000 denied | 0 |
| Compiled query points to a different physical domain | 3,000 denied | 0 |
| Required authorized-branch filter removed | 3,000 denied | 0 |

These are independent cohorts in one controlled run, not a claim of
production leakage rates, arbitrary schema expressiveness, model/RAG
performance or a speed benchmark. The tests deliberately retain actual query
execution and separate knowledge, compiler and verification responsibilities.
