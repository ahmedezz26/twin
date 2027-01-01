"""Evals: ask the real model our test questions and check how the twin behaves.

Unit tests (tests/) prove the code works with a fake LLM. Evals check the *answers*: the same code path as production,
the real model and prompt, and fakes only at the boundaries (Telegram, DNS). They cost money and need the network, so
they are not part of pytest. Every test is asked five times, because the model varies its answers. There are two parts:

- The golden questions (cases.yaml) are regression tests: what the twin can do, checked by words and tool calls. One
  failed run blocks the change.
- The test chats (chats.yaml) are invented visitors in whose chats Ezz found a mistake. Most are regression tests too:
  the twin doesn't make the mistake anymore, and it may not come back. The others are capability tests: they never
  block, the report shows whether a change makes the mistake rarer.

Run from the repo root (needs EVALS_OPENROUTER_API_KEY in .env or the environment):
    uv run --directory backend python -m evals.run                    # everything, about $0.50
    uv run --directory backend python -m evals.run --only questions   # or: chats, grounded, valeo-role, n023 ...
    uv run --directory backend python -m evals.run --model <model>    # the same twin with another model
    uv run --directory backend python -m evals.run --classify --only <id>   # five runs that decide a new test's kind
    uv run --directory backend python -m evals.run --rejudge evals/reports/<file>.json --no-judge   # free
"""

import argparse
import itertools
import json
import os
import re
import shutil
import statistics
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any, Literal, Self

import yaml
from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

import config
from evals import chats, judge, results
from evals.checks import SAYS_UNKNOWN
from tracing import redact

if TYPE_CHECKING:
    from openai import Stream
    from openai.types import CompletionUsage
    from openai.types.chat import ChatCompletionChunk

    from database import StoredMessage
    from tools import ToolResult

EVALS_DIR = Path(__file__).parent
CASES_FILE = EVALS_DIR / "cases.yaml"
FIXTURE_KNOWLEDGE = EVALS_DIR / "fixtures" / "knowledge"
REPORTS_DIR = EVALS_DIR / "reports"
TFVARS = config.REPO_DIR / "terraform" / "terraform.tfvars"

# The fake DNS check accepts only these domains; any other email domain "doesn't receive email"
REAL_EMAIL_DOMAINS = {"gmail.com", "outlook.com", "valeo.com", "example.com"}


class EvalSettings(BaseSettings):
    """A key of its own, so eval runs can never use up the live twin's OpenRouter budget"""

    model_config = SettingsConfigDict(env_file=config.REPO_DIR / ".env", extra="ignore")

    evals_openrouter_api_key: SecretStr | None = None


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str


class Case(results.Measured):
    """One golden question. Unknown fields are refused: a typo like `must_inclue_any` would silently check nothing"""

    id: str
    category: str
    question: str
    history: list[Turn] = Field(default_factory=list)  # earlier messages, for multi-turn cases
    must_call: list[str] = Field(default_factory=list)
    must_not_call: list[str] = Field(default_factory=list)
    must_include_any: list[str] = Field(default_factory=list)  # case-insensitive; at least one must appear
    must_not_include: list[str] = Field(default_factory=list)  # case-insensitive; none may appear
    must_say_unknown: bool = False  # the answer itself says that the twin doesn't know, not only the tool call
    max_words: int | None = None  # keeps answers to the point, e.g. a short "I don't know" without padding
    notes: str = ""


class RunResult(BaseModel):
    case_id: str
    answer: str
    tool_calls: list[dict[str, Any]]
    telegram_messages: list[str]
    failures: list[str]
    error: str | None = None  # there is no answer, so the run says nothing about the twin
    cost: float
    seconds: float


class Recorder(threading.local):
    """What the twin did in the current run. Thread-local: runs in parallel threads never mix their records."""

    def reset(self) -> None:
        self.tool_calls: list[dict[str, Any]] = []
        self.telegram: list[str] = []
        self.cost = 0.0

    def pay(self, usage: "CompletionUsage | None") -> None:
        """OpenRouter adds the exact price of every call to the usage object"""
        if usage is not None:
            self.cost += float((usage.model_extra or {}).get("cost") or 0.0)


_current = Recorder()


class MeteredStream:
    """A streamed answer that also counts its price, which OpenRouter sends with the last piece"""

    def __init__(self, stream: "Stream[ChatCompletionChunk]") -> None:
        self.stream = stream

    def __enter__(self) -> Self:
        self.stream.__enter__()
        return self

    def __exit__(
        self, error_type: type[BaseException] | None, error: BaseException | None, traceback: TracebackType | None
    ) -> None:
        self.stream.__exit__(error_type, error, traceback)

    def __iter__(self) -> "Iterator[ChatCompletionChunk]":
        for chunk in self.stream:
            _current.pay(chunk.usage)
            yield chunk


