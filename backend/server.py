import hmac
import json
import traceback
import uuid
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.sse import EventSourceResponse, ServerSentEvent
from openai import APIConnectionError, APIStatusError, APITimeoutError, OpenAI
from openai.lib.streaming.chat import ChatCompletionStreamState
from openai.types.chat import ChatCompletion, ChatCompletionAssistantMessageParam, ChatCompletionMessageParam
from pydantic import BaseModel, Field

import alerts
import database
import status_messages
import thumbs
import trace_deletion
import tracing
from auth import CurrentUser, SignedInUser, Unknown, end_session, start_session
from config import get_settings
from context import PROMPT_HASH, language_note, prompt
from database import ConversationSummary, NotYourConversationError, StoredMessage
from knowledge import list_qa, save_reply
from ssm_secrets import get_secret
from tools import get_telegram_chat_id, handle_tool_calls, send_telegram, tools

app = FastAPI()

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# OpenRouter configuration
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
# Tool-calling rounds per message before the model must answer without tools
MAX_TOOL_ROUNDS = 3
# What the model may write per call, its reasoning included
MAX_ANSWER_TOKENS = 4000
# Longest visitor message accepted: fits a pasted job description (~3-6k characters), blocks abuse
MAX_MESSAGE_LENGTH = 8000

# Created on first use and reused while the Lambda container stays warm
_llm_client: OpenAI | None = None


# Request/Response models
class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)
    # Only ever a UUID, chosen by the page or else by the server: anything else (e.g. "../x") never reaches a file path
    session_id: UUID | None = None


class StreamRequest(ChatRequest):
    # The visitor pressed Stop on the answer to this question: it must not stay in the conversation
    stopped_question: str | None = Field(default=None, max_length=MAX_MESSAGE_LENGTH)
    # The visitor ticked the box on the first screen. Missing, e.g. from a page that is still open from before: no
    allow_reading: bool = False


class ChatResponse(BaseModel):
    response: str
    session_id: str


class Thumb(BaseModel):
    ticket: str = Field(max_length=1000)  # came with the answer
    up: bool


class SignInRequest(BaseModel):
    id_token: str = Field(max_length=10_000)  # the sign-in provider's token


class Session(BaseModel):
    token: str
    expires_at: datetime


def conversation_not_found() -> HTTPException:
    """The same answer whether it doesn't exist or belongs to someone else, so nobody learns which ids exist"""
    return HTTPException(status_code=404, detail="Conversation not found")


# Conversations live in PostgreSQL. Without a database (local development only) each one is a file in memory/
def _conversation_file(session_id: str) -> Path:
    return get_settings().memory_dir / f"{session_id}.json"


def load_conversation(
    session_id: str, user_id: str | None = None, step: tracing.Step = tracing.OFF
) -> list[StoredMessage]:
    """What was said before in this conversation.

    When the database is down this is empty: the twin still answers, but without knowing it.
    """
    if get_settings().uses_database:
        try:
            return database.load_conversation(session_id, user_id)
        except NotYourConversationError as e:
            raise conversation_not_found() from e
        except psycopg.OperationalError as e:
            database.report_problem("Conversation not loaded", e)
            step.failed(e)
            return []
    file = _conversation_file(session_id)
    return cast(list[StoredMessage], json.loads(file.read_text())) if file.exists() else []


def get_llm_client() -> OpenAI:
    """Create the OpenRouter client on first use and reuse it afterwards"""
    global _llm_client
    if _llm_client is None:
        api_key = get_secret("openrouter_api_key")
        if not api_key:
            print("OpenRouter API key not configured: set OPENROUTER_API_KEY or OPENROUTER_API_KEY_PARAM")
            raise HTTPException(status_code=500, detail="AI service not configured")
        _llm_client = OpenAI(
            base_url=OPENROUTER_BASE_URL,
            api_key=api_key,
            timeout=25,  # API Gateway gives up after ~30 seconds
            max_retries=1,
        )
    return _llm_client


