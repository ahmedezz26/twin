"""Tests for the reading job: which chats it takes, what stays on the laptop, and the page.

Langfuse is a small fake that searches in a list of steps. All chats are invented.
"""

import json
import socket
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from urllib.parse import parse_qs, urlsplit

import pytest
from openai import APIConnectionError, OpenAI
from pydantic import SecretStr

import config
from evals import judge
from monitoring import chats, page, read, second_opinion
from monitoring.folder import Folder
from tests.conftest import FakeLLM
from tests.test_evals_judge import verdict
from tests.test_telegram import FakeResponse

# The judge gets only the part between these two headings
PROMPT = "You are the twin.\n\n## Basics\n\nI work at Acme.\n\n# How Ezz talks\n\nShort."


def steps(chat, number, question, days_ago=0.0, answer="At Acme.", tool=None, **other):
    """The steps of one question, as Langfuse gives them back: texts and JSON, newest first"""
    start = datetime.now(UTC) - timedelta(days=days_ago) + timedelta(seconds=10 * number)
    trace = f"{chat}-{number}"

    def step(name, kind, after, **details):
        times = {
            "startTime": (start + timedelta(seconds=after)).isoformat(),
            "endTime": (start + timedelta(seconds=after + 1)).isoformat(),
        }
        common = {"id": f"{trace}-{after}", "traceId": trace, "sessionId": chat, "name": name, "type": kind}
        common |= {"environment": "live", "release": "abc1234", "statusMessage": "", "metadata": {}, "input": None}
        return {**common, "output": None, "usageDetails": {}, "totalCost": None, **times, **details}

    about = {"result": "complete", "allow_reading": True, "signed_in": False}
    root = step("answer-question", "AGENT", 0, input=question, output=answer, metadata=about)
    root |= {"endTime": (start + timedelta(seconds=4)).isoformat(), **other}
    calls = [{"function": {"name": tool[0], "arguments": json.dumps(tool[1])}}] if tool else []
    messages = {"messages": [{"role": "system", "content": PROMPT}, {"role": "user", "content": question}]}
    found = [root, step("load-conversation", "SPAN", 1, output="[]")]
    found.append(
        step(
            "generate-answer",
            "GENERATION",
            2,
            input=json.dumps(messages),
            output=json.dumps({"role": "assistant", "content": None if tool else answer, "tool_calls": calls}),
            usageDetails={"output_reasoning_tokens": 7},
            totalCost=0.001,
            metadata={"finish_reason": "stop"},
        )
    )
    if tool:
        found.append(step(tool[0], "TOOL", 3, input=json.dumps(tool[1]), output='{"status": "success"}'))
    if "environment" in other:
        for one in found:
            one["environment"] = other["environment"]
    return found[::-1]


class FakeLangfuse:
    def __init__(self):
        self.steps = []
        self.thumbs: dict[str, bool] = {}  # trace id -> up?

    def urlopen(self, request, timeout=None):
        assert timeout is not None
        url = urlsplit(request.full_url)
        if url.path == "/api/public/v3/scores":
            return FakeResponse(self._scores({name: values[0] for name, values in parse_qs(url.query).items()}))
        if request.get_method() == "DELETE":
            gone = json.loads(request.data)["traceIds"]
            self.steps = [step for step in self.steps if step["traceId"] not in gone]
            return FakeResponse({"message": "ok"})
        search = {name: values[0] for name, values in parse_qs(url.query).items()}
        found = [step for step in self.steps if self._fits(step, search)]
        start, size = int(search.get("cursor", 0)), 3  # small pages, so every test also reads the next one
        more = {"cursor": str(start + size)} if start + size < len(found) else {}
        return FakeResponse({"data": found[start : start + size], "meta": more})

    def _scores(self, search):
        if "toTimestamp" in search:
            return {"data": [], "meta": {}}  # old ones, to delete: see test_trace_deletion.py
        assert (search["name"], search["environment"], search["fields"]) == ("visitor_thumb", "live", "subject")
        found = [{"value": up, "subject": {"kind": "trace", "id": trace}} for trace, up in self.thumbs.items()]
        start = int(search.get("cursor", 0))
        return {"data": found[start : start + 1], "meta": {"cursor": str(start + 1)} if start + 1 < len(found) else {}}

    @staticmethod
    def _fits(step, search):
        for condition in json.loads(search.get("filter", "[]")):
            assert (condition["type"], condition["operator"]) == ("stringOptions", "any of")
            if step[condition["column"]] not in condition["value"]:
                return False
        time = datetime.fromisoformat(step["startTime"])
        return (
            time >= datetime.fromisoformat(search["fromStartTime"])
            and ("toStartTime" not in search or time < datetime.fromisoformat(search["toStartTime"]))
            and search.get("environment", step["environment"]) == step["environment"]
            and search.get("name", step["name"]) == step["name"]
        )


