"""pass@k and pass^k: two questions about the same runs of one test chat.

The twin varies its answers, so one run says little. Out of the runs that we have seen, take every possible choice of k
runs. pass@k is the share of choices with at least one good run, pass^k the share in which all k are good.
"""

from math import comb


def pass_at_k(runs: int, passed: int, k: int) -> float:
    """Can the twin do it at all? Grows with k."""
    return 1 - comb(runs - passed, k) / comb(runs, k)


def pass_hat_k(runs: int, passed: int, k: int) -> float:
    """Does the twin do it every time? Falls with k."""
    return comb(passed, k) / comb(runs, k)