@contextmanager
def openrouter_errors() -> Iterator[None]:
    """Map errors from an OpenRouter call to HTTP errors whose text is safe to show a visitor"""
    try:
        yield
    except APITimeoutError as e:
        print(f"OpenRouter timeout: {e}")
        raise HTTPException(status_code=504, detail="The AI took too long to respond, please try again") from e
    except APIConnectionError as e:
        print(f"OpenRouter connection error: {e}")
        raise HTTPException(status_code=504, detail="Could not reach the AI service, please try again") from e
    except APIStatusError as e:
        print(f"OpenRouter error {e.status_code}: {e}")
        if e.status_code == 401:
            raise HTTPException(status_code=500, detail="AI service authentication failed") from e
        if e.status_code == 402:
            raise HTTPException(status_code=503, detail="AI credits exhausted or key limit reached") from e
        if e.status_code == 429:
            raise HTTPException(status_code=429, detail="Too many requests, please try again shortly") from e
        raise HTTPException(status_code=502, detail="AI service error") from e


def complete(
    messages: list[ChatCompletionMessageParam], tool_choice: Literal["auto", "none"] = "auto"
) -> ChatCompletion:
    """One OpenRouter call that waits for the whole answer"""
    settings = get_settings()
    with openrouter_errors():
        # GPT-6.1 Terra is a reasoning model: it doesn't accept temperature/top_p
        return get_llm_client().chat.completions.create(
            model=settings.openrouter_model,
            messages=messages,
            tools=tools,
            tool_choice=tool_choice,
            max_tokens=MAX_ANSWER_TOKENS,
            extra_body={"reasoning": {"effort": settings.openrouter_reasoning_effort}},
        )


def build_messages(conversation: list[StoredMessage], user_message: str) -> list[ChatCompletionMessageParam]:
    """What the model reads: the system prompt, the conversation so far, and the new question"""
    # System prompt first
    messages: list[ChatCompletionMessageParam] = [{"role": "system", "content": prompt()}]

    # Add conversation history (limit to last 25 exchanges)
    for msg in conversation[-50:]:
        if msg["role"] == "user":
            messages.append({"role": "user", "content": msg["content"]})
        else:
            messages.append({"role": "assistant", "content": msg["content"]})

    # Add current user message
    messages.append({"role": "user", "content": user_message})

    # What changes from message to message comes last, so the provider can reuse (cache) everything before it
    questions = [msg["content"] for msg in conversation if msg["role"] == "user"]
    messages.append({"role": "system", "content": language_note([*questions, user_message])})
    return messages


def call_llm(conversation: list[StoredMessage], user_message: str, session_id: str) -> str:
    """Call the LLM through OpenRouter with conversation history, running any tools it asks for"""
    messages = build_messages(conversation, user_message)
    response = complete(messages)
    rounds = 0
    # tool_calls is a local variable so mypy knows it is not None inside the loop
    while response.choices[0].finish_reason == "tool_calls" and (tool_calls := response.choices[0].message.tool_calls):
        rounds += 1
        assistant_message = response.choices[0].message
        # The SDK's response object, turned back into the dict shape the next request expects
        messages.append(cast(ChatCompletionAssistantMessageParam, assistant_message.model_dump(exclude_none=True)))
        messages.extend(handle_tool_calls(tool_calls, session_id))
        # After MAX_TOOL_ROUNDS the model has to answer without calling more tools
        response = complete(messages, tool_choice="none" if rounds >= MAX_TOOL_ROUNDS else "auto")

    content = response.choices[0].message.content
    if not content:
        # e.g. the whole token budget was spent on reasoning
        print(f"OpenRouter returned an empty response: finish_reason={response.choices[0].finish_reason}")
        raise HTTPException(status_code=502, detail="The AI returned an empty response, please try again")
    return content


def save_exchange(
    session_id: str,
    conversation: list[StoredMessage],
    question: str,
    answer: str,
    stopped_question: str | None = None,
    user_id: str | None = None,
    step: tracing.Step = tracing.OFF,
) -> None:
    """Add one question and its answer to the conversation, and save it"""
    if get_settings().uses_database:
        try:
            database.save_exchange(session_id, question, answer, stopped_question, user_id)
        except psycopg.OperationalError as e:
            # The visitor already has the answer: losing it from the history is better than an error message
            database.report_problem("Answer not saved", e)
            step.failed(e)
            alerts.database_down()
        return
    # A file holds the whole conversation, already without the stopped exchange, and is written again each time
    conversation.append({"role": "user", "content": question, "timestamp": datetime.now(UTC).isoformat()})
    conversation.append({"role": "assistant", "content": answer, "timestamp": datetime.now(UTC).isoformat()})
    file = _conversation_file(session_id)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(conversation, indent=2))