@pytest.fixture
def langfuse(settings, monkeypatch):
    keys = {"langfuse_public_key": "pk-test", "langfuse_secret_key": SecretStr("sk-test")}
    monkeypatch.setattr(config, "_settings", settings.model_copy(update=keys))
    fake = FakeLangfuse()
    monkeypatch.setattr(urllib.request, "urlopen", fake.urlopen)
    return fake


@pytest.fixture
def folder(tmp_path):
    return Folder(tmp_path / "chats")


# --- Which chats ---------------------------------------------------------------------


def test_only_agreed_chats_of_real_visitors_are_found(langfuse):
    langfuse.steps = [
        *steps("agreed", 1, "Where do you work?"),
        *steps("agreed", 2, "Since when?"),
        *steps("not-agreed", 1, "Hi", metadata={"result": "complete"}),
        *steps("a-test", 1, "Hi", environment="invented-test"),
    ]

    found = chats.find(days=25)

    assert {chat: set(traces) for chat, traces in found.items()} == {"agreed": {"agreed-1", "agreed-2"}}


def test_the_choice_is_random_and_never_the_same_chat_twice():
    drawn: Counter[str] = Counter()
    for _ in range(300):
        chosen = chats.pick(["a", "b", "c", "d"], 2)
        assert len(set(chosen)) == 2
        drawn.update(chosen)
    assert all(count > 75 for count in drawn.values())  # 150 each on average: no chat is preferred


def test_a_downloaded_chat_has_everything_that_the_page_shows(langfuse):
    asked = ("record_unknown_question", {"question": "Favourite toy?"})
    langfuse.steps = [
        *steps("chat", 2, "And your favourite toy?", answer="I passed it on.", tool=asked),
        *steps("other", 1, "Hi"),
        *steps("chat", 1, "Where do you work?"),
    ]

    [chat] = chats.download(["chat"], {})

    assert [message["question"] for message in chat["messages"]] == ["Where do you work?", "And your favourite toy?"]
    assert chat["prompt"] == PROMPT
    assert (chat["session"], chat["release"], chat["signed_in"]) == ("chat", "abc1234", False)
    first, second = chat["messages"]
    assert (first["answer"], first["result"], first["seconds"], first["cost"]) == ("At Acme.", "complete", 4.0, 0.001)
    assert [step["name"] for step in second["steps"]] == [
        "load-conversation",
        "generate-answer",
        "record_unknown_question",
    ]
    assert second["steps"][1]["asked_for"] == ["record_unknown_question"]
    assert json.loads(second["steps"][2]["input"]) == {"question": "Favourite toy?"}


def test_an_answer_that_failed_says_so(langfuse):
    failed = {
        "statusMessage": "HTTPException: 504",
        "output": "",
        "metadata": {"allow_reading": True, "result": "error"},
    }
    langfuse.steps = steps("chat", 1, "Hi", **failed)

    [chat] = chats.download(["chat"], {})

    assert chat["messages"][0]["error"] == "HTTPException: 504"
    assert chat["messages"][0]["result"] == "error"


# --- What stays on the laptop ---------------------------------------------------------


def chat_on_laptop(session, *traces):
    message = {"question": f"Secret question of {session}", "answer": "Secret answer", "steps": []}
    return {"session": session, "messages": [{**message, "trace": trace} for trace in traces]}


def everything_in(folder):
    return "".join(file.read_text() for file in folder.path.iterdir())


def test_a_chat_keeps_its_number_and_is_never_offered_again(folder):
    folder.add([chat_on_laptop("a", "a-1"), chat_on_laptop("b", "b-1")])
    folder.remove_missing({"b": {"b-1": 0.0}})
    folder.add([chat_on_laptop("c", "c-1")])

    assert [chat["id"] for chat in folder.load("records")] == ["c002", "c003"]
    assert folder.unread(["a", "b", "c", "d"]) == ["d"]
    assert folder.load("samples") == {"round": 2, "ids": ["c003"]}


