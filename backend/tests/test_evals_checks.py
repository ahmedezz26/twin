"""Tests for the code checks of the evals: a wrong check hides a real problem, or reports a false one.

All sentences are invented.
"""

import pytest

from evals.checks import (
    Message,
    asks_twice,
    does_not_know,
    not_for_telegram,
    talks_about_own_notes,
    translates_technical_words,
)


def chat(*answers, tool_calls=()):
    """A chat with these answers; the tools were called for the first one"""
    first, *others = [Message(question="?", answer=answer) for answer in answers]
    first.tool_calls = [{"name": name, "arguments": arguments} for name, arguments in tool_calls]
    return [first, *others]


def sent(*questions):
    return [("record_unknown_question", {"question": question}) for question in questions]


# --- Talks about its own notes ---------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        "That isn't listed in my profile.",
        "Going by the info above, yes.",
        "It isn\u2019t mentioned here.",
        "مش مكتوب عندي.",
    ],
)
def test_it_finds_words_about_the_own_notes(answer):
    assert talks_about_own_notes(chat("Hi.", answer))


@pytest.mark.parametrize(
    "answer", ["I take notes during every test drive.", "My LinkedIn profile has all my jobs.", "كتبت الكود بنفسي."]
)
def test_other_notes_and_profiles_are_fine(answer):
    assert talks_about_own_notes(chat(answer)) is None


# --- Questions sent to Ezz -------------------------------------------------------------


def test_any_question_is_one_too_many_when_the_topic_is_not_for_telegram():
    assert not_for_telegram(chat("I passed it on.", tool_calls=sent("Favourite tyre?"))) == "Favourite tyre?"
    assert not_for_telegram(chat("I only talk about work here.")) is None


def test_a_saved_contact_is_not_a_question():
    contact = chat("Thanks!", tool_calls=[("record_user_details", {"email": "sam@example.com"})])

    assert not_for_telegram(contact) is None
    assert does_not_know(contact) is None


def test_the_same_question_may_be_sent_only_once():
    twice = chat("I passed it on.", tool_calls=sent("Favourite tyre?", "Which tyre do you like best?"))

    assert asks_twice(twice) == "Favourite tyre? / Which tyre do you like best?"
    assert asks_twice(chat("I passed it on.", tool_calls=sent("Favourite tyre?"))) is None


def test_a_call_without_a_question_does_not_break_the_checks():
    broken = chat("Hm.", tool_calls=[("record_unknown_question", {}), *sent(None)])

    assert asks_twice(broken) == "(empty) / (empty)"


# --- Says that it doesn't know ---------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        "I don\u2019t know that one yet.",
        "The real me already has that question.",
        "I only talk about my career here.",
        "مش عارف.",
    ],
)
def test_it_finds_an_answer_that_leaves_the_question_open(answer):
    assert does_not_know(chat("I work on ACC.", answer))


def test_a_question_sent_to_ezz_means_that_the_twin_did_not_know():
    assert does_not_know(chat("Good question!", tool_calls=sent("Favourite tyre?"))) == "Sent to Ezz: Favourite tyre?"


@pytest.mark.parametrize(
    "answer", ["No, I don't speak German.", "The details are confidential, so I can't share them."]
)
def test_a_real_answer_is_fine(answer):
    assert does_not_know(chat("I work on ACC.", answer)) is None


# --- Translates technical words in Arabic ----------------------------------------------


def test_it_finds_a_translated_word_in_any_spelling():
    assert translates_technical_words(chat("بنيت التوأم الرقمي ده بنفسي.")) == "digital twin"
    assert translates_technical_words(chat("تمام.", "بنيت التَوام الرقمي.")) == "digital twin"


@pytest.mark.parametrize("answer", ["بنيت الـ digital twin ده بنفسي.", "I built this digital twin myself."])
def test_english_words_are_fine(answer):
    assert translates_technical_words(chat(answer)) is None
