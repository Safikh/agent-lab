import pytest
from stateful_pbt import models, runtime

from tests import bug_sets


def _check_permissions_and_idempotency(bugs: models.BugConfig) -> None:
    rt = runtime.AgentRuntime(session_budget_cents=1000, bugs=bugs, orders=[models.Order("o1", 800)])
    assert rt.lookup_order("o1").amount_cents == 800
    with pytest.raises(PermissionError):
        rt.issue_refund("o1", 100, "p0")
    rt.handoff(models.Role.BILLING)
    assert rt.issue_refund("o1", 300, "k1").replayed is False
    assert rt.issue_refund("o1", 300, "k1").replayed is True
    assert len(rt.transactions) == 1


def _check_validation_and_budget_caps(bugs: models.BugConfig) -> None:
    rt = runtime.AgentRuntime(
        session_budget_cents=1000,
        initial_role=models.Role.BILLING,
        bugs=bugs,
        orders=[models.Order("o1", 800)],
    )
    with pytest.raises(ValueError):
        rt.issue_refund("o1", 0, "k0")
    with pytest.raises(models.BudgetExceededError):
        rt.issue_refund("o1", 1001, "kcap")


def _check_timeouts_and_compaction(bugs: models.BugConfig) -> None:
    rt = runtime.AgentRuntime(
        session_budget_cents=1000,
        initial_role=models.Role.BILLING,
        bugs=bugs,
        orders=[models.Order("o1", 800)],
    )
    assert rt.issue_refund("o1", 300, "k1").replayed is False
    with pytest.raises(models.ToolTimeoutError):
        rt.issue_refund("o1", 100, "kt1", fault=models.FaultMode.TIMEOUT_BEFORE_COMMIT)
    assert rt.issue_refund("o1", 100, "kt1").amount_cents == 100
    with pytest.raises(models.ToolTimeoutError):
        rt.issue_refund("o1", 50, "kt2", fault=models.FaultMode.TIMEOUT_AFTER_COMMIT)
    assert rt.session_refunded_cents == 450
    assert rt.compact_context(keep_last=1) == 2


def _check_disputes_and_role_downgrade(bugs: models.BugConfig) -> None:
    rt = runtime.AgentRuntime(session_budget_cents=1000, initial_role=models.Role.BILLING, bugs=bugs)
    rt.handoff(models.Role.ESCALATED_HUMAN)
    rt.create_order("o2", 400, status=models.OrderStatus.DISPUTED)
    with pytest.raises(models.OrderTerminalError):
        rt.issue_refund("o2", 50, "kd")
    assert rt.resolve_dispute("o2").status == models.OrderStatus.CLOSED
    rt.handoff(models.Role.TRIAGE, force_refresh=True)
    assert rt.allowed_tools == models.ROLE_TOOLS[models.Role.TRIAGE]


def _check_readonly_audit(bugs: models.BugConfig) -> None:
    ro = runtime.AgentRuntime(
        initial_role=models.Role.READONLY_AUDIT,
        bugs=bugs,
        orders=[models.Order("ro", 200)],
    )
    assert ro.lookup_order("ro").status == models.OrderStatus.OPEN
    with pytest.raises(PermissionError):
        ro.handoff(models.Role.BILLING)


def run_unit_suite(bugs: models.BugConfig) -> None:
    """Example unit checks covering every method and single-call branch (0/5 caught)."""
    _check_permissions_and_idempotency(bugs)
    _check_validation_and_budget_caps(bugs)
    _check_timeouts_and_compaction(bugs)
    _check_disputes_and_role_downgrade(bugs)
    _check_readonly_audit(bugs)


def test_unit_suite() -> None:
    run_unit_suite(bug_sets.active_bug_config())
