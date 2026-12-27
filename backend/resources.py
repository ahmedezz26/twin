"""Loads what the twin knows about its owner from data/. Everything there is public."""

import json
from pathlib import Path

# Next to this file, so loading works whatever folder the server is started from
DATA_DIR = Path(__file__).parent / "data"


def _read(filename: str) -> str:
    return (DATA_DIR / filename).read_text(encoding="utf-8").strip()


facts: dict[str, str] = json.loads(_read("facts.json"))  # the names
profile = _read("profile.md")  # career, projects, courses, skills
answers = _read("answers.md")  # questions the owner answered in their own words
style = _read("style.md")  # how the owner talks
