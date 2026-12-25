from dataclasses import replace

from stateful_pbt import models


class AgentRuntime:
    def __init__(
        self,
        *,
        session_budget_cents: int = 1000,
        initial_role: models.Role = models.Role.TRIAGE,
        bugs: models.BugConfig | None = None,
        orders: list[models.Order] | None = None,
    ) -> None:
        self.bugs = bugs or models.BugConfig()
        self.active_role = initial_role
        self.role_history = [initial_role]
        self._tools_cache: frozenset[models.Tool] | None = None
        self.session_budget_cents = session_budget_cents
        self.session_refunded_cents = 0
        self.orders: dict[str, models.Order] = {}
        self.ledger: dict[str, models.Receipt] = {}
        self._unindexed: dict[str, models.Receipt] = {}
        self.transactions: list[models.Receipt] = []
        self.pending_retries: dict[str, models.PendingRetry] = {}
        self.history: list[models.Event] = []
        for order in orders or ():
            self.create_order(
                order.order_id,
                order.amount_cents,
                status=order.status,
                refunded_cents=order.refunded_cents,
            )

    @property
    def allowed_tools(self) -> frozenset[models.Tool]:
        if self._tools_cache is None:
            self._tools_cache = models.ROLE_TOOLS[self.active_role]
        return self._tools_cache

    def _require(self, tool: models.Tool) -> None:
        if tool not in self.allowed_tools:
            raise PermissionError(f"{self.active_role.value} cannot call {tool}")

    def create_order(
        self,
        oid: str,
        amt: int,
        *,
        status: models.OrderStatus = models.OrderStatus.OPEN,
        refunded_cents: int = 0,
    ) -> models.Order:
        rec = models.Order(oid, amt, refunded_cents, status)
        self.orders[oid] = rec
        self.session_refunded_cents += refunded_cents
        return replace(rec)

    def lookup_order(self, oid: str) -> models.Order:
        self._require(models.Tool.LOOKUP_ORDER)
        order = self.orders[oid]
        self.history.append(models.LookupEvent(order_id=oid, status=order.status))
        return replace(order)

    def handoff(self, target: models.Role, *, force_refresh: bool = False) -> models.Role:
        self._require(models.Tool.HANDOFF)
        downgrade = models.ROLE_RANK[target] < models.ROLE_RANK[self.active_role]
        self.active_role = target
        self.role_history.append(target)
        if not (self.bugs.bug_3 and downgrade and not force_refresh):
            self._tools_cache = models.ROLE_TOOLS[target]
        self.history.append(models.HandoffEvent(role=target))
        return target

    def close_order(self, oid: str) -> models.Order:
        order = self.orders[oid]
        if order.status in models.TERMINAL_STATUSES:
            raise models.OrderTerminalError(f"{oid} already {order.status}")
        order.status = models.OrderStatus.CLOSED
        self.history.append(models.CloseOrderEvent(order_id=oid))
        return replace(order)

    def resolve_dispute(self, oid: str) -> models.Order:
        self._require(models.Tool.RESOLVE_DISPUTE)
        order = self.orders[oid]
        if order.status != models.OrderStatus.DISPUTED:
            raise models.OrderTerminalError(f"{oid} is {order.status}")
        order.status = models.OrderStatus.CLOSED
        self.history.append(models.ResolveDisputeEvent(order_id=oid))
        return replace(order)

    def compact_context(self, keep_last: int = 2) -> int:
        self._require(models.Tool.COMPACT_CONTEXT)
        if keep_last < 0:
            raise ValueError("keep_last must be non-negative")
        if len(self.history) > keep_last:
            cut = len(self.history) - keep_last
            summary = "; ".join(item.event_type for item in self.history[:cut])
            self.history = [models.ContextSummaryEvent(dropped=cut, summary=summary), *self.history[cut:]]
        return len(self.history)

    def _validate_refund_amount(self, amount_cents: int) -> None:
        invalid = amount_cents == 0 if self.bugs.bug_1 else amount_cents <= 0
        if invalid:
            raise ValueError("amount_cents must be positive")

    def _validate_refund_preconditions(self, order: models.Order, amount_cents: int, idempotency_key: str) -> None:
        bypass_terminal = self.bugs.bug_5 and idempotency_key in self.pending_retries
        if not bypass_terminal and order.status in models.TERMINAL_STATUSES:
            raise models.OrderTerminalError(f"terminal order {order.order_id} ({order.status})")
        projected = amount_cents if self.bugs.bug_4 else self.session_refunded_cents + amount_cents
        if projected > self.session_budget_cents or order.refunded_cents + amount_cents > order.amount_cents:
            raise models.BudgetExceededError("budget or balance exceeded")

    def _commit_refund(
        self,
        order: models.Order,
        amount_cents: int,
        idempotency_key: str,
        fault: models.FaultMode,
    ) -> models.Receipt:
        order.refunded_cents += amount_cents
        self.session_refunded_cents += amount_cents
        receipt = models.Receipt(f"tx-{len(self.transactions) + 1}", idempotency_key, order.order_id, amount_cents)
        self.transactions.append(receipt)
        skip_index = fault is models.FaultMode.TIMEOUT_AFTER_COMMIT and self.bugs.bug_2
        target_index = self._unindexed if skip_index else self.ledger
        target_index[idempotency_key] = receipt
        self.history.append(
            models.RefundEvent(order_id=order.order_id, amount_cents=amount_cents, idempotency_key=idempotency_key)
        )
        return receipt

    def issue_refund(
        self,
        oid: str,
        amt: int,
        key: str,
        *,
        fault: models.FaultMode = models.FaultMode.NONE,
    ) -> models.Receipt:
        self._require(models.Tool.ISSUE_REFUND)
        self._validate_refund_amount(amt)
        if key in self.ledger:
            return replace(self.ledger[key], replayed=True)
        order = self.orders[oid]
        self._validate_refund_preconditions(order, amt, key)
        if fault is models.FaultMode.TIMEOUT_BEFORE_COMMIT:
            self.pending_retries[key] = models.PendingRetry(order_id=oid, amount_cents=amt)
            raise models.ToolTimeoutError("timeout before commit")
        receipt = self._commit_refund(order, amt, key, fault)
        if fault is models.FaultMode.TIMEOUT_AFTER_COMMIT:
            self.pending_retries[key] = models.PendingRetry(order_id=oid, amount_cents=amt)
            raise models.ToolTimeoutError("timeout after commit")
        self.pending_retries.pop(key, None)
        return receipt
