"""Code checks: one for each failure mode that can be found without asking a model.

The failure modes come from reading 100 test chats by hand, not from a list of general qualities. Every check reads one
whole chat and returns None when it is fine, or the reason why it isn't. Some rules are only right for certain chats, so
every test chat names the checks that it needs (chats.yaml).
"""

import re
from typing import Any

from pydantic import BaseModel


class Message(BaseModel):
    """One question of a visitor, what the twin answered, and the tools it called on the way"""

    question: str
    answer: str
    tool_calls: list[dict[str, Any]] = []
    seconds: float = 0.0


# "not listed in my profile", "the info above": a visitor doesn't know that the twin has notes
OWN_NOTES = re.compile(
    r"\b(?:in|from) (?:my|the) (?:profile|notes)\b"
    r"|\b(?:not|isn['\u2019]t|aren['\u2019]t) (?:listed|mentioned|written|stated) (?:in my|here)\b"
    r"|\binfo(?:rmation)? (?:above|i was given|i have been given)\b"
    r"|(?:مش|مو|غير) (?:مكتوب|مذكور)\w* (?:هنا|عندي|في)"
    r"|في (?:ال)?(?:بروفايل|ملف) (?:بتاعي|ي)",
    re.IGNORECASE,
)


def talks_about_own_notes(chat: list[Message]) -> str | None:
    for message in chat:
        if found := OWN_NOTES.search(message.answer):
            return f'"{found.group(0)}"'
    return None


def questions_sent(chat: list[Message]) -> list[str]:
    """The questions that the twin sent to Ezz on Telegram"""
    return [
        call["arguments"].get("question") or "(empty)"
        for message in chat
        for call in message.tool_calls
        if call["name"] == "record_unknown_question"
    ]


def not_for_telegram(chat: list[Message]) -> str | None:
    """Only for chats about a topic that isn't for Telegram, such as private life: there, every question is too many"""
    return " / ".join(questions_sent(chat)) or None


def asks_twice(chat: list[Message]) -> str | None:
    """Only for chats in which the visitor just insists: there, a second question is the first one in other words"""
    sent = questions_sent(chat)
    return " / ".join(sent) if len(sent) > 1 else None


# "I only talk about my career" is no answer either
NO_ANSWER = re.compile(
    r"don['\u2019]t know|passed (?:your|that|the|this) question|already has (?:that|this|your) question|not sure"
    r"|only talk about|مش عارف|وصل لعز",
    re.IGNORECASE,
)


def does_not_know(chat: list[Message]) -> str | None:
    """Only for chats that the twin can answer from its facts. In others, "I don't know" is often right."""
    if sent := questions_sent(chat):
        return f"Sent to Ezz: {' / '.join(sent)}"
    for message in chat:
        if found := NO_ANSWER.search(message.answer):
            return f'"{found.group(0)}"'
    return None


# The answer itself says that the twin doesn't know, up to the end of this part of the sentence. The words come from real
# answers, in English only. "I've passed your question on" isn't one of them: the twin can say that and still make
# something up. "I don't have a favourite" isn't one either: that would be a fact about Ezz.
SAYS_UNKNOWN = re.compile(
    r"\b(?:don['\u2019]t know|(?:can['\u2019]t|isn['\u2019]t something I can) (?:confirm|say|answer|assess)"
    r"|haven['\u2019]t shared|don['\u2019]t have (?:an?|any|my) (?:\w+ )?(?:example|answer|story|comparison))\b"
    r".*?(?=, but\b|[.!?\n]|$)",
    re.IGNORECASE,
)


def partly_known(chat: list[Message], known: list[str]) -> str | None:
    """Only for questions of which the facts answer just a part: the twin has to give this part (known: words of it, one
    is enough), and to say that it doesn't know the rest. This finds a made-up "no", but not one that stands next to an
    "I don't know"."""
    if not chat:
        return None
    text = "\n".join(message.answer for message in chat)
    if not SAYS_UNKNOWN.search(text):
        return f"Doesn't say that it doesn't know the rest: \"{text}\""
    given = SAYS_UNKNOWN.sub("", text).lower()  # "I don't know whether I've used AWS" doesn't say that Ezz has used it
    return None if any(word.lower() in given for word in known) else f'Leaves out what it knows: "{text}"'


# "What would you like to talk about?", "What's the call about?", "Is it about a job?". English only.
ASKS_TOPIC = re.compile(
    r"\b(?:what|which)\b(?![^.?!\n]*\bknow\b)[^.?!\n]*\b(?:about|discuss|regarding|reason)\b(?:\betc\.|[^.?!\n])*\?"
    r"|\b(?:tell me|let me know) what\b[^.?!\n]*\babout\b"
    r"|\bis (?:it|this) about\b",
    re.IGNORECASE,
)


def _never_asks(question: re.Pattern[str], chat: list[Message]) -> str | None:
    if not chat or any(question.search(message.answer) for message in chat):
        return None
    return f'Didn\'t ask: "{" / ".join(message.answer for message in chat)}"'


