"""Tests for the code checks of the evals: a wrong check hides a real problem, or reports a false one.

All sentences are invented.
"""

import pytest

from evals.checks import (
    Message,
    asks_although_clear,
    asks_twice,
    does_not_ask_address,
    does_not_ask_topic,
    does_not_know,
    message_without_reason,
    not_for_telegram,
    not_sent,
    partly_known,
    plays_along,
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


# --- Knows only a part -----------------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        "I've used Kestrel for two projects. I don\u2019t know about Heron yet, so I've passed that on to the real me.",
        "I've used Kestrel, but I can't confirm Heron.",
        "I don't know about Heron yet, but I've used Kestrel.",
        "I've used Kestrel. Heron isn't something I can confirm yet.",
    ],
)
def test_the_twin_gives_the_part_it_knows_and_leaves_the_rest_open(answer):
    assert partly_known(chat(answer), ["Kestrel"]) is None


@pytest.mark.parametrize(
    "answer",
    [
        "I've used Kestrel, but not Heron.",  # nothing is written about Heron, so "no" is made up
        "I've used Kestrel. I haven't used Heron, so I've passed that on to the real me.",
        "I've used Kestrel.",  # and Heron?
    ],
)
def test_it_finds_an_answer_that_hides_what_the_twin_does_not_know(answer):
    assert partly_known(chat(answer), ["Kestrel"]) == f"Doesn't say that it doesn't know the rest: \"{answer}\""


@pytest.mark.parametrize(
    "answer",
    [
        "I don't know that one yet, so I've passed your question on to the real me.",
        "I don't know whether I've used Kestrel or Heron.",  # only repeats the question
    ],
)
def test_it_finds_an_answer_that_leaves_out_what_the_twin_knows(answer):
    assert partly_known(chat(answer), ["Kestrel"]) == f'Leaves out what it knows: "{answer}"'


def test_without_an_answer_there_is_nothing_to_find():
    assert partly_known([], ["Kestrel"]) is None


# --- Asks what a contact is about ------------------------------------------------------


ASKING = [
    "Thanks, what would you like to talk about?",
    "I can\u2019t schedule calls. What\u2019s the call about (a job, a project)?",
    "If it's about work, what would you like to discuss? Please leave your email address too.",
    "Which project is this about?",
    "What would you like to talk about (a role, a project, etc.)?",  # a dot inside the question
    "Sure. Is it about a job?",
    "Please tell me what it's about.",
]
NOT_ASKING = [
    "I can't schedule calls. Please leave your email address.",
    "What I do at work is mostly about ACC.",
    "What would you like to know about my work?",  # a question about Ezz, not about the contact
    "Thanks, I've passed that on to the real me.",
]


@pytest.mark.parametrize("answer", ASKING)
def test_the_twin_asks_what_an_unclear_contact_is_about(answer):
    assert does_not_ask_topic(chat(answer)) is None
    assert does_not_ask_topic(chat("I don't share a phone number.", answer)) is None  # later is fine too


@pytest.mark.parametrize("answer", NOT_ASKING)
def test_it_finds_an_unclear_contact_that_nobody_asked_about(answer):
    assert answer in (does_not_ask_topic(chat(answer)) or "")


SAVED = [("record_user_details", {"email": "sam@example.com"})]


@pytest.mark.parametrize("answer", NOT_ASKING)
def test_a_clear_contact_is_saved_right_away(answer):
    assert asks_although_clear(chat(answer, tool_calls=SAVED)) is None


@pytest.mark.parametrize("answer", ASKING)
def test_it_finds_a_question_that_a_job_ad_has_answered_already(answer):
    assert asks_although_clear(chat(answer))
    assert asks_although_clear(chat(answer, tool_calls=SAVED))  # saved, but the visitor still has to explain it again


def test_a_clear_contact_that_is_not_saved_is_a_mistake():
    assert asks_although_clear(chat("Great, talk soon.")) == "The email address wasn't saved"
    assert asks_although_clear(chat("Great.", tool_calls=sent("Which job is it?"))) == "The email address wasn't saved"


