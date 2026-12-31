# Execution follow-up: draft, delivery, cache and fresh reads
## 数据查询资料片：执行与历史复用补充（2026-12-31）

Four independent, reproducible synthetic experiments using the existing Tool core. No production records, proprietary documents, generated databases, model weights, or actual company service are included. These do not claim general SQL parsing, natural-language understanding, live authorization, deployed performance, or a second runtime.

**Design principle:** preserve the original request and current approved interpretation; separately verify actual SQL and parameters, then deliver within that request's scope. Internal redundancy is allowed when authorized and useful. A historical SQL draft is not historical truth or authorization. Current source data, knowledge and permissions remain distinct inputs.

## Responsibility boundaries / 职责与复用边界

**Ordered growth (有序熵增):** new evidence should refine the contract of the responsible component. It should not automatically create another component or duplicate an existing runtime. Separate source-data changes, source-contract changes, published knowledge, historical SQL templates, cached snapshots and current access grants.

**有序熵增：** 新经验首先用于修正对应职责的规则，而不是遇到一个问题就增加一个模块。数据库数据、字段业务含义及结构、已发布知识、历史 SQL 模板、结果快照和当前权限，分别属于不同的状态与版本边界。

| Boundary / 边界 | Contract (English) | 职责（中文） |
|---|---|---|
| Source–knowledge version compatibility / 数据库与知识库版本对齐 | Compare the authoritative source contract with the published knowledge for the objects used by the request. A schema or meaning change invalidates affected dependencies; ordinary row updates need not invalidate a compatible SQL template. If compatibility cannot be established, pause the affected path. | 数据库结构或业务口径发生变更时，核对本次请求所依赖的知识版本是否仍适用。普通数据增删改不必废弃兼容的 SQL 模板；无法确认兼容时暂停受影响的路径。 |
| Local rebuild / 局部重建 | Preserve stable knowledge IDs, unaffected relationships and compatible templates. Update the impacted knowledge/index dependencies and revalidate the actual SQL before reuse. Broader changes may require broader rebuilds. | 保留未变更知识、关系和兼容模板；按影响范围修订知识及索引，再核验实际 SQL。若核心定义改变，重建范围可以扩大。 |
| Request freshness / 查询时效 | Expose a configurable request preference, for example `allow_cache` or `force_fresh`. A cache hit requires compatible semantics, sufficient authorized coverage, acceptable snapshot age and current authorization. The server enforces its maximum age and access policy; report the actual snapshot or current read. | 预留客户端查询参数，例如允许缓存或强制实时取数。缓存复用须满足口径、获准覆盖范围、有效期及当前权限；服务器仍执行权限与时效上限，并注明返回的是哪个快照或本次实时查询。 |
| Template versus result / 模板与结果 | A historical SQL statement is reusable procedural knowledge, not a current value or authorization. On changed query conditions or a fresh-read request, rebuild or rebind as needed, verify current meaning and access scope, then read the appropriate source. Authorized spare rows remain optional; deliver only the requested scope. | 历史 SQL 是可复用的查询经验，并非当前结果或授权。查询条件改变或要求实时取数时，按需重新绑定或生成 SQL，校验当前口径与范围后重新查询。可保留获准且有用的冗余，但交付仍遵守请求范围。 |

Example / 示例：a duration column changes from minutes to hours while retaining its name and integer type. A physical column fingerprint alone does not expose that semantic change. If the authoritative source contract is updated but the published knowledge is still old, this is a **cross-system version synchronization issue**, not necessarily an error in the knowledge that was valid for the old version. Reconcile the affected field and its dependent templates; do not silently label a cached result as live. If the source never announces or exposes the meaning change, independent external evidence is still required.

若一个时长字段由分钟改为小时，却保留列名和整数类型，单纯检查物理字段结构不够。如果数据库契约已经更新而知识库尚未同步，这是**系统间的版本差**，不等于旧版知识原本就错了。应校正受影响字段及依赖模板；若外部变化未被登记、暴露或观察到，内部校验无法保证自动发现。

These are design contracts and illustrative parameter names, not a claim that automatic database–knowledge synchronization or a deployed API with these names has been implemented. The four existing synthetic tests below retain their original evidence and denominators.

以上是架构职责与可配置参数的示意，并非已实现自动版本同步或已上线同名 API 的声明。下方四项实测均保留原实验条件与分母，不将新设计说明冒充新增实测。

## 中文实验导读 / Chinese evidence overview

以下是四份独立研究的中文导读；详细对照、耗时和原始记录入口见后面的英文实测章节。

