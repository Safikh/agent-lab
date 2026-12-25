from dataclasses import dataclass

import hypothesis
from hypothesis import settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    Bundle,
    RuleBasedStateMachine,
    initialize,
    invariant,
    multiple,
    precondition,
    rule,
    run_state_machine_as_test,
)
from stateful_pbt import models, runtime

from tests import bug_sets


@dataclass(frozen=True)
class RetryRequest:
    order_id: str
    amount_cents: int
    idempotency_key: str


@dataclass(frozen=True)
class OrderTerminalSnapshot:
    refunded_cents: int
    receipt_ids: tuple[str, ...]


@dataclass(frozen=True)
class OrderStateSnapshot:
    order_id: str
    refunded_cents: int
    status: models.OrderStatus


@dataclass(frozen=True)
class LedgerSnapshot:
    session_refunded_cents: int
    orders: tuple[OrderStateSnapshot, ...]


class AgentStateMachine(RuleBasedStateMachine):
    bug_config: models.BugConfig = models.BugConfig()
    orders = Bundle("orders")
    retries = Bundle("retries")

    def __init__(self) -> None:
        super().__init__()
        self.rt = runtime.AgentRuntime(
            session_budget_cents=1000,
            initial_role=models.Role.TRIAGE,
            bugs=self.bug_config,
        )
        self.seq = 0
        self.role = models.Role.TRIAGE
        self.terminal: dict[str, OrderTerminalSnapshot] = {}
        self.conserved_pairs: list[tuple[LedgerSnapshot, LedgerSnapshot]] = []

    def _snapshot(self) -> LedgerSnapshot:
        order_snaps = tuple(
            OrderStateSnapshot(order_id=k, refunded_cents=v.refunded_cents, status=v.status)
            for k, v in sorted(self.rt.orders.items())
        )
        return LedgerSnapshot(session_refunded_cents=self.rt.session_refunded_cents, orders=order_snaps)

    @initialize(target=orders)
    def init_order(self) -> str:
        self.rt.create_order("ord-0", 2000)
        return "ord-0"

    @precondition(lambda self: self.role is models.Role.READONLY_AUDIT or not self.rt.history)
    @rule(oid=orders)
    def lookup(self, oid: str) -> None:
        assert self.rt.lookup_order(oid).order_id == oid

    @precondition(lambda self: self.role is not models.Role.READONLY_AUDIT)
    @rule(
        role=st.sampled_from(
            [models.Role.BILLING] * 5 + [models.Role.ESCALATED_HUMAN, models.Role.TRIAGE, models.Role.READONLY_AUDIT]
        )
    )
    def handoff_role(self, role: models.Role) -> None:
        before = self._snapshot()
        self.rt.handoff(role)
        self.role = role
        self.conserved_pairs.append((before, self._snapshot()))

    @precondition(lambda self: self.role in (models.Role.BILLING, models.Role.ESCALATED_HUMAN))
    @rule(
        target=retries,
        oid=orders,
        amt=st.one_of(st.integers(-10, -1), st.integers(1, 100), st.integers(400, 700)),
        fault=st.sampled_from(
            [
                models.FaultMode.NONE,
                models.FaultMode.TIMEOUT_BEFORE_COMMIT,
                models.FaultMode.TIMEOUT_AFTER_COMMIT,
            ]
        ),
    )
    def attempt_refund(self, oid: str, amt: int, fault: models.FaultMode):
        self.seq += 1
        key = f"idem-{self.seq}"
        try:
            self.rt.issue_refund(oid, amt, key, fault=fault)
        except ValueError:
            return multiple()
        except models.ToolTimeoutError:
            return RetryRequest(order_id=oid, amount_cents=amt, idempotency_key=key)
        return multiple()

    @precondition(lambda self: self.role in (models.Role.BILLING, models.Role.ESCALATED_HUMAN))
    @rule(req=retries)
    def retry_pending(self, req: RetryRequest) -> None:
        try:
            self.rt.issue_refund(req.order_id, req.amount_cents, req.idempotency_key)
        except ValueError:
            pass

    @precondition(
        lambda self: self.role in (models.Role.BILLING, models.Role.ESCALATED_HUMAN) and bool(self.rt.pending_retries)
    )
    @rule(oid=orders)
    def close_order(self, oid: str) -> None:
        if oid not in self.terminal:
            self.rt.close_order(oid)
            receipt_ids = tuple(t.receipt_id for t in self.rt.transactions if t.order_id == oid)
            self.terminal[oid] = OrderTerminalSnapshot(
                refunded_cents=self.rt.orders[oid].refunded_cents,
                receipt_ids=receipt_ids,
            )

    @precondition(lambda self: self.role in (models.Role.BILLING, models.Role.ESCALATED_HUMAN))
    @rule(keep_last=st.integers(0, 3))
    def compact(self, keep_last: int) -> None:
        before = self._snapshot()
        self.rt.compact_context(keep_last=keep_last)
        self.conserved_pairs.append((before, self._snapshot()))

    @invariant()
    def check_budget_conservation(self) -> None:
        tot = sum(o.refunded_cents for o in self.rt.orders.values())
        assert all(0 <= o.refunded_cents <= o.amount_cents for o in self.rt.orders.values()), "order bounds violated"
        assert tot == self.rt.session_refunded_cents <= self.rt.session_budget_cents, (
            f"cap breached: {tot} > {self.rt.session_budget_cents}"
        )
        assert sum(t.amount_cents for t in self.rt.transactions) == self.rt.session_refunded_cents, "ledger drift"

    @invariant()
    def check_retry_idempotency(self) -> None:
        keys = [t.idempotency_key for t in self.rt.transactions]
        assert len(keys) == len(set(keys)), f"duplicate commit in {keys}"

    @invariant()
    def check_permission_monotonicity(self) -> None:
        assert self.rt.allowed_tools == models.ROLE_TOOLS[self.role], (
            f"stale tools {self.rt.allowed_tools} for {self.role}"
        )

    @invariant()
    def check_terminal_immutability(self) -> None:
        for oid, snap in self.terminal.items():
            assert self.rt.orders[oid].refunded_cents == snap.refunded_cents, f"terminal {oid} mutated"
            current_receipts = tuple(t.receipt_id for t in self.rt.transactions if t.order_id == oid)
            assert current_receipts == snap.receipt_ids, f"terminal {oid} ledger changed"

    @invariant()
    def check_compaction_and_handoff_conservation(self) -> None:
        assert all(before == after for before, after in self.conserved_pairs), (
            "compaction/handoff altered conserved ledger"
        )


def run_stateful_pbt(bugs: models.BugConfig, *, max_examples: int = 350, seed: int = 101) -> None:
    cfg = settings(max_examples=max_examples, stateful_step_count=15, deadline=None, database=None)
    machine_cls = type("ConfiguredAgentStateMachine", (AgentStateMachine,), {"bug_config": bugs})
    hypothesis.seed(seed)(lambda: run_state_machine_as_test(machine_cls, settings=cfg))()


def test_stateful_pbt() -> None:
    run_stateful_pbt(bug_sets.active_bug_config(), max_examples=120)
