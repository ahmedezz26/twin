"""Tools the twin can call: notify Ahmed on Telegram about new contacts and unanswered questions."""

import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, Literal

import boto3
import dns.exception
import dns.resolver
from botocore.exceptions import ClientError
from openai.types.chat import (
    ChatCompletionFunctionToolParam,
    ChatCompletionMessageToolCallUnion,
    ChatCompletionToolMessageParam,
)
from openai.types.shared_params import FunctionDefinition

from config import get_settings
from knowledge import is_pending, save_pending
from ssm_secrets import get_secret
from tracing import OFF, Step

if TYPE_CHECKING:  # type stubs are a dev dependency: never imported at runtime (not on Lambda)
    from types_boto3_s3 import S3Client

# What every tool returns to the model, e.g. {"status": "success"}
ToolResult = dict[str, str]

# Protects Ahmed's Telegram from being spammed through the twin. Contacts have their own limit: an email address must
# still arrive after several unknown questions
MAX_QUESTIONS_PER_SESSION = 3
MAX_CONTACTS_PER_SESSION = 2
NotificationKind = Literal["question", "contact"]
MAX_PER_SESSION: dict[NotificationKind, int] = {
    "question": MAX_QUESTIONS_PER_SESSION,
    "contact": MAX_CONTACTS_PER_SESSION,
}
# Visitor-supplied text is cut to this length before it is sent
MAX_FIELD_LENGTH = 500

# Format check only - it cannot tell whether the mailbox itself exists
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# Seconds allowed for the DNS lookup of an email domain
DNS_LOOKUP_SECONDS = 3

_s3_client: "S3Client | None" = None


def _s3() -> "S3Client":
    global _s3_client
    if _s3_client is None:
        _s3_client = boto3.client("s3")
    return _s3_client


def _truncate(text: str | None) -> str:
    text = (text or "").strip()
    return text if len(text) <= MAX_FIELD_LENGTH else text[:MAX_FIELD_LENGTH] + "…"


def get_telegram_chat_id() -> str | None:
    return get_secret("telegram_chat_id")


def send_telegram(text: str, reply_to_message_id: int | None = None) -> int | None:
    """Send a plain-text Telegram message to Ahmed. Returns the message id, or None on failure"""
    token = get_secret("telegram_bot_token")
    chat_id = get_telegram_chat_id()
    if not token or not chat_id:
        print("Telegram not configured: missing bot token or chat id")
        return None

    payload: dict[str, object] = {
        "chat_id": chat_id,
        "text": text,
    }  # no parse_mode, so visitor text can't inject formatting
    if reply_to_message_id:
        # Still send if the original message was deleted
        payload["reply_parameters"] = {"message_id": reply_to_message_id, "allow_sending_without_reply": True}

    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 - fixed https:// Telegram URL
            data: dict[str, Any] = json.loads(response.read())
    except urllib.error.HTTPError as e:
        # Telegram explains errors in the response body (never log the URL - it contains the token)
        try:
            data = json.loads(e.read())
        except ValueError:
            print(f"Telegram request failed: HTTP {e.code}")
            return None
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        print(f"Telegram request failed: {type(e).__name__}")
        return None

    if not data.get("ok"):
        print(f"Telegram error: {data.get('description')}")
        return None
    message_id: int = data["result"]["message_id"]
    return message_id


# Per-session notification counters, stored next to the conversation memory
def _limit_key(session_id: str, kind: NotificationKind) -> str:
    return f"limits/{session_id}.json" if kind == "question" else f"limits/{session_id}-contacts.json"


def _get_notification_count(session_id: str, kind: NotificationKind) -> int:
    settings = get_settings()
    if settings.use_s3:
        try:
            response = _s3().get_object(Bucket=settings.s3_bucket, Key=_limit_key(session_id, kind))
            count: int = json.loads(response["Body"].read())["count"]
            return count
        except ClientError as e:
            if e.response["Error"]["Code"] == "NoSuchKey":
                return 0
            raise

    path = os.path.join(settings.memory_dir, _limit_key(session_id, kind))
    if not os.path.exists(path):
        return 0
    with open(path, "r") as f:
        stored_count: int = json.load(f)["count"]
        return stored_count