@pytest.mark.parametrize("still_there", [{}, {"a": {"a-2": 0.0}}])  # deleted, or its first question got too old
def test_a_chat_that_is_gone_from_langfuse_is_gone_here_too(folder, still_there):
    folder.add([chat_on_laptop("a", "a-1", "a-2"), chat_on_laptop("b", "b-1")])
    mine = {"id": "n1", "record_id": "c001", "part": "m0.answer", "text": "Secret answer", "note": "My own words"}
    folder.save(
        "annotations", {"version": 4, "notes": [mine], "verdicts": {"c001": {"verdict": "bad"}}, "decisions": {}}
    )
    folder.save("suggestions", [{"id": "s1", "record_id": "c001", "text": "Secret answer", "why": "Secret"}])

    assert folder.remove_missing({**still_there, "b": {"b-1": 0.0}}) == 1

    assert [chat["session"] for chat in folder.load("records")] == ["b"]
    notes = folder.load("annotations")
    assert notes["notes"] == [{**mine, "text": ""}]
    assert notes["verdicts"] == {"c001": {"verdict": "bad"}}
    assert notes["version"] == 5  # a page that is still open must not write the old text back
    assert folder.load("suggestions") == []
    (folder.path / "records.json").unlink()  # the other chat
    assert "Secret" not in everything_in(folder)


def test_only_this_user_may_open_the_folder(folder):
    folder.add([chat_on_laptop("a", "a-1")])
    assert folder.path.stat().st_mode & 0o077 == 0


# --- The whole job -------------------------------------------------------------------


@pytest.fixture
def job(langfuse, tmp_path, monkeypatch):
    """Runs the job without opening a browser; `typed` is what the reader types"""
    monkeypatch.setattr(read, "show", lambda server: server.server_close())
    monkeypatch.setattr(second_opinion, "client", lambda: None)  # never the real key from .env

    def run(*arguments, typed=(), keyboard=None):
        answers = iter(typed)
        monkeypatch.setattr("builtins.input", keyboard or (lambda question: next(answers)))
        read.main(["--folder", str(tmp_path / "chats"), "--port", "0", *arguments])
        return Folder(tmp_path / "chats")

    return run


def test_it_says_how_many_there_are_and_downloads_what_is_asked_for(langfuse, job, capsys):
    langfuse.steps = [step for n in range(5) for step in steps(f"chat{n}", 1, "A private question")]
    langfuse.steps += steps("last-month", 1, "Hi", days_ago=10)

    folder = job("--days", "7", typed=["many", "3"])  # the first answer isn't a number: asked again

    assert len(folder.load("records")) == 3
    printed = capsys.readouterr().out
    assert "5 chats in the last 7 days" in printed
    assert "private" not in printed

    folder = job("--days", "7", typed=["10"])  # more than there are: the rest
    assert len(folder.load("records")) == 5


def test_enter_alone_takes_ten(langfuse, job):
    langfuse.steps = [step for n in range(12) for step in steps(f"chat{n}", 1, "Hi")]
    assert len(job(typed=[""]).load("records")) == 10


def test_without_a_keyboard_it_takes_ten_instead_of_asking(langfuse, job):
    def no_keyboard(question):
        raise EOFError

    langfuse.steps = [step for n in range(12) for step in steps(f"chat{n}", 1, "Hi")]
    assert len(job(keyboard=no_keyboard).load("records")) == 10


def test_without_new_chats_it_shows_the_ones_from_before(langfuse, job, capsys):
    langfuse.steps = steps("chat", 1, "Hi")
    job(typed=["1"])

    folder = job()  # doesn't ask

    assert len(folder.load("records")) == 1
    assert "1 chat in the last 7 days, 0 of them new" in capsys.readouterr().out


def test_every_chat_with_a_thumbs_down_is_read_on_top_of_the_random_ones(langfuse, job, capsys):
    langfuse.steps = [step for n in range(20) for step in steps(f"chat{n}", 1, "Hi") + steps(f"chat{n}", 2, "And?")]
    langfuse.thumbs = {"chat3-2": False, "chat7-1": False, "chat7-2": True, "chat9-1": True}

    folder = job(typed=["4"])

    records = {chat["session"]: chat for chat in folder.load("records")}
    assert sum(chat["random"] for chat in records.values()) == 4
    assert {session for session, chat in records.items() if not chat["random"]} <= {"chat3", "chat7"}
    assert {"chat3", "chat7"} <= set(records)
    assert [message["thumb"] for message in records["chat7"]["messages"]] == [False, True]
    assert [message["thumb"] for message in records["chat3"]["messages"]] == [None, False]
    first_two = [chat["session"] for chat in folder.load("records")][:2]
    assert set(first_two) == {"chat3", "chat7"}  # read first
    assert "20 of them new, 2 with a thumbs down" in capsys.readouterr().out