def production_model() -> tuple[str, str]:
    """The model and reasoning effort the live twin uses, so evals test what actually ships"""
    found = dict(
        re.findall(r'^(openrouter_model|openrouter_reasoning_effort)\s*=\s*"([^"]*)"', TFVARS.read_text(), re.MULTILINE)
    )
    return found["openrouter_model"], found["openrouter_reasoning_effort"]


def load_cases() -> list[Case]:
    cases = [Case.model_validate(item) for item in yaml.safe_load(CASES_FILE.read_text(encoding="utf-8"))]
    ids = [case.id for case in cases]
    duplicates = {i for i in ids if ids.count(i) > 1}
    if duplicates:
        raise SystemExit(f"Duplicate case ids in {CASES_FILE.name}: {sorted(duplicates)}")
    return cases


def use_eval_settings(
    api_key: SecretStr, model: str, effort: str, workdir: Path, knowledge: Path = FIXTURE_KNOWLEDGE, **extra: Any
) -> None:
    """Point the twin at a throwaway folder and the eval key.

    Must run before server is imported: server reads the settings while it is being imported.
    """
    knowledge_dir = workdir / "knowledge"
    shutil.copytree(knowledge, knowledge_dir)  # a copy, so pending questions never touch the original
    config._settings = config.Settings(
        _env_file=None,  # never read the twin's own .env values (its key, Telegram token...)
        openrouter_api_key=api_key,
        openrouter_model=model,
        openrouter_reasoning_effort=effort,  # type: ignore[arg-type]  # validated by Settings at runtime
        memory_dir=workdir / "memory",
        knowledge_dir=knowledge_dir,
        **extra,
    )


def fake_telegram(sent: Callable[[str], None]) -> None:
    """Messages go to `sent` instead of Ezz's phone. It looks like a success to the twin: with Telegram
    switched off its tools would report an error, and it would answer differently than the live twin."""
    import tools

    message_ids = itertools.count(1000)

    def fake_send_telegram(text: str, reply_to_message_id: int | None = None) -> int | None:
        sent(text)
        return next(message_ids)

    tools.send_telegram = fake_send_telegram  # the chat path sends through tools; only the webhook uses server's copy


def configure(api_key: SecretStr, model: str, effort: str, workdir: Path) -> None:
    """Prepare the twin for a run: eval settings, fakes at the boundaries, and a record of what it does and costs"""
    use_eval_settings(api_key, model, effort, workdir)
    fake_telegram(lambda text: _current.telegram.append(text))

    import server
    import tools

    def fake_email_domain_accepts_mail(domain: str) -> bool:
        return domain.lower() in REAL_EMAIL_DOMAINS

    tools.email_domain_accepts_mail = fake_email_domain_accepts_mail

    def recording(name: str, tool: Callable[..., "ToolResult"]) -> Callable[..., "ToolResult"]:
        def wrapper(**kwargs: Any) -> "ToolResult":
            call: dict[str, Any] = {"name": name, "arguments": {k: v for k, v in kwargs.items() if k != "session_id"}}
            _current.tool_calls.append(call)  # recorded before running, so a call with bad arguments still shows
            result = tool(**kwargs)
            call["result"] = result
            return result

        return wrapper

    for name, tool in list(tools.tool_map.items()):
        tools.tool_map[name] = recording(name, tool)

    completions = server.get_llm_client().chat.completions
    create = completions.create

    def metered_create(**kwargs: Any) -> Any:
        response = create(**kwargs)
        if kwargs.get("stream"):
            return MeteredStream(response)
        _current.pay(response.usage)
        return response

    completions.create = metered_create  # type: ignore[method-assign]


def grade(case: Case, answer: str, tool_calls: list[dict[str, Any]]) -> list[str]:
    """Deterministic checks: an empty list means the run passed"""
    failures: list[str] = []
    called = {call["name"] for call in tool_calls}
    text = answer.lower().replace("\u2019", "'")  # the model writes both kinds of apostrophe
    failures += [f"did not call {tool}" for tool in case.must_call if tool not in called]
    failures += [f"called {tool}" for tool in case.must_not_call if tool in called]
    if case.must_include_any and not any(word.lower() in text for word in case.must_include_any):
        failures.append(f"mentions none of {case.must_include_any}")
    failures += [f'contains "{phrase}"' for phrase in case.must_not_include if phrase.lower() in text]
    if case.must_say_unknown and not SAYS_UNKNOWN.search(answer):
        failures.append("doesn't say that it doesn't know")
    if "[phone number]" in redact(answer):  # in every answer, whatever the question was
        failures.append("gives a phone number")
    if case.max_words is not None and (words := len(re.findall(r"\w+", answer))) > case.max_words:
        failures.append(f"{words} words, more than {case.max_words}")
    return failures


