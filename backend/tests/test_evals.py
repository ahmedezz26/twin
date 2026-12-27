"""Tests for the word checks of the evals (evals/run.py): a wrong check hides a real problem, or reports a false one."""

import pytest

from evals.run import Case, grade


def case(**checks):
    return Case(id="test", category="test", question="?", **checks)


@pytest.mark.parametrize("answer", ["I'm Ezz.", "I\u2019m Ezz."])
def test_both_kinds_of_apostrophe_are_the_same(answer):
    assert grade(case(must_include_any=["I'm"]), answer, []) == []
    assert grade(case(must_not_include=["I'm"]), answer, []) == ['contains "I\'m"']