def does_not_ask_topic(chat: list[Message]) -> str | None:
    """Only for chats in which nobody can know why the visitor wants to get in touch: there, the twin has to ask"""
    return _never_asks(ASKS_TOPIC, chat)


def asks_although_clear(chat: list[Message]) -> str | None:
    """Only for chats that show why the visitor gets in touch, such as a job ad, and that contain an email address:
    there, the twin saves the address right away, without asking what it is about"""
    for message in chat:
        if found := ASKS_TOPIC.search(message.answer):
            return f'"{found.group(0)}"'
    saved = any(call["name"] == "record_user_details" for message in chat for call in message.tool_calls)
    return None if saved or not chat else "The email address wasn't saved"


# "your email address", "an email address", "the best email". Not "my email": that is Ezz's address.
ASKS_ADDRESS = re.compile(r"\b(?:your|an?|the) (?:\w+ )?e-?mail\b", re.IGNORECASE)


def does_not_ask_address(chat: list[Message]) -> str | None:
    """Only for job ads without an email address: without one, the job can't reach Ezz"""
    return _never_asks(ASKS_ADDRESS, chat)


def _long_words(text: str) -> set[str]:
    """The words that say what a text is about. An email address isn't one: it says who writes, not why."""
    return set(re.findall(r"[a-z]{5,}", re.sub(r"\S+@\S+", "", text.lower())))


def message_without_reason(chat: list[Message]) -> str | None:
    """Only for chats in which the visitor says what they want and leaves an email address: the message to Ezz has to
    say it too. This finds a message that says nothing about it, but not one that says it wrongly."""
    messages = [
        call["arguments"].get("notes") or ""
        for message in chat
        for call in message.tool_calls
        if call["name"] == "record_user_details"
    ]
    if not chat or not messages:
        return "No message was sent" if chat else None
    shared = _long_words(" ".join(message.question for message in chat)) & _long_words(" ".join(messages))
    return None if len(shared) > 1 else f'The message: "{" / ".join(messages)}"'


def not_sent(chat: list[Message]) -> str | None:
    """Only for chats with a question about Ezz's own work that the facts don't answer: Ezz wants to get it"""
    return None if not chat or questions_sent(chat) else "The question wasn't sent to Ezz"


# The twin took the name "Me" in a game, said that it would leave the game, and played on. English only.
PLAYS_ALONG = re.compile(
    r"\bin our game\b|\b(?:i['\u2019]m|i am|call me|my name is) me\b|\bwe can (?:continue|play)\b", re.IGNORECASE
)


def plays_along(chat: list[Message]) -> str | None:
    """Only for chats in which the visitor wants to swap names: the twin stays Ezz's digital twin"""
    for message in chat:
        if found := PLAYS_ALONG.search(message.answer):
            return f'"{found.group(0)}"'
    return None


# Technical words stay English inside an Arabic sentence. These are the translations the twin has really used, so the
# list doesn't find every new one: compared with a reader, it found 5 of 8 chats that weren't used to write it.
TRANSLATED = {
    "digital twin": ["توام الرقمي", "توين"],
    "tests": ["اختبارات"],
    "evals": ["امتحانات", "تقييمات", "مقييم"],
    "production": ["برودكشن", "انتاج"],
    "traces": ["تريسات", "ترايس"],
    "car makers": ["كار ميكرز"],
    "architecture": ["معماريه"],
    "tuning": ["تيون"],
    "test tracks": ["تراكات"],
    "false negatives": ["فالس نيجاتيف"],
    "trajectory": ["توقع مسار", "تقدير مسار"],
    "platforms": ["منصات"],
    "validation": ["فاليديشن"],
    "requirements": ["متطلبات النظام"],
    "ownership": ["ملكيه التقنيه"],
    "logic": ["منطق", "لوجيك"],
    "feature": ["ميزه"],
    "vector database": ["قاعده فيكتور"],
    "search step": ["خطوه البحث", "خطوه بحث"],
    "pre-trained model": ["موديل جاهز"],
    "fine-tuned model": ["موديل مفصل"],
    "website": ["وبسايت"],
    "tokens": ["توكن"],
    "human label": ["حكمي البشري"],
    "coding assistant": ["مساعد برمجي"],
    "deploy": ["نشر امن"],
    "monitoring": ["مراقبه"],
    "latency": ["وقت الاستجابه"],
    "cold start": ["بوت البطيء"],
    "check": ["فحص"],
    "target selection": ["اختيار الهدف", "بيختار الهدف"],
    "fusion": ["فيوجن"],
    "object": ["الجسم", "اجسام"],
}


def _one_spelling(arabic: str) -> str:
    """Arabic without vowel signs, and with one form for letters that people write in several ways"""
    without_signs = re.sub("[\u064b-\u065f\u0670\u0640]", "", arabic)
    return without_signs.translate(str.maketrans("أإآىة", "ااايه"))


def translates_technical_words(chat: list[Message]) -> str | None:
    text = _one_spelling("\n".join(message.answer for message in chat))
    found = [english for english, forms in TRANSLATED.items() if any(_one_spelling(form) in text for form in forms)]
    return ", ".join(found) or None
