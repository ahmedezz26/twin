"""Tests for pass@k and pass^k (evals/passk.py)"""

from itertools import combinations

import pytest

from evals.passk import pass_at_k, pass_hat_k

EVERY_RESULT = [(runs, passed, k) for runs in range(1, 7) for passed in range(runs + 1) for k in range(1, runs + 1)]


@pytest.mark.parametrize(("runs", "passed", "k"), EVERY_RESULT)
def test_the_formulas_agree_with_counting_every_choice_of_k_runs(runs, passed, k):
    results = [True] * passed + [False] * (runs - passed)
    choices = list(combinations(results, k))

    assert pass_at_k(runs, passed, k) == pytest.approx(sum(any(choice) for choice in choices) / len(choices))
    assert pass_hat_k(runs, passed, k) == pytest.approx(sum(all(choice) for choice in choices) / len(choices))


def test_the_same_five_runs_look_good_or_bad_depending_on_the_question():
    assert pass_at_k(5, 4, 5) == 1  # does it ever work?
    assert pass_hat_k(5, 4, 5) == 0  # does it work every time?