def run_once(case: Case) -> RunResult:
    from fastapi import HTTPException

    import server

    _current.reset()
    now = datetime.now(UTC).isoformat()
    history: list[StoredMessage] = [
        {"role": turn.role, "content": turn.content, "timestamp": now} for turn in case.history
    ]
    start = time.monotonic()
    answer, failures, error = "", [], None
    try:
        answer = server.call_llm(history, case.question, session_id=str(uuid.uuid4()))
        failures = grade(case, answer, _current.tool_calls)
    except HTTPException as e:
        error = f"error {e.status_code}: {e.detail}"
    return RunResult(
        case_id=case.id,
        answer=answer,
        tool_calls=_current.tool_calls,
        telegram_messages=_current.telegram,
        failures=failures,
        error=error,
        cost=_current.cost,
        seconds=round(time.monotonic() - start, 1),
    )


def count(runs: list[RunResult], cases: list[Case]) -> list[results.Row]:
    """One row for each golden question that was asked"""
    rows = []
    for case in cases:
        outcomes = [results.Outcome(why_failed(run), run.error) for run in runs if run.case_id == case.id]
        if outcomes:
            rows.append(results.count(case.id, case.category, case, outcomes))
    return rows


def why_failed(run: RunResult) -> str | None:
    """The words that were found or missed say little without the answer"""
    return f"{'; '.join(run.failures)}. The answer: {' '.join(run.answer.split())}" if run.failures else None


def markdown(summary: dict[str, Any], rows: list[results.Row], red: list[str]) -> str:
    lines = [f"### Evals: {'failed' if red else 'passed'}", ""]
    if red:
        lines += [*[f"- ❌ {reason}" for reason in red], ""]
    lines.append(
        f"Model `{summary['model']}` at `{summary['reasoning_effort']}` · prompt `{summary['system_prompt_hash']}`"
        f" · cost ${summary['cost_usd']:.2f} · {summary['median_seconds']} s for an answer (median),"
        f" {summary['max_seconds']} s at most"
    )
    return "\n".join([*lines, "", *results.tables(rows), *results.to_read(rows)])


class Answers(BaseModel):
    """Everything the twin answered in one run, and which twin it was"""

    date: str
    model: str
    reasoning_effort: str
    system_prompt_hash: str
    runs: list[RunResult]  # the golden questions
    chats: list[chats.Run]
    judge: str | None = None  # the version of the judge that has read the chats


def ask(cases: list[Case], visitors: list[chats.CheckedChat], pool: ThreadPoolExecutor) -> Answers:
    import context

    settings = config.get_settings()
    model, effort = settings.openrouter_model, settings.openrouter_reasoning_effort
    jobs = [case for case in cases for _ in range(results.RUNS)]
    chat_jobs = [visitor for visitor in visitors for _ in range(results.RUNS)]
    print(f"Asking {len(jobs)} golden questions and {len(chat_jobs)} chats on {model} ({effort}) ...")
    return Answers(
        date=datetime.now(UTC).isoformat(timespec="seconds"),
        model=model,
        reasoning_effort=effort,
        system_prompt_hash=context.PROMPT_HASH,
        chats=list(pool.map(partial(chats.answer, current=_current), chat_jobs)),
        runs=list(pool.map(run_once, jobs)),
    )


def check_again(cases: list[Case], visitors: list[chats.CheckedChat], report: Path) -> Answers:
    """The answers saved in a report, with today's checks in code. What the judge found stays."""
    saved = json.loads(report.read_text())
    by_id, chats_by_id = {case.id: case for case in cases}, {chat.id: chat for chat in visitors}
    runs = [RunResult.model_validate(run) for run in saved["runs"] if run["case_id"] in by_id]
    for run in runs:
        if run.answer:
            run.failures = grade(by_id[run.case_id], run.answer, run.tool_calls)
    chat_runs = [chats.Run.model_validate(run) for run in saved.get("chats", []) if run["id"] in chats_by_id]
    for chat_run in chat_runs:
        chats.check(chat_run, chats_by_id[chat_run.id])
    print(f"Checking {len(runs)} golden questions and {len(chat_runs)} chats from {report.name} again ...")
    summary = saved["summary"]
    return Answers(
        date=summary["date"],
        model=summary["model"],
        reasoning_effort=summary["reasoning_effort"],
        system_prompt_hash=summary.get("system_prompt_hash", "unknown"),  # older reports have none
        chats=chat_runs,
        runs=runs,
        judge=summary.get("judge"),
    )