def _save_notification_count(session_id: str, kind: NotificationKind, count: int) -> None:
    body = json.dumps({"count": count})
    settings = get_settings()
    if settings.use_s3:
        _s3().put_object(
            Bucket=settings.s3_bucket, Key=_limit_key(session_id, kind), Body=body, ContentType="application/json"
        )
    else:
        path = os.path.join(settings.memory_dir, _limit_key(session_id, kind))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(body)


def _limit_reached(session_id: str, kind: NotificationKind) -> bool:
    return _get_notification_count(session_id, kind) >= MAX_PER_SESSION[kind]


def _notify(session_id: str, kind: NotificationKind, text: str) -> int | None:
    """Send a notification unless this conversation already used its quota"""
    if _limit_reached(session_id, kind):
        print(f"Notification limit reached for session {session_id}")
        return None
    message_id = send_telegram(text)
    if message_id is not None:
        _save_notification_count(session_id, kind, _get_notification_count(session_id, kind) + 1)
    return message_id


def email_domain_accepts_mail(domain: str) -> bool:
    """Check that the email's domain is set up to receive email (MX record, or an address record as fallback).

    This catches invented domains, but it cannot prove that the mailbox itself exists.
    If DNS itself fails (timeout, no nameservers), the email is accepted so real leads are never lost.
    """
    try:
        answers = dns.resolver.resolve(domain, "MX", lifetime=DNS_LOOKUP_SECONDS)
        # A "null MX" record (RFC 7505) means the domain explicitly accepts no email
        return any(record.exchange.to_text() != "." for record in answers)
    except dns.resolver.NXDOMAIN:
        return False
    except dns.resolver.NoAnswer:
        # No MX record: mail servers fall back to the domain's address record
        for record_type in ("A", "AAAA"):
            try:
                dns.resolver.resolve(domain, record_type, lifetime=DNS_LOOKUP_SECONDS)
                return True
            except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN):
                continue
            except dns.exception.DNSException:
                return True
        return False
    except dns.exception.DNSException as e:
        print(f"Email domain check skipped ({type(e).__name__}) for {domain}")
        return True


# The model sends JSON, so any argument can arrive as null (None), even "required" ones
def record_user_details(
    session_id: str, email: str | None, name: str | None = "Name not provided", notes: str | None = "not provided"
) -> ToolResult:
    email = (email or "").strip()
    if not EMAIL_PATTERN.match(email) or len(email) > 254:
        return {"status": "error", "message": "That email address doesn't look valid. Ask the user to check it."}

    if not email_domain_accepts_mail(email.rsplit("@", 1)[1]):
        return {
            "status": "error",
            "message": "That email domain doesn't seem to receive email. Ask the user to double-check the address.",
        }

    if _limit_reached(session_id, "contact"):
        return {
            "status": "error",
            "message": "Limit reached: no more contact details can be saved in this conversation. Tell the user so.",
        }

    text = f"✍️ New contact from your digital twin\n\nName: {_truncate(name)}\nEmail: {email}\nNotes: {_truncate(notes)}"
    if _notify(session_id, "contact", text) is None:
        return {"status": "error", "message": "Could not record the details right now."}
    return {"status": "success"}


def record_unknown_question(session_id: str, question: str | None) -> ToolResult:
    question = _truncate(question)
    if not question:
        return {"status": "error", "message": "No question provided."}
    if is_pending(question):
        # e.g. the visitor pressed Stop and Regenerate, or somebody else asked the same
        print("Question already waiting for Ahmed's answer: not sent again")
        return {"status": "success", "sent": question}

    if _limit_reached(session_id, "question"):
        return {"status": "error", "message": "Limit reached. Do not record more questions in this conversation."}

    text = (
        "🚨 Your twin couldn't answer this question:\n\n"
        f'"{question}"\n\n'
        "Reply to this message with the answer and your twin will learn it."
    )
    message_id = _notify(session_id, "question", text)
    if message_id is None:
        return {"status": "error", "message": "Could not record the question right now."}

    save_pending(message_id, question, session_id)
    # Only the visitor's messages and the answers are saved, not the tool calls. The answer names the question, so the
    # model still sees at the next message what it has passed on
    return {"status": "success", "sent": question}