- **两层量词与关联：** 3,000 域、9,000 张实际 SQLite 表、501,000 行。六种已登记关系与过滤形态中，两种构造方式分别在每种形态下 3,000/3,000 与独立行级真值一致。七类错误合同各拦截 18,000 次；绕过组合键校验时 12,000/18,000 金额错误。共同使用错误知识仍可能产生静默错误。
- **排名交付与旧稿修订：** 3,000 表、79,200 行。旧故障模型中模板复用和缺缓存重算分别有 1,200 次超量交付；修正后三条路径各 3,000/3,000 正确。N+1 是实验策略，不是读取上限；可保留合规有效的冗余，交付则严格满足请求。
- **缓存时效与覆盖：** 3,000 源表、240,000 旧行与 243,000 当前行，另有 3,000 缓存表。16 组各 3,000；仅凭有效期的负对照有七组出错，三个正确策略在每组均 3,000/3,000 符合获准快照及权限。覆盖充分的已保存 Top10 可提供 Top4；不足则重查。缓存命中不一定比实时取数更快。
- **历史 SQL 与实时查询：** 3,000 表、84,000 行，12 个独立场景各 3,000。三种实际数据变更各 3,000 次，旧值全错，重用已核验模板再查询与重新构造 SQL 均全部正确。当前实验只使用确认槽位和模拟授权，不等于语义历史检索、真实生产权限或任意 SQL 的证明。

**复现 / Reproduce from repository root (Python 3.10+, standard library only):**

```sh
python benchmarks/query_reference_frame/execution_followup/reproduce.py --domains 30
python benchmarks/query_reference_frame/execution_followup/reproduce.py --domains 3000
```

The first command is a smoke test; the second compares deterministic outcomes to the four recorded snapshots, excluding timing. Outputs go to a fresh temporary directory, not over recorded evidence.

## 1. Nested relationship rules / 两层量词与关联
[Source](nested_quantifiers.py) · [Recorded evidence](nested_quantifiers.recorded.json)

3,000 domains, 9,000 physical SQLite tables, 501,000 rows and 6,000 composite foreign keys. On each of six registered quantifier/filter shapes (exists, no match, some non-match; eligible posted child with or without non-NULL code), deterministic relationship construction and six fixed SQL templates each match an independent raw-row oracle 3,000/3,000. The two method runs consume the same data, not independent additive populations.

- Seven deliberately malformed SQL/contract families each rejected 18,000/18,000 before query execution: outer and inner quantifier, missing composite organization key, non-NULL rule, scope, version, required field grant. In separate read-only bypass controls, dropping the composite key changes 12,000/18,000 amounts; the other 6,000 happen to agree. Equality of amounts alone does not verify JOIN grain or predicate placement.
- The original one-level Reader rejects all 3,000 nested NB statements; the experiment uses a closed extension of the existing Reader, not a general parser. A coherent wrong registered rule passes constructor/verification yet produces 3,000/3,000 wrong values; fixed-template behavior under that corruption is not asserted.
- Local median constructor vs template drafting 106.4 vs 14.2 μs, whole measured local path 464.0 vs 370.6 μs. Neither includes natural-language interpretation, actual authorization infrastructure, model/network or template maintenance.

## 2. Delivery boundary / 排名交付与旧稿修订
[Source](ranking_delivery.py) · [Recorded evidence](ranking_delivery.recorded.json)

3,000 physical tables, 79,200 rows, five boundary cases with 600 domains each; fixed 7-row sample checks after scale. Original request admission uses RequestLedger and operations run in MainGuide. Confirmed replacement slots are supplied by the fixture; direct SQL creation and independently patched old SQL agree 3,000/3,000, and unpatched stale SQL rejected 3,000/3,000. This is not proof that an unassisted question ID retrieves full conversation or that arbitrary natural-language correction is reliable.

| Path | Legacy fault model correct | Repaired fixture correct |
|---|---:|---:|
| First query | 3000/3000 | 3000/3000 |
| Reuse template | 1800/3000 | 3000/3000 |
| Recompute on cache miss | 1800/3000 | 3000/3000 |

Each faulty reuse/recompute arm over-delivers in 1,200 cases; repaired fixture 0. The sample exactly reproduces modeled returned/ delivered counts of 5/4, 6/5, 5/5 and corrected 5/4 in all three paths. A stable secondary vendor key defines exactly-N in these examples, not an inclusive business tie rule. 12 incompatible cache/SQL contracts each stop 3,000 times before query; a separate same-key wrong amount control still passes shape checking. Internal consistency does not prove source truth.

