"""The short, playful lines a visitor sees while the twin is working on an answer.

They are only decoration: never put facts about Ahmed here, the evals don't check them.
"""

import random

THINKING = [
    # From the ADAS world
    "Warming up the radar...",
    "Checking my blind spots...",
    "Merging into the answer lane...",
    "Setting cruise control to 'thoughtful'...",
    "Keeping a safe distance from wrong answers...",
    # From the AI engineering world
    "Paying attention. It's all I need...",
    "Trying very hard not to hallucinate...",
    "Descending the gradient to a good answer...",
    "Counting my tokens before I speak...",
    "Negotiating with my neurons...",
]

# Shown while a tool runs, keyed by the tool's name in tools.py
TOOLS = {
    "record_unknown_question": [
        "Even I don't know that one. Paging the real Ezz...",
        "Calling the human for backup...",
        "Requesting driver takeover from the real Ezz...",
    ],
    "record_user_details": [
        "Writing that down before I forget...",
        "Looking for a pen that works...",
        "Adding you to the good contacts...",
    ],
}


def thinking() -> list[str]:
    """All the thinking lines in a random order: the page shows the first, then moves on if the wait is long"""
    return random.sample(THINKING, k=len(THINKING))


def for_tool(tool_name: str) -> list[str]:
    lines = TOOLS.get(tool_name, THINKING)
    return random.sample(lines, k=len(lines))
