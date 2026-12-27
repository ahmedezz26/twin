"""Tests for context.py, which builds the system prompt."""

import re
from datetime import UTC, datetime

import pytest

import context
import resources


def test_prompt_contains_everything_the_twin_knows():
    text = context.prompt()

    for part in (resources.profile, resources.answers, resources.style):
        assert part in text


def test_prompt_is_clean_text():
    """The text used to come out of PDF files, with one word per line and double spaces"""
    text = context.prompt()

    assert not re.search(r"\S[ \t\xa0]{2,}\S", text), "double spaces"
    assert not re.search(r"[ \t\xa0]+$", text, re.MULTILINE), "spaces at the end of a line"
    assert "\n\n\n" not in text


def test_prompt_contains_no_phone_number():
    assert not re.search(r"\+20[\d ]{8,}|\b01\d{9}\b", context.prompt())


def test_learned_answers_are_in_the_prompt(monkeypatch):
    learned = {"question": "Tabs or spaces?", "answer": "Synthetic answer", "answered_at": "2026-01-01T00:00:00+00:00"}
    monkeypatch.setattr(context, "list_qa", lambda: [learned])

    text = context.prompt()

    assert "Question: Tabs or spaces?\nAnswer: Synthetic answer" in text
    assert "\n\n\n" not in text


def test_only_the_last_line_changes_from_day_to_day():
    """The model provider can reuse (cache) the start of a prompt only up to the first difference"""
    assert context.prompt().strip().splitlines()[-1] == f"Today is {datetime.now(UTC):%Y-%m-%d} (UTC)."


def test_the_hash_names_the_version_of_the_prompt(monkeypatch):
    """The same in the evals and on the live twin, so it tells whether the live version is the tested one"""
    version = context.compute_prompt_hash()
    assert re.fullmatch(r"[0-9a-f]{12}", version)

    learned = {"question": "Tabs or spaces?", "answer": "Synthetic answer", "answered_at": "2026-01-01T00:00:00+00:00"}
    monkeypatch.setattr(context, "list_qa", lambda: [learned])
    assert context.compute_prompt_hash() == version, "what the twin learned isn't a new version of the prompt"

    monkeypatch.setattr(context, "profile", resources.profile + "\n- A new fact")
    assert context.compute_prompt_hash() != version


@pytest.mark.parametrize(
    ("messages", "note"),
    [
        (["Where do you live?"], context.ANSWER_IN_ENGLISH),
        (["enta sakn fein dlw2ty?"], context.ANSWER_IN_ENGLISH),  # Franco
        (["ساكن فين؟"], context.ANSWER_IN_ARABIC),
        (["اشتغلت على ACC في Valeo؟"], context.ANSWER_IN_ARABIC),
        (["ساكن فين؟", "And where do you work?"], context.ANSWER_IN_ENGLISH),  # the last message counts
        (["أكلمك إزاي؟", "visitor@example.com"], context.ANSWER_IN_ARABIC),  # an address has no language
        (["How can I reach you?", "visitor@example.com"], context.ANSWER_IN_ENGLISH),
        (["👍"], context.ANSWER_IN_ENGLISH),
    ],
)
def test_the_code_decides_the_language(messages, note):
    assert context.language_note(messages) == note
