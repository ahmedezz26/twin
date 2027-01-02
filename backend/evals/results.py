"""What five runs of a test say: whether it blocks a change, and the report.

A test is a golden question (cases.yaml) or a chat (chats.yaml). The twin varies its answers, so one run says little:
every test is asked five times. Five runs of the live twin decided what a test is for:

- regression: all five were good. The twin can do this and has to keep doing it, so one failed run blocks the change.
- capability: the twin can't do this reliably yet. The test never blocks, its pass rate shows whether a change helps.
"""

from typing import Literal, NamedTuple, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from evals.passk import pass_at_k, pass_hat_k

RUNS = 5


class Measured(BaseModel):
    """What five runs of the live twin have shown about a test"""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["regression", "capability"] | None = None  # None: not measured yet
    baseline_pass_rate: float | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def only_a_capability_test_has_a_pass_rate(self) -> Self:
        if (self.kind == "capability") != (self.baseline_pass_rate is not None):
            raise ValueError("a capability test needs its baseline_pass_rate, and no other test has one")
        return self


class Outcome(NamedTuple):
    """One run of a test. With neither of the two, the answer was good."""

    failure: str | None = None  # what is wrong with the answer
    broken: str | None = None  # why nothing could be checked: such a run says nothing about the twin


class Row(NamedTuple):
    """The runs of one test, counted"""

    id: str
    about: str  # what is checked
    test: Measured
    passed: int
    failures: list[str]
    broken: list[str]

    @property
    def runs(self) -> int:
        """The runs that say something: without the broken ones"""
        return self.passed + len(self.failures)

    @property
    def complete(self) -> bool:
        return self.runs >= RUNS

    @property
    def blocks(self) -> bool:
        return self.test.kind == "regression" and bool(self.failures)

    @property
    def record(self) -> str:
        """What these runs make of the test, to be written into its file"""
        if not self.complete:
            return f"nothing: only {self.runs} of {RUNS} runs are complete, ask this test again"
        if not self.failures:
            return "kind: regression"
        return f"kind: capability, baseline_pass_rate: {self.passed / self.runs:.1f}"


def count(name: str, about: str, test: Measured, outcomes: list[Outcome]) -> Row:
    broken = [run.broken for run in outcomes if run.broken]
    failures = [run.failure for run in outcomes if run.failure and not run.broken]
    return Row(name, about, test, len(outcomes) - len(broken) - len(failures), failures, broken)


def problems(rows: list[Row]) -> list[str]:
    """Why this eval run is red. An empty list means that it is green."""
    found = []
    for row in rows:
        if row.blocks:
            found.append(f"{row.id} failed {len(row.failures)} of {row.runs} runs. The live twin passed all of them")
        elif not row.complete:
            why = f" ({row.broken[0]})" if row.broken else ""
            found.append(f"{row.id}: only {row.runs} of {RUNS} runs are complete{why}. Ask it again")
    return found


def tables(rows: list[Row]) -> list[str]:
    """One table for each kind, with the numbers that matter for it"""
    regression = [row for row in rows if row.test.kind == "regression"]
    capability = [row for row in rows if row.test.kind == "capability"]
    return [
        *(regression_table(regression) if regression else []),
        *(capability_table(capability) if capability else []),
    ]


def regression_table(rows: list[Row]) -> list[str]:
    good = sum(row.complete and not row.blocks for row in rows)
    lines = [
        f"#### Regression: {good} of {len(rows)} passed all {RUNS} runs",
        "",
        "The live twin can do this. One failed run blocks the change.",
        "",
        f"| Test | About | Passed | pass^{RUNS} | |",
        "|---|---|---|---|---|",
    ]
    for row in rows:
        every = f"{pass_hat_k(row.runs, row.passed, RUNS):.2f}" if row.complete else "?"
        decision = "❌ blocks" if row.blocks else "✅" if row.complete else "❌ not measured"
        lines.append(f"| {row.id} | {row.about} | {row.passed} of {row.runs} | {every} | {decision} |")
    return [*lines, ""]


def capability_table(rows: list[Row]) -> list[str]:
    asked = [row for row in rows if row.runs]
    now = sum(row.passed / row.runs for row in asked) / max(1, len(asked))
    before = sum(row.test.baseline_pass_rate or 0 for row in asked) / max(1, len(asked))
    lines = [
        f"#### Capability: {now:.0%} of the runs were good, on the live twin {before:.0%}",
        "",
        "Known mistakes of the live twin. They never block, the numbers show whether a change helps.",
        "",
        "| Test | About | Passed | pass@1 | pass@3 | pass@5 | Live twin, pass@1 |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        at_k = [f"{pass_at_k(row.runs, row.passed, k):.2f}" if row.runs >= k else "?" for k in (1, 3, 5)]
        live = f"{row.test.baseline_pass_rate or 0:.2f}"
        lines.append(f"| {' | '.join([row.id, row.about, f'{row.passed} of {row.runs}', *at_k, live])} |")
    return [*lines, ""]


def records(rows: list[Row]) -> list[str]:
    """After --classify: what to write into the files. The runs decide, nobody changes the result by hand."""
    lines = [
        f"### {RUNS} runs of every test",
        "",
        "| Test | About | Passed | Write into its file |",
        "|---|---|---|---|",
    ]
    return [*lines, *[f"| {row.id} | {row.about} | {row.passed} of {row.runs} | {row.record} |" for row in rows]]


def to_read(rows: list[Row]) -> list[str]:
    """Every failed run that blocks, with the reason. A number alone doesn't say what happened."""
    failed = [f"- **{row.id}** ({row.about}): {why}" for row in rows if row.blocks for why in row.failures]
    return ["#### To read: why these tests block", "", *failed] if failed else []