record_user_details_json: FunctionDefinition = {
    "name": "record_user_details",
    "description": "Record that a user wants to get in touch about work, after they said what it is about and gave an email address",
    "parameters": {
        "type": "object",
        "properties": {
            "email": {"type": "string", "description": "The email address of this user"},
            "name": {"type": "string", "description": "The user's name, if they provided it"},
            "notes": {
                "type": "string",
                "description": (
                    "Who the visitor is, what they want from this person, and every condition they named, such as job, "
                    "company, place, or no visa sponsorship. It has to make sense without the conversation, for example: "
                    '"Recruiter, offers a job as a test engineer in Vienna, on site, can\'t sponsor a visa."'
                ),
            },
        },
        "required": ["email"],
        "additionalProperties": False,
    },
}

record_unknown_question_json: FunctionDefinition = {
    "name": "record_unknown_question",
    "description": (
        "Send a question to the real person on Telegram, so that they can answer it for future visitors. "
        "Use it only when all of this is true: "
        "1. A recruiter could ask it in a job interview to learn about this person's own work: career, skills, "
        "experience, projects, work stories, opinions about their own field of work, "
        "or how they see themselves professionally. "
        "2. This person could answer it in public. "
        "3. The answer, or a part of it, is not in your instructions. "
        "4. You have not sent it earlier in this conversation, also not in other words. "
        "For a job ad, put all requirements that you don't know into one question. "
        "Don't use it for internal information of the employer or its customers, pay and contract (salary, notice period), "
        "general opinions or advice, private life, small talk, colleagues, general knowledge, "
        "other off-topic requests or contact details."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": (
                    "Only the part you can't answer, as one short English question to this person, "
                    'with "you" and "your", never "I" or "my". Ask only what the visitor asked and add nothing. '
                    "It has to make sense without the conversation."
                ),
            },
        },
        "required": ["question"],
        "additionalProperties": False,
    },
}

tools: list[ChatCompletionFunctionToolParam] = [
    {"type": "function", "function": record_user_details_json},
    {"type": "function", "function": record_unknown_question_json},
]

tool_map: dict[str, Callable[..., ToolResult]] = {
    "record_user_details": record_user_details,
    "record_unknown_question": record_unknown_question,
}


def handle_tool_calls(
    tool_calls: list[ChatCompletionMessageToolCallUnion], session_id: str, trace: Step = OFF
) -> list[ChatCompletionToolMessageParam]:
    """Run the tools the model asked for and return their results as tool messages"""
    results: list[ChatCompletionToolMessageParam] = []
    for tool_call in tool_calls:
        if tool_call.type != "function":
            # Only function tools are offered; a "custom" tool call has no .function and would crash the chat
            unsupported: ToolResult = {"status": "error", "message": "Only function tools are supported"}
            results.append({"role": "tool", "content": json.dumps(unsupported), "tool_call_id": tool_call.id})
            continue
        tool_name = tool_call.function.name
        print(f"Tool called: {tool_name}")
        tool = tool_map.get(tool_name)
        result: ToolResult
        with trace.step(tool_name, kind="tool", input=tool_call.function.arguments) as step:
            try:
                arguments = json.loads(tool_call.function.arguments or "{}")
                step.update(input=arguments)
                result = (
                    tool(session_id=session_id, **arguments)
                    if tool
                    else {"status": "error", "message": f"Unknown tool: {tool_name}"}
                )
            except (TypeError, ValueError) as e:
                result = {"status": "error", "message": f"Invalid arguments: {type(e).__name__}"}
            step.update(output=result, level="DEFAULT" if result["status"] == "success" else "WARNING")
        results.append({"role": "tool", "content": json.dumps(result), "tool_call_id": tool_call.id})
    return results
