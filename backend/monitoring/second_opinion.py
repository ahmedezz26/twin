"""The judge of the evals reads the downloaded chats as well, while the reader reads them.

It is the same judge as in the evals, so it finds only one kind of mistake: the twin says something about Ezz that isn't
true. The page shows its verdict only after the reader's own mark. So the verdict can't influence the mark, and the two
together show how good the judge is on the live twin.

Visitors who ticked the box agreed that an AI service may read their chat. It costs about one cent for each chat.
"""

import threading

from openai import OpenAI, OpenAIError
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

import config
from evals import judge
from evals.checks import Message
from langfuse_api import Json
from monitoring.folder import Folder
from server import OPENROUTER_BASE_URL

TIMEOUT_SECONDS = 180


class JudgeSettings(BaseSettings):
    """The key of the evals, so reading chats can never use up the live twin's budget"""

    model_config = SettingsConfigDict(env_file=config.REPO_DIR / ".env", extra="ignore")

    evals_openrouter_api_key: SecretStr | None = None


def client() -> OpenAI | None:
    key = JudgeSettings().evals_openrouter_api_key
    if key is None:
        return None
    return OpenAI(base_url=OPENROUTER_BASE_URL, api_key=key.get_secret_value(), timeout=TIMEOUT_SECONDS)


def not_read_yet(folder: Folder) -> list[Json]:
    done = folder.load("judgements")
    return [chat for chat in folder.load("records") if chat["id"] not in done]


def start(folder: Folder, llm: OpenAI) -> None:
    """In the background, so nobody waits for it. It ends together with the page."""
    threading.Thread(target=read, args=(folder, llm), daemon=True).start()


def read(folder: Folder, llm: OpenAI) -> None:
    """One chat after the other: the long part of the judge's text is then already in the provider's cache"""
    cost = 0.0
    for chat in not_read_yet(folder):
        try:
            # What the twin knew in this chat: its data may have changed since
            reader = judge.Judge(llm, chat["prompt"], chat["started"][:10])
            verdict = reader([Message(question=m["question"], answer=m["answer"]) for m in chat["messages"]])
        except OpenAIError as error:  # no credit, no network: it would be the same for the next chat
            print(f"The judge stopped ({type(error).__name__}). It goes on at the next start.", flush=True)
            return
        except (ValueError, TypeError, IndexError) as error:  # never its text: it can contain words from the chat
            print(f"The judge couldn't read chat {chat['id']} ({type(error).__name__}).", flush=True)
            continue
        cost += verdict.cost
        found = {"result": verdict.result, "critique": verdict.critique, "judge": judge.version()}
        folder.save("judgements", folder.load("judgements") | {chat["id"]: found})
    print(f"The judge has finished. It cost ${cost:.2f}.", flush=True)