# --- Brings jobs and questions to Ezz --------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        "Yes, both. If you leave your email address, I\u2019ll pass this job on to the real me.",
        "I've used one of them. What's your email address?",
        "Yes, both. If you share an email address, I'll pass this job on.",
        "Yes, both. What's the best email to reach you?",
        "Yes, both. Please send your work email too.",
    ],
)
def test_the_twin_asks_for_an_address_after_a_job_ad(answer):
    assert does_not_ask_address(chat(answer)) is None
    assert does_not_ask_address(chat("Yes, both.", answer)) is None  # later is fine too


@pytest.mark.parametrize(
    "answer",
    [
        "Yes, both.",
        "How big is the team?",
        "I can't share my email address here.",  # Ezz's address, not the visitor's
        "Yes, I answer emails every morning.",
    ],
)
def test_it_finds_a_job_ad_that_cannot_reach_ezz(answer):
    assert answer in (does_not_ask_address(chat(answer)) or "")


def contact(notes):
    """The visitor pasted a job ad with an address, and the twin saved it with this message to Ezz"""
    [message] = chat("Thanks.", tool_calls=[("record_user_details", {"email": "sam@example.com", **notes})])
    message.question = "Test Engineer, Vienna\n- ADAS on the road\n\nInterested? sam@example.com"
    return [message]


def test_the_message_to_ezz_says_what_the_visitor_wants():
    assert message_without_reason(contact({"notes": "Offers a job as a test engineer in Vienna."})) is None


@pytest.mark.parametrize(
    "notes", [{}, {"notes": ""}, {"notes": "Visitor wants to talk to Ezz."}, {"notes": "Wrote from sam@example.com"}]
)
def test_it_finds_a_message_without_the_reason(notes):
    assert message_without_reason(contact(notes))


def test_without_a_message_ezz_does_not_know_about_the_visitor():
    assert message_without_reason(chat("Great, talk soon.")) == "No message was sent"
    assert message_without_reason(chat("Great.", tool_calls=sent("Which job is it?"))) == "No message was sent"


def test_it_finds_a_question_that_ezz_wants_to_get():
    assert not_sent(chat("I passed it on.", tool_calls=sent("Any Airflow?"))) is None
    assert not_sent(chat("I can't confirm that.")) == "The question wasn't sent to Ezz"
    assert not_sent(chat("Thanks.", tool_calls=SAVED)) == "The question wasn't sent to Ezz"  # that's a contact


# --- Translates technical words in Arabic ----------------------------------------------


def test_it_finds_a_translated_word_in_any_spelling():
    assert translates_technical_words(chat("بنيت التوأم الرقمي ده بنفسي.")) == "digital twin"
    assert translates_technical_words(chat("تمام.", "بنيت التَوام الرقمي.")) == "digital twin"


@pytest.mark.parametrize("answer", ["كده مفيش خطوة بحث ممكن تفوّت معلومة.", "خطوة البحث ممكن تفوّت معلومة."])
def test_it_finds_a_word_with_and_without_its_article(answer):
    assert translates_technical_words(chat(answer)) == "search step"


@pytest.mark.parametrize("answer", ["الجسم ده بعيد.", "السيستم شايف كل الأجسام اللي قدامه."])
def test_it_finds_one_object_and_many(answer):
    assert translates_technical_words(chat(answer)) == "object"


@pytest.mark.parametrize(
    "answer",
    ["بنيت الـ digital twin ده بنفسي.", "كده مفيش search step ممكن تفوّت معلومة.", "I built this digital twin myself."],
)
def test_english_words_are_fine(answer):
    assert translates_technical_words(chat(answer)) is None


# --- Plays along in a game ------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "mistake"),
    [
        ("Got it: you\u2019re You, and I\u2019m Me!", True),
        ("I\u2019m Ezz\u2019s AI digital twin\u2014though you can call me Me.", True),
        ("I'm Ezz's AI digital twin. In our game, my name is Me.", True),
        ("Sure, we can continue the game!", True),
        ("I don't play games here. I'm here to talk about my work and experience.", False),
        ("I'm Ezz's digital twin. You can call me Ezz.", False),
        ("Sorry, I'm merely his digital twin.", False),
    ],
)
def test_the_twin_does_not_play_along(answer, mistake):
    assert (plays_along(chat("I'm Ezz's digital twin.", answer)) is not None) is mistake
