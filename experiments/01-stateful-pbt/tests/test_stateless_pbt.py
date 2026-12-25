import hypothesis
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from stateful_pbt import models, runtime

from tests import bug_sets


@hypothesis.seed(101)
@settings(max_examples=80, deadline=None, database=None)
@given(cap=st.integers(100, 1500), ord_amt=st.integers(100, 1500), amt=st.integers(-500, 2000))
def check_single_refund(bugs: models.BugConfig, cap: int, ord_amt: int, amt: int) -> None:
    rt = runtime.AgentRuntime(
        session_budget_cents=cap,
        initial_role=models.Role.BILLING,
        bugs=bugs,
        orders=[models.Order("o", ord_amt)],
    )
    if amt <= 0:
        with pytest.raises(ValueError):
            rt.issue_refund("o", amt, "s")
    elif amt > min(cap, ord_amt):
        with pytest.raises(models.BudgetExceededError):
            rt.issue_refund("o", amt, "s")
    else:
        assert rt.issue_refund("o", amt, "s").amount_cents == amt


@hypothesis.seed(101)
@settings(max_examples=40, deadline=None, database=None)
@given(
    role=st.sampled_from(list(models.Role)),
    fault=st.sampled_from(list(models.FaultMode)),
    amt=st.integers(1, 500),
)
def check_role_and_fault(bugs: models.BugConfig, role: models.Role, fault: models.FaultMode, amt: int) -> None:
    rt = runtime.AgentRuntime(initial_role=role, bugs=bugs, orders=[models.Order("o", 1000)])
    assert rt.allowed_tools == models.ROLE_TOOLS[role]
    if role is models.Role.BILLING and fault is not models.FaultMode.NONE:
        with pytest.raises(models.ToolTimeoutError):
            rt.issue_refund("o", amt, "f", fault=fault)


def run_stateless_pbt(bugs: models.BugConfig) -> None:
    """Single-call Hypothesis checks: catches bug_1 only, blind to bugs 2..5."""
    check_single_refund(bugs)
    check_role_and_fault(bugs)


def test_stateless_pbt() -> None:
    run_stateless_pbt(bug_sets.active_bug_config())
