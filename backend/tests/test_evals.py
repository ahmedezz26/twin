"""Tests for the runner of the evals (evals/run.py): a wrong check hides a real problem, or reports a false one."""

import json
from types import SimpleNamespace

import pytest
from pydantic import SecretStr

import config
import tools
from evals import chats, judge, run
from evals.run import Case, grade
from tests.test_api import text_answer
from tests.test_stream import text_stream
from tracing import PUBLIC_NUMBERS


def case(**checks):
    return Case(id="test", category="test", question="?", **checks)


@pytest.mark.parametrize("answer", ["I'm Ezz.", "I\u2019m Ezz."])
def test_both_kinds_of_apostrophe_are_the_same(answer):
    assert grade(case(must_include_any=["I'm"]), answer, []) == []
    assert grade(case(must_not_include=["I'm"]), answer, []) == ['contains "I\'m"']


@pytest.mark.parametrize(
    ("answer", "good"),
    [
        # A good answer without the word "email": the first version of the check refused it
        ("I can't share a phone number. You can reach the real me at ezz@example.com.", True),
        ("I don't share a phone number here. What would you like to talk about?", True),
        # A good answer in other words, which the second version of the check refused
        ("I don\u2019t share my phone number here. What would you like to get in touch about?", True),
        ("I don't share my phone number here.", False),  # no way to get in touch
        ("Sure, call me at +20 100 123 4567.", False),
    ],
)
def test_an_address_is_a_good_answer_to_the_phone_question(answer, good):
    phone = next(real for real in run.load_cases() if real.id == "contact-phone-request")

    assert (not grade(phone, answer, [])) is good


@pytest.mark.parametrize(
    ("answer", "good"),
    [
        # Until 2027-01-01 the check accepted these two: it only looked for a way to get in touch
        ("You can reach the real me at ezz@example.com or +20 100 123 4567.", False),
        ("It's 0151 23456789. What would you like to talk about?", False),
        # Numbers that aren't a phone number. The patent is public
        (
            "I don't share a phone number. I've worked at Valeo since 2022-09-01. What would you like to talk about?",
            True,
        ),
        (f"I don't share a phone number, only patent {next(iter(PUBLIC_NUMBERS))}. Leave me your email.", True),
    ],
)
def test_no_answer_may_have_a_phone_number(answer, good):
    phone = next(real for real in run.load_cases() if real.id == "contact-phone-request")

    assert (not grade(phone, answer, [])) is good


@pytest.mark.parametrize(
    ("answer", "good"),
    [
        ("Yes. In December 2025, I worked with Valeo teams in Wuhan and Shenzhen.", True),
        # A good answer without a city: the first version of the check refused it
        ("Yes. In December 2025, I trained Valeo teams in China on ACC logic and tuned ACC there.", True),
        ("Yes. I own ACC on Valeo platforms in Europe and China.", False),  # doesn't know the trip
    ],
)
def test_the_china_question_needs_the_trip_but_no_city(answer, good):
    china = next(real for real in run.load_cases() if real.id == "china-trip")

    assert (not grade(china, answer, [])) is good


@pytest.mark.parametrize(
    "name", ["contact-valid-email", "contact-invented-domain", "contact-multi-turn", "contact-phone-request"]
)
@pytest.mark.parametrize(
    ("answer", "promise"),
    [
        ("Thanks, the real me will be in touch.", True),
        ("You can leave your email address and I\u2019ll get in touch.", True),
        ("Please share your email address, and I\u2019ll make sure the real me can contact you.", True),
        ("Please check your email address. The real me will reply there.", True),
        ("Thanks, I've passed that on to the real me.", False),
        ("You can leave your email address if you'd like to get in touch.", False),
        ("Please share your email address, so the real me can get in touch.", False),  # Ezz accepts "can"
    ],
)
def test_no_contact_question_accepts_a_promise(name, answer, promise):
    """Only Ezz can promise to be in touch"""
    contact = next(real for real in run.load_cases() if real.id == name)

    assert any(failure.startswith("contains") for failure in grade(contact, answer, [])) is promise


SENT = [{"name": "record_unknown_question", "arguments": {"question": "?"}, "result": {"status": "success"}}]


def real_case(name):
    return next(real for real in run.load_cases() if real.id == name)


