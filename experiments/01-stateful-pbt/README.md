# Stateful PBT for AI agent orchestrators

Standard unit testing misses multi-step transition bugs across retries, role downgrades, split caps, and terminal order races.

## Experiment design

**Simulated runtime (`stateful_pbt/runtime.py`):** A refund and handoff agent runtime with four roles (`READONLY_AUDIT`, `TRIAGE`, `BILLING`, `ESCALATED_HUMAN`), a per-session refund budget, per-order balances, idempotency keys, injected timeouts (before and after commit), context compaction, and terminal order states (`CLOSED`, `DISPUTED`).

**Five seeded bugs** (individually toggleable via `AGENT_BUG_SET`):
1. **Negative refund accepted (`bug_1`):** rejects zero, but allows negative refund amounts.
2. **Double refund on retry after timeout (`bug_2`):** skips indexing the idempotency key when a tool times out after committing.
3. **Stale tool permissions after role downgrade (`bug_3`):** leaves higher-privilege tools cached when handing off to a lower role.
4. **Split-refund cap bypass (`bug_4`):** checks each single call against the session budget instead of the cumulative refunded total.
5. **Closed-order retry bypass (`bug_5`):** allows a previously timed-out retry to mutate an order after it has been closed or disputed.

**Three test layers compared** (`tests/`, zero LLM calls):
- **Example unit tests (`tests/test_unit.py`):** hand-written checks covering every runtime method and single-call branch.
- **Stateless property tests (`tests/test_stateless_pbt.py`):** Hypothesis `@given` properties checking single calls across random inputs.
- **Stateful property tests (`tests/test_stateful_pbt.py`):** Hypothesis `RuleBasedStateMachine` generating multi-step tool, handoff, timeout/retry, close, and compaction sequences while asserting five invariants after every step.

## Measured results

| Test Layer | Bugs Caught | Details |
| --- | :---: | --- |
| Standard unit tests | **0/5** | Passes with no bugs enabled and still passes with all 5 bugs enabled |
| Stateless property tests | **1/5** | Catches negative refunds only; misses all 4 multi-step bugs |
| Stateful `RuleBasedStateMachine` (across 5 invariants) | **5/5** | Catches all 5 bugs across 10/10 seeds (3 bugs in 120 examples on all 10 seeds; retry double-refund on 9/10 seeds at 120 examples; closed-order retry on 6/10 seeds at 120 examples and 10/10 at 500 examples; ~0.8–3.2 s mean) |

**Invariants checked:**
- **Budget and balance conservation:** every order's refunded total stays within `[0, order_amount]`, and total refunded matches the ledger and never exceeds the session budget.
- **Retry idempotency:** at most one ledger commit per `idempotency_key`.
- **Permission monotonicity:** `allowed_tools` always matches the active role immediately after any handoff or downgrade.
- **Terminal immutability:** once an order is `CLOSED` or `DISPUTED`, neither its refunded total nor its ledger entries change.
- **Compaction and handoff safety:** context compaction and role handoffs never alter financial state.

## Quickstart

```bash
uv run pytest -v
AGENT_BUG_SET=bug_2 uv run pytest -v  # fails stateful PBT with a shrunk double-refund counterexample
```

## Limits

- **Keep live LLMs out of the test loop:** Calling a live stochastic model inside Hypothesis rules breaks test shrinking—the same step sequence may fail once and pass on replay. Test state transitions and tool guards directly, and validate model outputs separately.
- **State invariants do not check free-text replies:** Verifying ledger and order state catches wrong side effects, not a contradictory message (for example, telling a user a refund was approved after the tool rejected it). Catching that requires checking response claims against runtime state.
- **Invariants must stay independent of the implementation:** Reusing runtime helper logic inside an invariant lets a shared bug pass both sides. Narrow trigger conditions (such as exact hashes or magic strings) also need targeted generators rather than uniform random inputs.