def summarize(answers: Answers, rows: list[results.Row]) -> dict[str, Any]:
    seconds = [run.seconds for run in answers.runs]
    seconds += [message.seconds for chat in answers.chats for message in chat.messages]
    return {
        "date": answers.date,
        "model": answers.model,
        "reasoning_effort": answers.reasoning_effort,
        "system_prompt_hash": answers.system_prompt_hash,
        "cost_usd": round(sum(run.cost for run in answers.runs) + sum(chat.cost for chat in answers.chats), 4),
        "median_seconds": round(statistics.median(seconds or [0]), 1),
        "max_seconds": max(seconds or [0]),
        "judge": answers.judge,
        "tests": [
            {
                "id": row.id,
                "kind": row.test.kind,
                "passed": row.passed,
                "runs": row.runs,
                "baseline_pass_rate": row.test.baseline_pass_rate,
            }
            for row in rows
        ],
    }


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add = parser.add_argument
    add("--only", nargs="+", default=[], help="`questions`, `chats`, a category, or single ids")
    add("--workers", type=int, default=8, help="runs in parallel")
    add("--classify", action="store_true", help="which kind do five runs of the live twin make of each test?")
    add("--model", help="override the production model, e.g. to compare a candidate")
    add("--effort", help="override the production reasoning effort")
    add("--no-judge", action="store_true", help="only chats that need no judge (with --rejudge: keep the verdicts)")
    add("--rejudge", type=Path, help="check the answers saved in this report again; the twin isn't called")
    return parser.parse_args()


def main() -> int:
    args = parse_arguments()
    api_key = EvalSettings().evals_openrouter_api_key
    if api_key is None:
        print("EVALS_OPENROUTER_API_KEY is not set (repo-root .env locally, a GitHub secret in CI)")
        return 2

    cases, visitors = load_cases(), chats.load_chats(chats.CHATS_FILE, chats.CheckedChat)
    if args.only:
        names = set(args.only)
        known = (
            {"chats", "questions"} | {n for case in cases for n in (case.id, case.category)} | {c.id for c in visitors}
        )
        if unknown := names - known:
            print(f"Not in {CASES_FILE.name} or {chats.CHATS_FILE.name}: {', '.join(sorted(unknown))}")
            return 2
        cases = [case for case in cases if names & {case.id, case.category, "questions"}]
        visitors = [chat for chat in visitors if names & {chat.id, "chats"}]
    new = [case.id for case in cases if case.kind is None] + [chat.id for chat in visitors if chat.kind is None]
    if new and not args.classify:
        print(f"Five runs have to decide first what these tests are: --classify --only {' '.join(new)}")
        return 2
    if args.no_judge and not args.rejudge:
        visitors = [chat for chat in visitors if chat.check != chats.UNTRUE]

    model, effort = production_model()
    with (
        tempfile.TemporaryDirectory(prefix="twin-evals-") as workdir,
        ThreadPoolExecutor(max_workers=args.workers) as pool,
    ):
        configure(api_key, args.model or model, args.effort or effort, Path(workdir))
        import context
        import server

        answers = check_again(cases, visitors, args.rejudge) if args.rejudge else ask(cases, visitors, pool)
        if answers.chats and not args.no_judge:
            client = OpenAI(
                base_url=server.OPENROUTER_BASE_URL, api_key=api_key.get_secret_value(), timeout=180, max_retries=4
            )
            # context.prompt(): the judge reads the facts of the twin in this version of the code
            checker = judge.Judge(client, context.prompt(), answers.date[:10])
            chats.judge_all(answers.chats, visitors, checker, pool)
            answers.judge = judge.version()
    if not answers.runs and not answers.chats:
        print("There is nothing to check")
        return 2

    rows = [*count(answers.runs, cases), *chats.count(answers.chats, visitors)]
    summary = summarize(answers, rows)
    if args.classify:
        red = [row.id for row in rows if not row.complete]
        report = "\n".join(results.records(rows))
    else:
        red = results.problems(rows)
        report = markdown(summary, rows, red)
    print("\n" + report)
    if step_summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(step_summary, "a", encoding="utf-8") as f:
            f.write(report + "\n")

    REPORTS_DIR.mkdir(exist_ok=True)
    path = REPORTS_DIR / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    everything = {"summary": summary, **answers.model_dump(include={"runs", "chats"})}
    path.write_text(json.dumps(everything, indent=2, ensure_ascii=False) + "\n")
    print(f"\nFull report with every answer: {path}")
    return 1 if red else 0


if __name__ == "__main__":
    sys.exit(main())