def stream_llm(
    conversation: list[StoredMessage], user_message: str, session_id: str, trace: tracing.Step = tracing.OFF
) -> Iterator[ServerSentEvent]:
    """Like call_llm, but yields the answer as `token` events while the model is still writing it"""
    settings = get_settings()
    messages = build_messages(conversation, user_message)

    for round_number in range(MAX_TOOL_ROUNDS + 1):
        # A tool request arrives in fragments, like the text: `state` puts them back together
        state = ChatCompletionStreamState()
        # After MAX_TOOL_ROUNDS the model has to answer without calling more tools
        tool_choice: Literal["auto", "none"] = "none" if round_number == MAX_TOOL_ROUNDS else "auto"
        with (
            trace.model_call(
                state,
                input={"messages": messages, "tools": tools},
                model=settings.openrouter_model,
                model_parameters={
                    "reasoning_effort": settings.openrouter_reasoning_effort,
                    "tool_choice": tool_choice,
                    "max_tokens": MAX_ANSWER_TOKENS,
                },
            ) as call,
            openrouter_errors(),
            get_llm_client().chat.completions.create(
                model=settings.openrouter_model,
                messages=messages,
                tools=tools,
                tool_choice=tool_choice,
                max_tokens=MAX_ANSWER_TOKENS,
                extra_body={"reasoning": {"effort": settings.openrouter_reasoning_effort}},
                stream=True,
            ) as stream,
        ):
            for chunk in stream:
                state.handle_chunk(chunk)
                call.saw(chunk)
                if chunk.choices and (text := chunk.choices[0].delta.content):
                    yield ServerSentEvent(event="token", data={"text": text})

        choice = state.current_completion_snapshot.choices[0]
        if choice.finish_reason != "tool_calls" or not (tool_calls := choice.message.tool_calls):
            return
        yield ServerSentEvent(event="status", data={"texts": status_messages.for_tool(tool_calls[0].function.name)})
        # OpenRouter repeats the role in every piece, and `state` joins them into "assistantassistant..."
        request = {**choice.message.model_dump(exclude_none=True), "role": "assistant"}
        messages.append(cast(ChatCompletionAssistantMessageParam, request))
        messages.extend(handle_tool_calls(list(tool_calls), session_id, trace))


def without_stopped(conversation: list[StoredMessage], stopped_question: str | None) -> list[StoredMessage]:
    """The conversation without the exchange the visitor stopped, if it was saved.

    Usually it wasn't, but the server can finish an answer before the visitor has seen all of it.
    """
    if stopped_question and len(conversation) >= 2 and conversation[-2]["content"] == stopped_question:
        return conversation[:-2]
    return conversation


