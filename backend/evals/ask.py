"""Ask the twin test questions and record a complete trace of every answer in Langfuse, for error analysis.

Nothing is graded here (run.py does that). The questions take the same way as a visitor's: the streaming code,
the production model and prompt, and a copy of what the live twin has learned. Only Telegram is a stand-in.

Costs money (about $0.001 per question). Run from the repo root, with Langfuse running:
    uv run --directory backend python -m evals.ask evals/questions/try.yaml

Needs in .env: EVALS_OPENROUTER_API_KEY, LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY.
Needs knowledge/live-copy/qa/: the learned answers, copied from the live twin's bucket (private, ignored by git).
"""

import argparse
import subprocess
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

import config
from evals.run import fake_telegram, production_model, use_eval_settings

LIVE_KNOWLEDGE = config.REPO_DIR / "knowledge" / "live-copy"


class AskSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=config.REPO_DIR / ".env", extra="ignore")

    evals_openrouter_api_key: SecretStr | None = None
    langfuse_public_key: str = ""
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str = "http://localhost:3000"


class Chat(BaseModel):
    """One visitor: their questions, asked one after the other in the same chat"""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9-]+$")  # becomes part of the session's name in Langfuse
    questions: list[str] = Field(min_length=1)


def load_chats(file: Path) -> list[Chat]:
    chats = [Chat.model_validate(item) for item in yaml.safe_load(file.read_text(encoding="utf-8"))]
    ids = [chat.id for chat in chats]
    if duplicates := {i for i in ids if ids.count(i) > 1}:
        raise SystemExit(f"Duplicate ids in {file.name}: {sorted(duplicates)}")
    return chats


def ask(chat: Chat) -> list[str]:
    """Ask all questions of a chat. Returns one line per question, with how its answer ended"""
    import server

    session_id = f"{chat.id}-{uuid.uuid4().hex[:8]}"  # readable in Langfuse, new for every run
    lines = []
    for number, question in enumerate(chat.questions, start=1):
        start = time.monotonic()
        last = None
        for event in server.stream_answer(question, session_id):
            last = event
        ending = last.event if last else "nothing"
        lines.append(
            f"{'✅' if ending == 'done' else '❌'} {session_id} #{number}: {ending}, {time.monotonic() - start:.1f} s"
        )
    return lines


def missing(settings: AskSettings) -> list[str]:
    """What has to be set up before the first question"""
    problems = []
    if settings.evals_openrouter_api_key is None:
        problems.append("EVALS_OPENROUTER_API_KEY is not set in .env")
    if not settings.langfuse_public_key or settings.langfuse_secret_key is None:
        problems.append("LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are not set in .env: nothing would be recorded")
    if not list(LIVE_KNOWLEDGE.glob("qa/*.json")):
        problems.append(f"No learned answers in {LIVE_KNOWLEDGE.relative_to(config.REPO_DIR)}/qa: copy them first")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", type=Path, help="the questions, e.g. evals/questions/try.yaml")
    parser.add_argument("--workers", type=int, default=4, help="chats at the same time")
    args = parser.parse_args()

    settings = AskSettings()
    if problems := missing(settings):
        print("\n".join(problems))
        return 2
    assert settings.evals_openrouter_api_key  # noqa: S101 - checked by missing(); this tells mypy
    chats = load_chats(args.file)
    model, effort = production_model()
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True)  # noqa: S607

    with tempfile.TemporaryDirectory(prefix="twin-ask-") as workdir:
        use_eval_settings(
            settings.evals_openrouter_api_key,
            model,
            effort,
            Path(workdir),
            knowledge=LIVE_KNOWLEDGE,
            langfuse_public_key=settings.langfuse_public_key,
            langfuse_secret_key=settings.langfuse_secret_key,
            langfuse_base_url=settings.langfuse_base_url,
            langfuse_environment="test-questions",
            langfuse_release=commit.stdout.strip(),
        )
        fake_telegram(lambda text: None)

        print(f"Asking {sum(len(chat.questions) for chat in chats)} questions on {model} ({effort})...")
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            lines = [line for answered in pool.map(ask, chats) for line in answered]
    print("\n".join(lines))
    print(f"\nTraces: {settings.langfuse_base_url} (environment: test-questions)")
    return 1 if any(line.startswith("❌") for line in lines) else 0


if __name__ == "__main__":
    sys.exit(main())
