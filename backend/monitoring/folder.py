"""The folder on the laptop with the downloaded chats and the reader's notes. It is outside the repository.

records.json      the chats
sessions.json     the number of every chat that was ever downloaded, so none is offered twice
samples.json      the chats of the last download
annotations.json  the reader's notes, written by the page
suggestions.json  optional: passages that an AI service has marked, to accept or to dismiss on the page
patterns.json     optional: the failure modes that the notes were sorted into
judgements.json   what the judge of the evals said about each chat
"""

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from langfuse_api import Json

EMPTY: dict[str, Any] = {
    "records": [],
    "sessions": {},
    "samples": {"round": 0, "ids": []},
    "annotations": {"version": 0, "notes": [], "verdicts": {}, "decisions": {}},
    "suggestions": [],
    "patterns": [],
    "judgements": {},
}


class Folder:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.mkdir(parents=True, exist_ok=True)
        path.chmod(0o700)  # nobody else on this computer

    def load(self, name: str) -> Any:
        file = self.path / f"{name}.json"
        return json.loads(file.read_text(encoding="utf-8") if file.exists() else json.dumps(EMPTY[name]))

    def save(self, name: str, content: Any) -> None:
        temporary = self.path / f".{name}.tmp"  # a crash halfway must not leave half a file
        temporary.write_text(json.dumps(content, ensure_ascii=False, indent=1), encoding="utf-8")
        temporary.replace(self.path / f"{name}.json")

    def unread(self, sessions: Iterable[str]) -> list[str]:
        """Those that were never downloaded"""
        known = self.load("sessions")
        return [session for session in sessions if session not in known]

    def add(self, chats: list[Json]) -> None:
        if not chats:
            return
        sessions = self.load("sessions")
        for chat in chats:
            chat["id"] = sessions[chat["session"]] = f"c{len(sessions) + 1:03}"
        self.save("sessions", sessions)
        self.save("records", [*self.load("records"), *chats])
        self.save("samples", {"round": self.load("samples")["round"] + 1, "ids": [chat["id"] for chat in chats]})

    def remove_missing(self, in_langfuse: Mapping[str, Mapping[str, Any]]) -> int:
        """Remove every chat that isn't complete in Langfuse anymore: too old, or deleted by its visitor.

        Quotes from it go too, and the judge's reasons, which are full of them. The reader's own words and all verdicts stay.
        """
        records = self.load("records")
        gone = {
            chat["id"]
            for chat in records
            if any(message["trace"] not in in_langfuse.get(chat["session"], {}) for message in chat["messages"])
        }
        if not gone:
            return 0
        notes = self.load("annotations")
        for note in notes["notes"]:
            if note["record_id"] in gone:
                note["text"] = ""
        notes["version"] += 1  # a page that is still open can't write the quotes back
        self.save("annotations", notes)
        self.save("suggestions", [s for s in self.load("suggestions") if s["record_id"] not in gone])
        judgements = self.load("judgements")
        for chat in gone & judgements.keys():
            judgements[chat]["critique"] = ""
        self.save("judgements", judgements)
        self.save("records", [chat for chat in records if chat["id"] not in gone])
        return len(gone)