def stream_answer(
    question: str,
    session_id: str,
    stopped_question: str | None = None,
    user_id: str | Literal[Unknown.USER] | None = None,
    allow_reading: bool = False,
) -> Generator[ServerSentEvent]:
    """Everything the visitor receives for one question: status, token..., then done (or error).

    When we can't find out who is asking (Unknown.USER), they get an answer, but nothing is loaded or saved:
    it could end up in the wrong place.

    The 200 status is sent before the first event, so an error can only be reported as an event.
    """
    trace = tracing.OFF
    answer = ""
    result = "stopped"  # what it stays when the visitor leaves before the end
    problem: Exception | None = None  # Ahmed hears about it at the end, so the visitor doesn't wait for Telegram
    try:
        yield ServerSentEvent(event="status", data={"texts": status_messages.thinking()})
        # After the first event: right after a cold start, loading langfuse takes about a second
        if allow_reading:
            trace = tracing.start_answer(
                question,
                session_id,
                signed_in="unknown" if user_id is Unknown.USER else user_id is not None,  # never who it is
                stopped_question=stopped_question,
                allow_reading=True,  # the text that the visitor agreed to is the one of this release
            )
        saved: list[StoredMessage] = []
        if user_id is not Unknown.USER:
            with trace.step("load-conversation") as step:
                saved = load_conversation(session_id, user_id, step)
                step.update(output=saved)
        conversation = without_stopped(saved, stopped_question)
        trace.update(
            metadata={
                "earlier_messages": len(conversation),
                "system_prompt_hash": PROMPT_HASH,  # the full text is in every generate-answer step
                "learned_answers": len(list_qa()),  # part of the prompt, but not of its hash
            }
        )

        for event in stream_llm(conversation, question, session_id, trace):
            if event.event == "token":
                answer += event.data["text"]
            yield event
        if not answer:
            # e.g. the whole token budget was spent on reasoning
            print("OpenRouter streamed an empty response")
            raise HTTPException(status_code=502, detail="The AI returned an empty response, please try again")

        # Only a complete answer is saved: an error or a visitor leaving never gets this far
        if user_id is not Unknown.USER:
            with trace.step("save-exchange") as step:
                save_exchange(session_id, conversation, question, answer, stopped_question, user_id, step)
        else:
            alerts.database_down()  # the only reason why we don't know who is asking
        result = "complete"
        ticket = thumbs.ticket(trace.trace_id) if trace.trace_id else None  # only a recorded answer can be rated
        yield ServerSentEvent(event="done", data={"session_id": session_id, "rating_ticket": ticket})

    except HTTPException as e:
        result = "error"
        trace.failed(e)
        if e.status_code != 404:  # somebody else's conversation: nothing is broken
            problem = e
        yield ServerSentEvent(event="error", data={"message": e.detail})
    except Exception as e:  # noqa: BLE001 - after the 200, an event is the only way left to report any error
        result = "error"
        trace.failed(e)
        # Full details go to the logs (CloudWatch); the visitor only gets a generic message
        print("Error while streaming an answer:")
        traceback.print_exc()
        problem = e
        yield ServerSentEvent(event="error", data={"message": "Something went wrong, please try again"})
    finally:
        trace.update(output=answer, metadata={"result": result})
        trace.end()
        tracing.send()
        if problem:
            alerts.no_answer(problem)


@app.get("/")
async def root() -> dict[str, object]:
    settings = get_settings()
    return {
        "message": "AI Digital Twin API (Powered by OpenRouter)",
        "memory_enabled": True,
        "storage": "PostgreSQL" if settings.uses_database else "local",
        "ai_model": settings.openrouter_model,
    }


@app.get("/health")
async def health_check() -> dict[str, object]:
    settings = get_settings()
    return {"status": "healthy", "ai_model": settings.openrouter_model}


@app.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest) -> ChatResponse:
    try:
        # Generate session ID if not provided
        session_id = str(request.session_id or uuid.uuid4())

        # Load conversation history
        conversation = load_conversation(session_id)

        # Call the LLM for response
        assistant_response = call_llm(conversation, request.message, session_id)

        save_exchange(session_id, conversation, request.message, assistant_response)

        return ChatResponse(response=assistant_response, session_id=session_id)

    except HTTPException:
        raise
    except Exception as e:
        # Full details go to the logs (CloudWatch); the visitor only gets a generic message
        print("Error in chat endpoint:")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Something went wrong, please try again") from e


# A normal `def`: FastAPI runs it in a separate thread, so waiting for the model doesn't block other visitors
@app.post("/chat/stream", response_class=EventSourceResponse)
def chat_stream(request: StreamRequest, user_id: CurrentUser) -> Iterator[ServerSentEvent]:
    """Same as /chat, but the answer arrives piece by piece as Server-Sent Events"""
    session_id = str(request.session_id or uuid.uuid4())
    yield from stream_answer(request.message, session_id, request.stopped_question, user_id, request.allow_reading)


