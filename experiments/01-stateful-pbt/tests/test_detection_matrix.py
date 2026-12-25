import os
import sys
import time
from collections.abc import Callable

import pytest

from tests import bug_sets, test_stateful_pbt, test_stateless_pbt, test_unit


def _caught[**P](fn: Callable[P, None], *args: P.args, **kwargs: P.kwargs) -> bool:
    try:
        fn(*args, **kwargs)
        return False
    except (AssertionError, BaseExceptionGroup, pytest.fail.Exception):
        return True


def test_detection_matrix_0_1_5() -> None:
    assert not _caught(test_unit.run_unit_suite, bug_sets.bug_config_from_name("bugs1_5"))
    if os.environ.get("AGENT_BUG_SET", "clean").strip().lower() != "clean":
        assert not _caught(test_unit.run_unit_suite, bug_sets.bug_config_from_name("clean"))
        assert not _caught(test_stateless_pbt.run_stateless_pbt, bug_sets.bug_config_from_name("clean"))
        assert not _caught(
            test_stateful_pbt.run_stateful_pbt,
            bug_sets.bug_config_from_name("clean"),
            max_examples=120,
        )
    names = [f"bug_{i}" for i in range(1, 6)]
    unit_hits = [n for n in names if _caught(test_unit.run_unit_suite, bug_sets.bug_config_from_name(n))]
    stateless_hits = [
        n for n in names if _caught(test_stateless_pbt.run_stateless_pbt, bug_sets.bug_config_from_name(n))
    ]
    stateful_hits = [
        n
        for n in names
        if _caught(test_stateful_pbt.run_stateful_pbt, bug_sets.bug_config_from_name(n), max_examples=500)
    ]
    assert (len(unit_hits), stateless_hits, stateful_hits) == (0, ["bug_1"], names)


if __name__ == "__main__":
    t0 = time.perf_counter()
    test_detection_matrix_0_1_5()
    print(f"Verified: unit=0/5, stateless=1/5 (bug_1), stateful=5/5 in {time.perf_counter() - t0:.2f}s")
    sys.exit(0)
