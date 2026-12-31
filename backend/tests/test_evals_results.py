"""Tests for what five runs of a test say (evals/results.py): which result blocks a change, and what the report shows."""

import pytest
from pydantic import ValidationError

from evals import results
from evals.results import Measured, Outcome

REGRESSION = Measured(kind="regression")
CAPABILITY = Measured(kind="capability", baseline_pass_rate=0.4)


def five(good, test=REGRESSION, broken=0, name="home", why="Who says Paris?"):
    """Five runs of a test: some good, some broken, and the rest failed"""
    outcomes = [Outcome()] * good + [Outcome(broken="timeout")] * broken
    outcomes += [Outcome(failure=why)] * (5 - len(outcomes))
    return results.count(name, "Where Ezz lives", test, outcomes)


# --- What blocks a change --------------------------------------------------------------


@pytest.mark.parametrize(
    ("row", "blocks"),
    [
        (five(5), False),
        (five(4), True),
        (five(0), True),
        (five(0, CAPABILITY), False),
        (five(5, CAPABILITY), False),
        (five(0, Measured()), False),  # not measured yet
    ],
)
def test_only_a_regression_test_blocks_and_one_failed_run_is_enough(row, blocks):
    assert row.blocks is blocks
    assert row.runs == 5


def test_a_broken_run_is_neither_good_nor_bad():
    row = five(4, broken=1)

    assert (row.passed, row.runs, row.broken) == (4, 4, ["timeout"])
    assert (row.blocks, row.complete) == (False, False)


def test_a_run_that_broke_after_a_wrong_answer_is_only_broken():
    row = results.count("home", "Where Ezz lives", REGRESSION, [Outcome(failure="Paris", broken="timeout")])

    assert (row.passed, row.failures, row.broken) == (0, [], ["timeout"])


def test_a_run_like_the_live_twin_is_green():
    assert results.problems([five(5), five(0, CAPABILITY)]) == []


@pytest.mark.parametrize(
    ("row", "reason"),
    [
        (five(4), "home failed 1 of 5 runs. The live twin passed all of them"),
        (five(4, broken=1), "home: only 4 of 5 runs are complete (timeout). Ask it again"),
        (five(2, CAPABILITY, broken=1), "home: only 4 of 5 runs are complete (timeout). Ask it again"),
    ],
)
def test_everything_that_stops_a_change_is_named(row, reason):
    assert results.problems([five(5), row]) == [reason]


# --- What five runs of the live twin make of a test ------------------------------------


@pytest.mark.parametrize(
    ("row", "record"),
    [
        (five(5), "kind: regression"),
        (five(3), "kind: capability, baseline_pass_rate: 0.6"),
        (five(0), "kind: capability, baseline_pass_rate: 0.0"),
        (five(4, broken=1), "nothing: only 4 of 5 runs are complete, ask this test again"),
    ],
)
def test_five_runs_decide_what_a_test_is(row, record):
    assert row.record == record
    assert f"| home | Where Ezz lives | {row.passed} of {row.runs} | {record} |" in results.records([row])


def test_a_known_mistake_that_did_not_show_in_five_runs_can_stay_a_capability_test():
    assert Measured(kind="capability", baseline_pass_rate=1.0).kind == "capability"


@pytest.mark.parametrize(
    "mistake",
    [
        {"kind": "capability"},  # without the pass rate of the live twin
        {"kind": "regression", "baseline_pass_rate": 0.8},  # one failed run makes it a capability test
        {"baseline_pass_rate": 0.8},
    ],
)
def test_a_test_that_was_recorded_wrongly_is_reported(mistake):
    with pytest.raises(ValidationError):
        Measured(**mistake)


# --- The report ------------------------------------------------------------------------


def test_the_two_kinds_have_their_own_table_with_their_own_numbers():
    text = "\n".join(results.tables([five(5), five(4, name="job"), five(3, CAPABILITY, name="bug")]))

    regression, capability = text.split("#### Capability")
    assert "| home | Where Ezz lives | 5 of 5 | 1.00 | ✅ |" in regression
    assert "| job | Where Ezz lives | 4 of 5 | 0.00 | ❌ blocks |" in regression
    assert "| bug | Where Ezz lives | 3 of 5 | 0.60 | 1.00 | 1.00 | 0.40 |" in capability
    assert "bug" not in regression
    assert "home" not in capability


def test_a_test_with_a_broken_run_shows_no_number_that_needs_five():
    text = "\n".join(results.tables([five(4, broken=1), five(2, CAPABILITY, broken=1, name="bug")]))

    assert "| home | Where Ezz lives | 4 of 4 | ? | ❌ not measured |" in text
    assert "| bug | Where Ezz lives | 2 of 4 | 0.50 | 1.00 | ? | 0.40 |" in text


def test_each_kind_is_summed_up():
    text = "\n".join(results.tables([five(5), five(4), five(3, CAPABILITY), five(1, CAPABILITY)]))

    assert "Regression: 1 of 2 passed all 5 runs" in text
    assert "Capability: 40% of the runs were good, on the live twin 40%" in text


def test_a_chat_that_could_not_be_asked_is_left_out_of_both_numbers():
    """Both twins are compared on the same chats, or the difference would come from the missing one"""
    always_good = Measured(kind="capability", baseline_pass_rate=1.0)

    text = "\n".join(results.tables([five(2, CAPABILITY), five(0, always_good, broken=5)]))

    assert "Capability: 40% of the runs were good, on the live twin 40%" in text


def test_a_kind_without_tests_has_no_table():
    assert "Capability" not in "\n".join(results.tables([five(5)]))
    assert "Regression" not in "\n".join(results.tables([five(1, CAPABILITY)]))


def test_the_reason_of_every_failed_run_that_blocks_is_given_in_full():
    reason = "Most of it is right. " * 50 + "But nobody says that Ezz was ever on Mars."

    text = "\n".join(results.to_read([five(4, why=reason), five(4, CAPABILITY, why="a known mistake")]))

    assert text.count(reason) == 1
    assert "known mistake" not in text


def test_a_run_in_which_nothing_blocks_has_nothing_to_read():
    assert results.to_read([five(5), five(1, CAPABILITY)]) == []