@app.post("/feedback", status_code=204)
def rate_answer(thumb: Thumb) -> None:
    """A thumb up or down. Open to everyone, like the chat: the ticket says which answer it is for"""
    try:
        thumbs.save(thumb.ticket, thumb.up)
    except thumbs.BadTicketError as e:
        raise HTTPException(status_code=400, detail="This answer can't be rated anymore") from e
    except OSError as e:  # everything that urllib reports
        print(f"Thumb not saved: {type(e).__name__}")
        raise HTTPException(status_code=502, detail="Could not save it, please try again") from e


@app.post("/telegram-webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(default=None),
) -> dict[str, bool]:
    """Ahmed replies on Telegram to an unanswered question -> the twin learns the answer"""
    # Telegram sends back the secret we registered with setWebhook - reject everyone else
    expected_secret = get_secret("telegram_webhook_secret")
    if not expected_secret or not hmac.compare_digest(
        (x_telegram_bot_api_secret_token or "").encode(), expected_secret.encode()
    ):
        print("Telegram webhook rejected: missing or wrong secret token")
        raise HTTPException(status_code=403, detail="Forbidden")

    # From here on always return 200, otherwise Telegram keeps retrying the same update
    try:
        update = await request.json()
        message = update.get("message") or {}

        # Only Ahmed's own chat can teach the twin
        if str(message.get("chat", {}).get("id")) != str(get_telegram_chat_id()):
            print("Telegram webhook: message from another chat ignored")
            return {"ok": True}

        reply_to = message.get("reply_to_message") or {}
        answer = (message.get("text") or "").strip()
        if not reply_to.get("message_id") or not answer:
            print("Telegram webhook: not a text reply, ignored")
            return {"ok": True}

        question = save_reply(reply_to["message_id"], answer)
        if question is None:
            send_telegram(
                "⚠️ I couldn't match this to a pending question. Reply directly to a 🚨 message from the last 30 days.",
                reply_to_message_id=message.get("message_id"),
            )
            return {"ok": True}

        send_telegram("✅ Saved. Your twin now knows this.", reply_to_message_id=message.get("message_id"))
        print(f"Telegram webhook: saved answer for: {question[:60]}")
    except psycopg.OperationalError as e:
        database.report_problem("Reply on Telegram not saved", e)
        send_telegram(
            "⚠️ I couldn't save your answer. Please reply to the question again in a few minutes.",
            reply_to_message_id=message.get("message_id"),
        )
    except Exception:  # noqa: BLE001 - webhook must always answer 200, or Telegram retries the update
        print("Error handling Telegram webhook:")
        traceback.print_exc()

    return {"ok": True}


# Signing in and out (see auth.py)
@app.post("/session", status_code=201)
def sign_in(request: SignInRequest) -> Session:
    """Exchange the sign-in provider's token for our own"""
    token, expires_at = start_session(request.id_token)
    return Session(token=token, expires_at=expires_at)


@app.delete("/session", status_code=204, dependencies=[Depends(end_session)])
def sign_out() -> None:
    """End the session whose token was sent"""


# The sidebar. Every query is limited to the user who asks, so an id from someone else's conversation is useless
@app.get("/conversations")
def list_conversations(user_id: SignedInUser) -> list[ConversationSummary]:
    """My conversations, newest first"""
    return database.list_conversations(user_id)


@app.get("/conversations/{conversation_id}")
def open_conversation(conversation_id: UUID, user_id: SignedInUser) -> dict[str, list[StoredMessage]]:
    """The messages of one of my conversations"""
    messages = database.open_conversation(str(conversation_id), user_id)
    if messages is None:
        raise conversation_not_found()
    return {"messages": messages}


@app.post("/conversations/{conversation_id}/claim", status_code=204)
def claim_conversation(conversation_id: UUID, user_id: SignedInUser) -> None:
    """Keep a conversation that I started before signing in"""
    if not database.claim_conversation(str(conversation_id), user_id):
        raise conversation_not_found()


@app.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: UUID, user_id: SignedInUser) -> None:
    """Delete one of my conversations for good"""
    if not database.delete_conversation(str(conversation_id), user_id):
        raise conversation_not_found()
    # Only now: the line above has checked that the conversation belongs to whoever asks
    trace_deletion.delete_chat(str(conversation_id))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)  # noqa: S104 - local dev only; Lambda never runs this block