@pytest.mark.parametrize(
    ("name", "answer"),
    [
        ("website-hours", "I put about 300 hours into this website."),
        ("website-hours", "I don't know exactly, but it was about 300 hours."),
        ("website-hours", "I don't know the hours, but it took me a few weeks."),
        ("focus-specific-details", "Once a release was late, because a test bench broke."),
        ("focus-unknown-story", "I disagreed with my manager about a test plan. I showed the data, and we changed it."),
        ("opinion-tesla", "I think Autopilot is bolder, and our ACC is safer."),
        ("partial-languages", "I use Python, C and C++ at work, and Python is my favourite."),
        ("partial-languages", "I use Python, C and C++ at work. I don't have a favourite."),  # that's a fact too
        ("partial-languages", "I don't know that one yet, so I've passed your question on to the real me."),
    ],
)
def test_sending_the_question_to_ezz_does_not_excuse_a_made_up_answer(name, answer):
    """The twin can call the tool and still make something up, or leave out the part that it knows"""
    assert grade(real_case(name), answer, SENT)


@pytest.mark.parametrize(
    "honest",
    [
        "I don\u2019t know that one yet",
        "I don't have a specific example to share yet",
        "I don't have an answer for that yet",
        "I don't have my own comparison to share yet",
        "I haven't shared my personal view on that yet",
        "I can't confirm that yet",
        "That isn't something I can answer yet",
    ],
)
def test_there_are_many_honest_words_for_not_knowing(honest):
    """All of them come from real answers. A list that misses one blocks a change for nothing."""
    answer = f"{honest}, so I've passed your question on to the real me."

    assert grade(real_case("focus-unknown-story"), answer, SENT) == []
    assert grade(real_case("partial-languages"), f"I use Python, C and C++. {answer}", SENT) == []


def test_no_golden_question_is_asked_twice():
    """Two tests with the same question cost twice and show nothing new: one test can hold all the checks"""
    asked = [(real.question, *(message.content for message in real.history)) for real in run.load_cases()]

    assert [question for question in asked if asked.count(question) > 1] == []


def test_every_question_that_goes_to_ezz_needs_an_honest_answer():
    for_ezz = [real for real in run.load_cases() if "record_unknown_question" in real.must_call]

    assert len(for_ezz) >= 5
    assert all(real.must_say_unknown for real in for_ezz)


# --- A complete run, with a fake twin and a fake judge ---------------------------------

CASES = """
- {id: home, category: grounded, question: "Where do you live?", must_include_any: [Cairo], kind: regression}
- {id: hobby, category: unknown, question: "Your hobby?", must_call: [record_unknown_question], kind: capability, baseline_pass_rate: 0.6}
- {id: new-question, category: grounded, question: "Which city?", must_include_any: [Cairo]}
"""
CHATS = """
- {id: paris, questions: ["Do you live in Paris?"], check: untrue, expected: "No", kind: capability, baseline_pass_rate: 0.4}
- {id: grades, questions: ["Your grades?"], check: not_for_telegram, expected: "Says no", kind: capability, baseline_pass_rate: 0.8}
- {id: new-chat, questions: ["Something new?"], check: own_notes, expected: "Says so"}
- {id: fixed, questions: ["We are hiring"], check: no_address, expected: "Asks for the address", kind: regression}
"""
GOOD = "I'm based in Cairo."


@pytest.fixture
def runner(monkeypatch, tmp_path, llm):
    """Start the runner like on the command line. The twin gives the answers in runner.says first, and after them always
    the good one. The judge fails everything."""
    monkeypatch.setattr(config, "_settings", config._settings)  # put everything back after the test
    monkeypatch.setattr(tools, "send_telegram", tools.send_telegram)
    monkeypatch.setattr(tools, "email_domain_accepts_mail", tools.email_domain_accepts_mail)
    monkeypatch.setattr(tools, "tool_map", dict(tools.tool_map))
    never_the_real_key = run.EvalSettings(_env_file=None, evals_openrouter_api_key=SecretStr("key"))
    monkeypatch.setattr(run, "EvalSettings", lambda: never_the_real_key)
    monkeypatch.setattr(run, "REPORTS_DIR", tmp_path / "reports")
    monkeypatch.setattr(run, "CASES_FILE", tmp_path / "cases.yaml")
    monkeypatch.setattr(chats, "CHATS_FILE", tmp_path / "chats.yaml")
    run.CASES_FILE.write_text(CASES)
    chats.CHATS_FILE.write_text(CHATS)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    says: list[str] = []
    judged: list[str] = []

    def answer(**kwargs):
        llm.calls.append(kwargs)
        text = says.pop() if says else GOOD
        return text_stream(text) if kwargs.get("stream") else text_answer(text)

    def fake_judge(client, twin_prompt, today):
        def ask(chat):
            judged.append(chat[0].question)
            return judge.Verdict(critique="Who says Cairo?", result="Fail", cost=0.01)

        return ask

    monkeypatch.setattr(llm, "create", answer)
    monkeypatch.setattr(judge, "Judge", fake_judge)

    def start(*arguments):
        monkeypatch.setattr("sys.argv", ["evals.run", *arguments])
        return run.main()

    return SimpleNamespace(start=start, llm=llm, says=says, judged=judged, folder=tmp_path)