def test_chats_with_a_thumbs_down_have_the_same_chance_to_be_a_random_one(langfuse, job):
    langfuse.steps = [step for n in range(3) for step in steps(f"chat{n}", 1, "Hi")]
    langfuse.thumbs = {"chat0-1": False}

    folder = job(typed=["3"])  # all of them: without the one with the thumb, the twin would look too good

    assert all(chat["random"] for chat in folder.load("records"))


def test_without_any_chat_it_stops(langfuse, job, capsys):
    job()
    assert "nothing to read" in capsys.readouterr().out


def test_it_also_deletes_old_traces_and_old_copies(langfuse, job, capsys):
    langfuse.steps = steps("chat", 1, "Hi", days_ago=24)
    job("--days", "25", typed=["1"])
    langfuse.steps = steps("chat", 1, "Hi", days_ago=26)

    folder = job()

    assert langfuse.steps == []
    assert folder.load("records") == []
    assert "daily job" not in capsys.readouterr().out  # one day late is normal: it runs once a day


def test_it_warns_when_the_daily_deletion_has_stopped(langfuse, job, capsys):
    langfuse.steps = steps("chat", 1, "Hi", days_ago=28)
    job()
    assert "daily job" in capsys.readouterr().out


def test_without_keys_it_explains_what_is_missing(settings, tmp_path):
    with pytest.raises(SystemExit, match="env.langfuse"):
        read.main(["--folder", str(tmp_path)])


def test_chats_are_never_saved_inside_the_repository(langfuse):
    with pytest.raises(SystemExit, match="outside the repository"):
        read.main(["--folder", str(config.REPO_DIR / "chats")])


# --- The judge -----------------------------------------------------------------------


def waiting_chat(number, prompt=PROMPT, **other):
    message = {"question": f"Question {number}?", "answer": f"Answer {number}.", "trace": f"t{number}", "steps": []}
    return {"session": f"s{number}", "started": "2031-01-02T10:00:00Z", "prompt": prompt, "messages": [message]} | other


def read_by(folder, *answers):
    llm = FakeLLM(*answers)
    second_opinion.read(folder, cast(OpenAI, llm))
    return llm


def test_the_judge_reads_each_chat_next_to_what_the_twin_knew_then(folder):
    folder.add([waiting_chat(1), waiting_chat(2, PROMPT.replace("Acme", "Newer Inc."))])

    llm = read_by(folder, verdict("Pass", "Fine."), verdict("Fail", "Not in the data."))

    texts = [call["messages"][0]["content"][0]["text"] for call in llm.calls]
    assert "I work at Acme." in texts[0]
    assert "I work at Newer Inc." in texts[1]
    assert "2031-01-02" in texts[0]
    assert "Visitor: Question 1?\nTwin: Answer 1." in llm.calls[0]["messages"][1]["content"]
    assert folder.load("judgements") == {
        "c001": {"result": "Pass", "critique": "Fine.", "judge": judge.version()},
        "c002": {"result": "Fail", "critique": "Not in the data.", "judge": judge.version()},
    }


def test_the_judge_reads_no_chat_twice(folder):
    folder.add([waiting_chat(1)])
    read_by(folder, verdict("Pass"))
    folder.add([waiting_chat(2)])

    llm = read_by(folder, verdict("Fail"))

    assert len(llm.calls) == 1
    assert list(folder.load("judgements")) == ["c001", "c002"]


def test_a_chat_that_the_judge_cannot_read_does_not_stop_it(folder, capsys):
    folder.add([waiting_chat(1, prompt=""), waiting_chat(2), waiting_chat(3)])

    read_by(folder, verdict("Maybe", "A private word"), verdict("Pass"))

    assert list(folder.load("judgements")) == ["c003"]
    printed = capsys.readouterr().out
    assert "c001" in printed
    assert "c002" in printed
    assert "private" not in printed


def test_without_credit_or_network_it_stops_and_tries_again_next_time(folder, capsys):
    folder.add([waiting_chat(1), waiting_chat(2)])

    llm = read_by(folder, APIConnectionError(request=cast(Any, None)))

    assert len(llm.calls) == 1  # not once for each chat
    assert "next start" in capsys.readouterr().out
    read_by(folder, verdict("Pass"), verdict("Pass"))
    assert len(folder.load("judgements")) == 2


