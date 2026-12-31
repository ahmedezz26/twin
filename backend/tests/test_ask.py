"""Tests for the runner of the test questions (evals/ask.py): it must never reach Ezz's phone or the live data."""

import pytest
from pydantic import SecretStr, ValidationError

import config
import tools
from evals import ask, run
from tests.test_stream import text_stream, tool_stream


@pytest.fixture
def asking(monkeypatch, tmp_path):
    """The twin set up like in a run, with one learned answer"""
    learned = tmp_path / "live-copy"
    (learned / "qa").mkdir(parents=True)
    (learned / "qa" / "1.json").write_text('{"question": "SYNTHETIC?", "answer": "Yes.", "answered_at": "2026-01-01"}')
    monkeypatch.setattr(config, "_settings", config._settings)  # put back after the test
    monkeypatch.setattr(tools, "send_telegram", tools.send_telegram)
    run.use_eval_settings(SecretStr("key"), "test-model", "low", tmp_path / "work", knowledge=learned)
    sent: list[str] = []
    run.fake_telegram(sent.append)
    return sent, learned


def test_an_unknown_question_goes_to_the_stand_in_and_the_twin_sees_a_success(asking, llm):
    sent, learned = asking
    llm.answers = [tool_stream("record_unknown_question", {"question": "Favourite toy?"}), text_stream("Passed on.")]

    [line] = ask.ask(ask.Chat(id="toy", questions=["What is your favourite toy?"]))

    assert line.startswith("✅ toy-")
    assert "Favourite toy?" in sent[0]
    assert llm.calls[1]["messages"][-1]["content"] == '{"status": "success", "sent": "Favourite toy?"}'
    assert "SYNTHETIC?" in llm.calls[0]["messages"][0]["content"]  # the twin knows the learned answers
    assert [file.name for file in learned.iterdir()] == ["qa"]  # the waiting question went into the throwaway copy


def test_the_questions_of_a_chat_belong_together(asking, llm):
    llm.answers = [text_stream("In France."), text_stream("Tests.")]

    ask.ask(ask.Chat(id="follow-up", questions=["Where?", "What?"]))

    assert [message["content"] for message in llm.calls[1]["messages"][1:-1]] == ["Where?", "In France.", "What?"]


def test_a_failed_answer_is_reported(asking, llm):
    llm.answers = [text_stream()]

    [line] = ask.ask(ask.Chat(id="empty", questions=["Where?"]))

    assert line.startswith("❌")


def test_nothing_starts_before_everything_is_there(monkeypatch, tmp_path):
    monkeypatch.setattr(ask, "LIVE_KNOWLEDGE", config.REPO_DIR / "not-there")
    nothing = ask.AskSettings(
        _env_file=None, evals_openrouter_api_key=None, langfuse_public_key="", langfuse_secret_key=None
    )

    assert len(ask.missing(nothing)) == 3


def test_the_question_files_are_valid(tmp_path):
    for file in (run.EVALS_DIR / "questions").glob("*.yaml"):
        assert ask.load_chats(file)

    double = tmp_path / "double.yaml"
    double.write_text("- {id: a, questions: [Hi]}\n- {id: a, questions: [Hi]}")
    with pytest.raises(SystemExit, match="Duplicate"):
        ask.load_chats(double)
    with pytest.raises(ValidationError):
        ask.Chat(id="../x", questions=["Hi"])
