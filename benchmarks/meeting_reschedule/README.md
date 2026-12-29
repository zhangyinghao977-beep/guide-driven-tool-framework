# Meeting reschedule expansion / 会议改期资料片

This scenario belongs to the Tool framework: registered business knowledge and a MainGuide/SubGuide determine when to reconcile dependent resource requests. The resource monitor itself is an optional reusable capability, not an independent agent or another dispatcher. The [existing reservation scene](../../prototype/reservation_guide.json) demonstrates the ordinary write/readback boundary; this follow-up is separate **experiment-layer evidence**, not an alteration of the production reservation scene.

## Run / 复现

The generic resource monitor is reused from the public Hongchenxian snapshot; it is not copied here. Clone it into a separate location and pin the tested revision.

```sh
git clone https://github.com/zhangyinghao977-beep/hongchenxian-prototype.git hongchenxian-resource
git -C hongchenxian-resource checkout --detach 453a49ce6fb65bd08d947b0aa5ba2e4465d09cf4
python -B benchmarks/meeting_reschedule/run_followup_tests.py --prototype-root hongchenxian-resource --out followup_rerun.json
python -B benchmarks/meeting_reschedule/dispatch_valid_head_probe.py --prototype-root hongchenxian-resource --review-root benchmarks/meeting_reschedule --out dispatch_rerun.json --count 3000
python -B benchmarks/meeting_reschedule/guide_dispatch_probe.py --resource-root hongchenxian-resource --out guide_rerun.json --count 3000
python -B benchmarks/meeting_reschedule/test_dispatch_boundary.py --resource-root hongchenxian-resource
```

## Actual Guide integration / 实际接线

[meeting_guide.json](meeting_guide.json) registers the two tools and the MainGuide/SubGuide. [guide_dispatch_probe.py](guide_dispatch_probe.py) binds them through the existing `Graph.build_guide` and `MainGuide`. The record tool admits a notice into a scoped graph. Unresolved predecessor, conflict or denial bypasses the resource step. Only the verified current head enters the registered reconciliation tool. Its receipt says requests have been reconciled, not that a booking is complete. The resource-pool API still checks actual acquisition, withdrawal, separate release, and fresh observation. No core or existing reservation runtime file was changed.

| Situation | Cases passed | Observation |
|---|---:|---|
| N3 before N2 | 3,000/3,000 | No obsolete Thursday request; unmatched C2 cannot confirm |
| Granted N2 superseded | 3,000/3,000 | Late C2 historical; separate cancellation acknowledgement |
| N2 remains current | 3,000/3,000 | Valid C2 confirms Thursday |
| Queued N2 superseded | 3,000/3,000 | Withdraw old queue entry |
| Independent meeting | 3,000/3,000 | Progress continues; wrong-scope and changed same-ID notices denied |

[Guide-backed run results](guide_recorded.json) include actual SQLite row counts and separately counted Guide receipts. [Prior dispatch results](dispatch_recorded.json) and [prior follow-up results](followup_recorded.json) are preserved from the original snapshot. The business counters and SQLite row counts match the prior five cohorts. Do not add these historical denominators together; they exercise different entry paths.

## Definitions / 定义

N3 arriving before N2 creates an unresolved dependency, not a valid execution position. When the missing predecessor arrives, explicit supersession determines the current head: N2 is still historical evidence, but it must not be re-executed. The actual resource occupation is a separate fact. A queued, ungranted request may be withdrawn; an already-granted request must be released with a bound acknowledgement. Rejected inputs do not join the admitted event chain. The fixture records unmatched receipts in memory only.

业务流程属于 Tool 资料片；资源池监控、原文与日志属于共通机制。N2 补位但已被 N3 替代时，仅保留历史，不再次申请资源。既有资源占用的真实解除依然要求回执。MainGuide 只在有效事件成立时才调用资源子流程。

Original public counterexamples: [Monika](https://github.com/zhangyinghao977-beep/hongchenxian-prototype/issues/1#issuecomment-8131346854), [WTN](https://github.com/zhangyinghao977-beep/hongchenxian-prototype/issues/1#issuecomment-8158690399). [Original evidence at pinned commit](https://github.com/zhangyinghao977-beep/hongchenxian-prototype/tree/453a49ce6fb65bd08d947b0aa5ba2e4465d09cf4/experiments/issue1_followup) remains reproducible. The original randomized predecessor matrix reshuffles its input, so not every trial is reversed; the later dispatch cohorts explicitly enumerate all three N3-before-N2 permutations.

Boundaries: synthetic sequential local experiment, trusted fixtures, actual Graph/MainGuide and Pool/SQLite; not a UnifiedHost production scene, authorization proof, durable notice inbox, concurrent graph mutation, live provider, distributed recovery, or full booking transaction. Initial projector rules are only registered for N2/N3; other cases require explicit registration. No automatic booking carry-over is assumed.
