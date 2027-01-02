"""Reading real chats: picks some at random and opens them on a page. Runs only on the laptop.

    ./scripts/read_chats.sh --days 7

The random chats show how often the twin makes a mistake. Every other chat with a thumbs down is read too, because a
mistake is more likely there, but counted separately: together they would make the twin look worse than it is.

Only chats whose visitors agreed to it on the first screen are in Langfuse. The chats are saved outside the
repository, which is public, and never printed here. A copy doesn't live longer than the original: what is gone
from Langfuse, because of its age or because its visitor deleted it, is removed here at the next start.

The judge of the evals reads the same chats in the background (see second_opinion.py). --no-judge leaves it out.
"""

import argparse
import webbrowser
from datetime import UTC, datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

import langfuse_api
from config import REPO_DIR
from monitoring import chats, second_opinion
from monitoring.folder import Folder
from monitoring.page import handler_for
from trace_deletion import MAX_AGE_DAYS, delete_older_than

USUAL_COUNT = 10


def show(server: ThreadingHTTPServer) -> None:
    address = f"http://localhost:{server.server_port}"
    print(f"The chats are at {address}. Press Ctrl+C here when you have finished.", flush=True)
    webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nClosed. Your notes are saved.")
    finally:
        server.server_close()


def clean_up(folder: Folder) -> dict[str, dict[str, datetime]]:
    """Delete what is too old, in Langfuse and here; returns the chats that are left in Langfuse"""
    # The daily job on GitHub does the same, so nothing should be left that is much older
    if delete_older_than(MAX_AGE_DAYS + 2):
        print(
            "Warning: there were traces that the daily job should have deleted. GitHub stops it after 60 days "
            'without activity: turn "Delete old traces" on again in the Actions tab.'
        )
    delete_older_than(MAX_AGE_DAYS)
    left = chats.find(MAX_AGE_DAYS)
    if removed := folder.remove_missing(left):
        print(f"Removed {removed} downloaded chats that are gone from Langfuse. Your notes stay.")
    return left


def ask_how_many() -> int:
    while True:
        try:
            typed = input(f"How many do you want to read? (Enter: {USUAL_COUNT}) ").strip() or str(USUAL_COUNT)
        except EOFError:  # started by another program, without a keyboard
            print(USUAL_COUNT)
            return USUAL_COUNT
        if typed.isdecimal():
            return int(typed)
        print("Please type a number.")


def start_judge(folder: Folder) -> None:
    llm = second_opinion.client()
    if llm is None:
        print("The judge doesn't read along: EVALS_OPENROUTER_API_KEY isn't set in .env.")
    elif waiting := len(second_opinion.not_read_yet(folder)):
        print(
            f"The judge reads {waiting} chat{'s' * (waiting != 1)} in the background, for about one cent each. "
            "You see what it says after your own mark."
        )
        second_opinion.start(folder, llm)


def main(arguments: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Read random chats of visitors who agreed to it")
    parser.add_argument("--days", type=int, default=7, help="how far back to look (default: 7)")
    parser.add_argument("--count", type=int, help="how many chats to download, instead of asking")
    parser.add_argument("--folder", type=Path, default=REPO_DIR.parent / "twin-live-chats", help="where they are saved")
    parser.add_argument("--port", type=int, default=8792)
    parser.add_argument("--no-judge", action="store_true", help="without the judge, which costs about one cent a chat")
    options = parser.parse_args(arguments)

    if not langfuse_api.has_keys():
        raise SystemExit("There are no Langfuse keys. They belong into .env.langfuse, see the README.")
    if options.folder.resolve().is_relative_to(REPO_DIR.resolve()):
        raise SystemExit("The repository is public: choose a folder outside the repository.")
    folder = Folder(options.folder)
    try:  # first of all, so that a page which is still open can't save notes in between
        server = ThreadingHTTPServer(("127.0.0.1", options.port), handler_for(folder))
    except OSError:
        raise SystemExit(f"Port {options.port} is in use: the page is probably still open. Close it first.") from None

    oldest = datetime.now(UTC) - timedelta(days=options.days)
    recent = {chat: traces for chat, traces in clean_up(folder).items() if max(traces.values()) >= oldest}
    new = folder.unread(recent)
    rated = chats.find_thumbs()
    disliked = {chat for chat in new if any(rated.get(trace) is False for trace in recent[chat])}
    print(
        f"{len(recent)} chat{'s' * (len(recent) != 1)} in the last {options.days} days, {len(new)} of them new, "
        f"{len(disliked)} with a thumbs down."
    )
    if new:
        # From all new chats, also those with a thumbs down: without them, the twin would look better than it is
        random = set(chats.pick(new, ask_how_many() if options.count is None else options.count))
        downloaded = chats.download([*(random | disliked)], rated)
        for chat in downloaded:
            chat["random"] = chat["session"] in random
        folder.add(sorted(downloaded, key=lambda chat: chat["session"] not in disliked))  # those first
    if not folder.load("records"):
        server.server_close()
        print("There is nothing to read.")
        return
    if not options.no_judge:
        start_judge(folder)
    show(server)


if __name__ == "__main__":
    main()