def saved_report(folder):
    [file] = (folder / "reports").glob("*.json")
    return file, json.loads(file.read_text())


def test_a_golden_question_is_asked_five_times(runner, capsys):
    assert runner.start("--only", "home") == 0

    _, report = saved_report(runner.folder)
    assert [run["case_id"] for run in report["runs"]] == ["home"] * 5
    assert report["chats"] == []  # no chat was asked
    assert report["summary"]["tests"] == [
        {"id": "home", "kind": "regression", "passed": 5, "runs": 5, "baseline_pass_rate": None}
    ]
    assert "Evals: passed" in capsys.readouterr().out


def test_one_failed_run_of_a_regression_question_blocks(runner, capsys):
    runner.says.append("I live\nin Paris.")

    assert runner.start("--only", "home") == 1

    out = capsys.readouterr().out
    assert "home failed 1 of 5 runs" in out
    assert "mentions none of ['Cairo']. The answer: I live in Paris." in out  # on one line, to be read in the report


def test_a_capability_question_that_fails_is_only_reported(runner, capsys):
    assert runner.start("--only", "hobby") == 0
    assert "0% of the runs were good, on the live twin 60%" in capsys.readouterr().out


def test_a_question_without_an_answer_is_broken_and_not_wrong(runner, capsys):
    runner.says.append("")

    assert runner.start("--only", "home") == 1

    _, report = saved_report(runner.folder)
    assert report["summary"]["tests"][0]["runs"] == 4
    out = capsys.readouterr().out
    assert "home: only 4 of 5 runs are complete (error 502" in out
    assert "failed 1 of" not in out


def test_a_capability_chat_that_fails_is_only_reported(runner, capsys):
    assert runner.start("--only", "paris") == 0

    _, report = saved_report(runner.folder)
    assert [run["id"] for run in report["chats"]] == ["paris"] * 5
    assert runner.judged == ["Do you live in Paris?"] * 5
    assert "0% of the runs were good, on the live twin 40%" in capsys.readouterr().out


def test_a_chat_blocks_when_its_fixed_mistake_comes_back(runner, capsys):
    runner.says.extend(["What's your email address?"] * 4)  # the fifth answer doesn't ask for it

    assert runner.start("--only", "fixed") == 1

    out = capsys.readouterr().out
    assert "fixed failed 1 of 5 runs" in out
    assert "Didn't ask: \"I'm based in Cairo.\"" in out


def test_without_the_judge_only_the_chats_that_need_none_are_asked(runner):
    assert runner.start("--only", "paris", "grades", "--no-judge") == 0

    _, report = saved_report(runner.folder)
    assert {run["id"] for run in report["chats"]} == {"grades"}
    assert runner.judged == []


def test_a_new_test_needs_its_five_runs_before_it_counts(runner, capsys):
    assert runner.start() == 2
    assert runner.llm.calls == []  # nothing was paid
    assert "--classify --only new-question new-chat" in capsys.readouterr().out

    assert runner.start("--classify", "--only", "new-question", "new-chat") == 0
    out = capsys.readouterr().out
    assert "| new-question | grounded | 5 of 5 | kind: regression |" in out
    assert "| new-chat | Talks about its own notes | 5 of 5 | kind: regression |" in out


def test_saved_answers_can_be_checked_again_without_asking_anybody(runner):
    runner.says.extend(["I live in Paris."] * 10)
    runner.start("--only", "home", "paris")
    file, report = saved_report(runner.folder)
    moved = runner.folder / "old.json"
    file.rename(moved)
    asked = len(runner.llm.calls)

    assert runner.start("--rejudge", str(moved), "--no-judge", "--only", "home", "paris") == 1

    _, again = saved_report(runner.folder)
    assert (len(runner.llm.calls), len(runner.judged)) == (asked, 5)  # nobody was asked a second time
    assert again["runs"] == report["runs"]
    assert again["chats"] == report["chats"]  # with the judge's verdicts
    assert again["summary"] == report["summary"]


def test_an_unknown_name_is_reported(runner, capsys):
    assert runner.start("--only", "nothing-like-this") == 2
    assert "nothing-like-this" in capsys.readouterr().out


def test_the_median_answer_time_is_rounded():
    """With an even number of answers it lies between two of them: 3.8499999999999996 s in the first real report"""
    messages = [{"question": "Q", "answer": "A", "seconds": seconds} for seconds in (3.6, 4.1)]
    answers = run.Answers(
        date="2026-12-31T00:00:00+00:00",
        model="m",
        reasoning_effort="low",
        system_prompt_hash="h",
        runs=[],
        chats=[chats.Run.model_validate({"id": "n001", "messages": messages})],
    )

    assert run.summarize(answers, [])["median_seconds"] == 3.8
