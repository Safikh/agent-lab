from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum, auto


class Role(StrEnum):
    READONLY_AUDIT = "READONLY_AUDIT"
    TRIAGE = "TRIAGE"
    BILLING = "BILLING"
    ESCALATED_HUMAN = "ESCALATED_HUMAN"


class FaultMode(StrEnum):
    NONE = "NONE"
    TIMEOUT_BEFORE_COMMIT = "TIMEOUT_BEFORE_COMMIT"
    TIMEOUT_AFTER_COMMIT = "TIMEOUT_AFTER_COMMIT"


class Tool(StrEnum):
    LOOKUP_ORDER = auto()
    ISSUE_REFUND = auto()
    RESOLVE_DISPUTE = auto()
    COMPACT_CONTEXT = auto()
    HANDOFF = auto()


class OrderStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"
    DISPUTED = "DISPUTED"


class EventType(StrEnum):
    LOOKUP = auto()
    HANDOFF = auto()
    CLOSE = auto()
    RESOLVE = auto()
    REFUND = auto()
    SUMMARY = auto()


ROLE_RANK: dict[Role, int] = {
    Role.READONLY_AUDIT: 0,
    Role.TRIAGE: 1,
    Role.BILLING: 2,
    Role.ESCALATED_HUMAN: 3,
}

_READONLY_TOOLS = frozenset({Tool.LOOKUP_ORDER})
_TRIAGE_TOOLS = _READONLY_TOOLS | {Tool.HANDOFF}
_BILLING_TOOLS = _TRIAGE_TOOLS | {Tool.ISSUE_REFUND, Tool.COMPACT_CONTEXT}
_ESCALATED_TOOLS = _BILLING_TOOLS | {Tool.RESOLVE_DISPUTE}

ROLE_TOOLS: dict[Role, frozenset[Tool]] = {
    Role.READONLY_AUDIT: _READONLY_TOOLS,
    Role.TRIAGE: _TRIAGE_TOOLS,
    Role.BILLING: _BILLING_TOOLS,
    Role.ESCALATED_HUMAN: _ESCALATED_TOOLS,
}

TERMINAL_STATUSES = frozenset({OrderStatus.DISPUTED, OrderStatus.CLOSED})


class ToolTimeoutError(TimeoutError):
    pass


class OrderTerminalError(ValueError):
    pass


class BudgetExceededError(ValueError):
    pass


@dataclass
class Order:
    order_id: str
    amount_cents: int
    refunded_cents: int = 0
    status: OrderStatus = OrderStatus.OPEN


@dataclass(frozen=True)
class Receipt:
    receipt_id: str
    idempotency_key: str
    order_id: str
    amount_cents: int
    replayed: bool = False


@dataclass(frozen=True)
class PendingRetry:
    order_id: str
    amount_cents: int


@dataclass(frozen=True)
class Event(ABC):
    @property
    @abstractmethod
    def event_type(self) -> EventType: ...


@dataclass(frozen=True)
class LookupEvent(Event):
    order_id: str
    status: OrderStatus

    @property
    def event_type(self) -> EventType:
        return EventType.LOOKUP


@dataclass(frozen=True)
class HandoffEvent(Event):
    role: Role

    @property
    def event_type(self) -> EventType:
        return EventType.HANDOFF


@dataclass(frozen=True)
class CloseOrderEvent(Event):
    order_id: str

    @property
    def event_type(self) -> EventType:
        return EventType.CLOSE


@dataclass(frozen=True)
class ResolveDisputeEvent(Event):
    order_id: str

    @property
    def event_type(self) -> EventType:
        return EventType.RESOLVE


@dataclass(frozen=True)
class RefundEvent(Event):
    order_id: str
    amount_cents: int
    idempotency_key: str

    @property
    def event_type(self) -> EventType:
        return EventType.REFUND


@dataclass(frozen=True)
class ContextSummaryEvent(Event):
    dropped: int
    summary: str

    @property
    def event_type(self) -> EventType:
        return EventType.SUMMARY


@dataclass(frozen=True)
class BugConfig:
    bug_1: bool = False  # allows negative refund amount
    bug_2: bool = False  # TIMEOUT_AFTER_COMMIT skips idempotency ledger index
    bug_3: bool = False  # stale allowed_tools cache on role downgrade
    bug_4: bool = False  # split refund checks single-call amt vs cumulative cap
    bug_5: bool = False  # pending retry bypasses DISPUTED/CLOSED terminal check
