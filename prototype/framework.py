"""A small synchronous MainGuide runner, independent of business objects."""
from dataclasses import dataclass, field
from copy import deepcopy
from typing import Callable, Mapping, Any

@dataclass(frozen=True)
class Step:
    outcome: str
    updates: Mapping[str, Any] = field(default_factory=dict)

@dataclass(frozen=True)
class Node:
    run: Callable[[dict], Step]
    next: Mapping[str, str]
    on_error: Mapping[type[Exception], str] = field(default_factory=dict)
    finally_run: Callable[[dict], None] | None = None

@dataclass(frozen=True)
class Receipt:
    operation_id: str
    status: str
    next_action: str | None
    trace: tuple[tuple[str, str], ...]

@dataclass(frozen=True)
class Guide:
    start: str
    nodes: Mapping[str, Node]
    terminals: Mapping[str, tuple[str, str | None]]

    def __post_init__(self):
        if self.start not in self.nodes or set(self.nodes) & set(self.terminals):
            raise ValueError("invalid start or overlapping terminal")
        valid = set(self.nodes) | set(self.terminals)
        for node in self.nodes.values():
            if not set(node.next.values()) <= valid:
                raise ValueError("unknown transition target")
            if not set(node.on_error.values()) <= set(node.next):
                raise ValueError("exception outcome has no transition")

class MainGuide:
    def __init__(self, guide: Guide, max_steps: int = 32):
        if max_steps < 1:
            raise ValueError("max_steps must be positive")
        self.guide, self.max_steps = guide, max_steps

    def run(self, operation_id: str, request: Mapping[str, Any]) -> Receipt:
        context = {"request": deepcopy(dict(request)), "operation_id": operation_id}
        trace = []
        current = self.guide.start
        for _ in range(self.max_steps):
            node = self.guide.nodes[current]
            try:
                step = node.run(deepcopy(context))
                if not isinstance(step, Step) or step.outcome not in node.next:
                    outcome = "undefined_outcome"
                elif {"request", "operation_id"} & set(step.updates):
                    outcome = "reserved_context_key"
                else:
                    context.update(deepcopy(dict(step.updates)))
                    outcome = step.outcome
            except Exception as exc:
                outcome = next(
                    (node.on_error[kind] for kind in type(exc).__mro__
                     if kind in node.on_error), "unhandled_exception"
                )
            finally:
                if node.finally_run:
                    try:
                        node.finally_run(deepcopy(context))
                    except Exception:
                        outcome = "cleanup_failed"
            trace.append((current, outcome))
            if outcome not in node.next:
                return Receipt(operation_id, "GUIDE_EXCEPTION", "manual_review", tuple(trace))
            current = node.next[outcome]
            if current in self.guide.terminals:
                status, action = self.guide.terminals[current]
                return Receipt(operation_id, status, action, tuple(trace))
        return Receipt(operation_id, "STEP_BUDGET_EXHAUSTED", "manual_review", tuple(trace))

def standard_tool_guide(*, prepare, propose, inspect, execute, check_receipt,
                        execution_errors=None, cleanup=None):
    """One reusable MainGuide template; SubGuide supplies business handlers and hooks.

    This is a sample flow, not a requirement that every tool use these five nodes.
    """
    return Guide("prepare", {
        "prepare": Node(prepare, {"ready": "propose", "clarify": "clarify", "deny": "denied"}),
        "propose": Node(propose, {"proposed": "inspect"}),
        "inspect": Node(inspect, {"accepted": "execute", "deny": "denied"}),
        "execute": Node(execute, {"executed": "receipt", "conflict": "conflict",
                                  "timeout": "dispatch_exception"},
                        on_error=execution_errors or {}, finally_run=cleanup),
        "receipt": Node(check_receipt, {"confirmed": "confirmed", "unconfirmed": "dispatch_exception"}),
    }, {
        "clarify": ("NEEDS_CLARIFICATION", "confirm_request"),
        "denied": ("DENIED", None),
        "conflict": ("CONFLICT", "review_request"),
        "confirmed": ("CONFIRMED", None),
        "dispatch_exception": ("DISPATCH_ABNORMAL", "reconcile_or_handoff"),
    })