**Important distinction:** N+1 is this experiment's chosen continuation-detection strategy, **not an architectural upper bound on internal reads**. The service may intentionally acquire or separately retain more material if authorized and useful. The user's N limits delivery; a template must not mistake a probe count for N. A cache can preserve a separate scoped prefix with its coverage. This repair fixture clips before writing its delivery cache and cannot prove that a future Top-4 request automatically leaves a Top-10 buffer in real deployments. SQL LIMIT bounds result rows, not physical rows scanned.

## 3. Cache applicability and freshness / 缓存的时效与覆盖
[Source](cache_coverage.py) · [Recorded evidence](cache_coverage.recorded.json)

3,000 source tables, 240,000 old / 243,000 current rows; separate 3,000 hot cache tables and 120,000 cached detail rows. 16 distinct cohorts of 3,000 each. The 30-minute policy is configurable, not an empirical production TTL. A request can require a fresh read or tighter age without bypassing independent simulated authorization. Compare narrowly scoped age-only negative control, exact-query cache, coverage-aware reuse with cold materialization, and coverage-aware hot detail.

- Age-only wrong in seven cohorts, each 3,000 (larger ranking without coverage, refund changes, date/month changes, and unauthorized detail reuse context). Exact/coverage/hot methods each 3,000/3,000 correctly handle each cohort, including denial if the whole request is denied.
- Same ranking Top-10 → Top-4 can return from an already materialized prefix, zero source queries. Top-15 with only the incomplete prefix must reread. Complete authorized detail can be locally queried for a narrower refund condition. A different date reference frame or month cannot be inferred complete merely because a column exists. Force-fresh overrides available buffers; 10-, 30-, 60-minute and tighter caller policy fixtures distinguish expiration.
- Correctness evaluated relative to the **permitted delivered snapshot**, not falsely asserting that fresh and cached facts coincide after source changes. All arms re-check current simulated authorization. A local detail cache is an optional capability, not a claim about the existing application.
- Actual local median for Top-10 → Top-4 exact source read 83.9 μs vs prefix reuse 23.8 μs; no initial buffer build cost in hit latency. For expanded Top-15 with full details exact source read 70.4 μs, cold local SQL 228.9 μs, hot local SQL 94.9 μs. Serialized median 219 B prefix vs 1,390 B detail (not RAM); database page allocation 12,849,152 B per source/hot database. Proof of applicability does not establish that reuse is cheaper. Choose path by actual costs, and do not retain unnecessary detail or bypass authorization.

## 4. Fresh reads with historical SQL / 复用查询经验而非历史数值
[Source](live_sql_templates.py) · [Recorded evidence](live_sql_templates.recorded.json)

3,000 physical SQLite tables, 84,000 initial and final rows. Actual INSERT, UPDATE and DELETE each 3,000, with queries after each mutation. Twelve independent scenarios, 3,000 each. Reuse RequestLedger, MainGuide and the actual Reader; the fixture provides already confirmed semantic slots and current grant. Historic log contains SQL text only. Historical numeric result is a separate negative control, not a log retention policy.

- Data unchanged: historical value happens to coincide in 3,000, but no evidence of current read. After each actual mutation, old value wrong 3,000/3,000, while template+fresh read and fresh construction each correct 3,000/3,000.
- New month/authorized company rebind current parameters; unrelated knowledge version change re-verifies unchanged current contract. Net/gross, date role and refund rule changes deliberately lack a compatible registered template, so reconstruct. Unchecked old SQL on live data in each of those three cohorts wrong 3,000/3,000. Wrong historical index (3,000) rejected by independent check and reconstructs correctly. Current denied authorization prevents SQL in 3,000/3,000.
- Timing uses alternating method order and disabled SQLite prepared-statement cache. For insert cohort median whole local path new construction 100.0 μs, historical template 99.7 μs; misindexed fallback 98.8 vs 133.15 μs. Simple deterministic SQL is already cheap. Complex semantic reconstruction savings need separate measurement; do not confuse fresh-read template reuse with result cache hit.

## Shared responsibility and evidence boundaries

- Knowledge owns explicit field/association/rule semantics; the workflow owns request revision, execution and delivery; SQL templates propose artifacts, never grants. Separate semantic applicability, permission, coverage, data freshness, and decision cost. Actual current read is required when requested; configurable age cannot cure wrong query meaning.
- Current confirmed slots, grants, version and cache provenance are trusted fixture inputs. The shared bad-knowledge and wrong-value-cache controls show why open-system correction remains necessary. No actual production IAM, arbitrary SQL, general NLP retrieval (including RAG), distributed transactions, autonomous cache coherence or production performance is claimed.
- No data or engine is added to the core. These four experiments extend the authorized data-query business expansion only. Each scale, denominator, and recorded timing belongs to its own experiment; do not add them together as one population or compare with unrelated timings.