def test_the_judges_words_about_a_chat_go_with_the_chat(folder):
    folder.add([waiting_chat(1), waiting_chat(2)])
    read_by(folder, verdict("Fail", "Secret 1"), verdict("Pass", "Secret 2"))

    folder.remove_missing({"s2": {"t2": 0.0}})

    judgements = folder.load("judgements")
    assert (judgements["c001"]["result"], judgements["c001"]["critique"]) == ("Fail", "")  # still counts
    assert judgements["c002"]["critique"] == "Secret 2"


def test_the_judge_starts_with_the_page(langfuse, job, monkeypatch, capsys):
    started = []
    monkeypatch.setattr(second_opinion, "client", lambda: "the client")
    monkeypatch.setattr(second_opinion, "start", lambda folder, llm: started.append(llm))
    langfuse.steps = steps("chat", 1, "Hi") + steps("chat2", 1, "Hi")

    job(typed=["2"])
    assert started == ["the client"]
    assert "The judge reads 2 chats" in capsys.readouterr().out

    job("--no-judge")
    assert len(started) == 1


def test_without_its_key_the_page_works_without_the_judge(langfuse, job, capsys):
    langfuse.steps = steps("chat", 1, "Hi")
    assert len(job(typed=["1"]).load("records")) == 1
    assert "EVALS_OPENROUTER_API_KEY" in capsys.readouterr().out


# --- The page ------------------------------------------------------------------------


@pytest.fixture
def browser(folder):
    """Sends one request to the page, without a network"""
    handler = page.handler_for(folder)

    def send(method, path, body=None, **headers):
        mine, theirs = socket.socketpair()
        data = json.dumps(body).encode() if body is not None else b""
        lines = {"Host": "localhost:8792", "Content-Type": "application/json", "Content-Length": str(len(data))}
        lines |= {name.replace("_", "-"): value for name, value in headers.items()}
        head = "".join(f"{name}: {value}\r\n" for name, value in lines.items())

        def answer_it() -> None:
            handler(theirs, ("127.0.0.1", 1), None)  # type: ignore[arg-type]
            theirs.shutdown(socket.SHUT_WR)

        mine.settimeout(5)
        with mine, theirs, ThreadPoolExecutor() as pool:  # at the same time: a big file doesn't fit into the pipe
            mine.sendall(f"{method} {path} HTTP/1.0\r\n{head}\r\n".encode() + data)
            running = pool.submit(answer_it)
            answer = b"".join(iter(lambda: mine.recv(65536), b""))
            running.result()
        top, _, content = answer.partition(b"\r\n\r\n")
        return int(top.split()[1]), top.decode(), content.decode()

    return send


def test_the_page_runs_only_its_own_script(browser):
    status, top, html = browser("GET", "/")
    assert status == 200
    assert "script-src 'self'" in top  # a visitor's text can never run as code
    assert "<script src=" in html
    assert "<script>" not in html
    assert browser("GET", "/page.js")[0] == 200


def test_notes_are_saved_and_an_old_tab_cannot_overwrite_them(browser, folder):
    notes = {"version": 0, "notes": [], "verdicts": {"c001": {"verdict": "good"}}, "decisions": {}}

    assert browser("POST", "/api/annotations", notes)[0] == 200
    assert folder.load("annotations")["verdicts"] == notes["verdicts"]

    status, _, newer = browser("POST", "/api/annotations", {**notes, "verdicts": {}})
    assert status == 409
    assert json.loads(newer)["verdicts"] == notes["verdicts"]


@pytest.mark.parametrize(
    ("method", "path", "headers", "status"),
    [
        ("GET", "/api/records", {"Host": "evil.example"}, 403),  # another website that points to this laptop
        ("POST", "/api/annotations", {"Host": "evil.example"}, 403),
        ("POST", "/api/annotations", {"Content_Type": "text/plain"}, 403),  # what a form on another website can send
        ("POST", "/api/records", {}, 404),
        ("GET", "/../config.py", {}, 404),
        ("GET", "/api/sessions", {}, 404),
    ],
)
def test_other_websites_and_other_files_are_refused(browser, method, path, headers, status):
    assert browser(method, path, {} if method == "POST" else None, **headers)[0] == status
