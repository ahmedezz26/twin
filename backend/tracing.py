"""Traces: records every step of an answer in Langfuse, to find out later why an answer went wrong.

One question = one trace:
  answer-question        the question, the answer, and how it ended (complete, stopped, error)
    load-conversation    what the twin remembered
    generate-answer      one call to the model: everything it read and wrote, tokens, cost, time to the first word
    <name of the tool>   what the model asked the tool to do, and the result
    save-exchange        saved or not

Only for a visitor who agreed to it, on the first screen of the page; server.py uses OFF for everyone else.
Email addresses and phone numbers are removed from every step before it is sent (redact).

Off unless both Langfuse keys are set: then a Step does nothing, and langfuse isn't even imported.
Tracing must never disturb an answer: every problem in here is caught, and only its type is logged.
"""

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from types import TracebackType
from typing import Any, Literal, Self

from openai.lib.streaming.chat import ChatCompletionStreamState
from openai.types import CompletionUsage
from openai.types.chat import ChatCompletionChunk

from config import get_settings
from resources import profile
from ssm_secrets import get_secret

# How long an unreachable Langfuse may hold up the end of an answer
SEND_TIMEOUT_SECONDS = 3

# The Langfuse client, created with the first trace. Any: its type would need the import we avoid
_client: Any = None


@contextmanager
def _safely() -> Iterator[None]:
    try:
        yield
    except Exception as e:  # noqa: BLE001 - whatever goes wrong with a trace, the visitor gets their answer
        print(f"Tracing problem: {type(e).__name__}")


EMAIL = re.compile(r"[\w.+%-]+@[\w-]+(?:\.[\w-]+)+")
# Two kinds of phone numbers. \d also finds Arabic digits
PHONE = re.compile(
    r"""
    (?P<other>                                            # looks like a phone number, but isn't one:
        \d{4}-\d\d-\d\d(?:T[\d:.]+)?                      #   2022-09-01, also with a time
      | \d{1,2}[./-]\d{1,2}[./-]\d{4}(?!\d)               #   01.09.2022
      | \b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b  #   the id of a chat
      | (?<![^\W_])(?=\d*[a-f])[0-9a-f]{12,}(?![^\W_])   #   a hash, also in the id of a model's step: rs_07651f...
      | \bgen-\d+-\w+                                    #   the id of an answer at OpenRouter
    )
    | (?<!\d)(?<!\d[.,])(?:
        \(?(?:\+[ (]?\d|[0٠۰])(?:[ \u00a0().\-–/]{0,3}\d){6,14}  # starts with + or 0: 0151/234567, +49 (0)151 ...
      | \d(?:[ \u00a0-]?\d){8,14}                                # any other long number: 151 2345 6789
    )(?!\d)
    """,
    re.VERBOSE,
)


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


# What the twin's own profile says is public, and whoever checks an answer has to see it:
# its email address, and the numbers of its patents, which look like phone numbers
PUBLIC_EMAILS = set(EMAIL.findall(profile))
PUBLIC_NUMBERS = {_digits(found[0]) for found in PHONE.finditer(profile) if not found["other"]}


def _replace_number(found: re.Match[str]) -> str:
    return found[0] if found["other"] or _digits(found[0]) in PUBLIC_NUMBERS else "[phone number]"


def redact(data: Any) -> Any:
    """The same data without email addresses and phone numbers, as far as they can be recognised"""
    if isinstance(data, dict):
        return {key: redact(value) for key, value in data.items()}
    if isinstance(data, list):
        return [redact(value) for value in data]
    if not isinstance(data, str):
        return data
    if data.startswith(("{", "[")):
        # JSON in a text, e.g. what the model wrote for a tool. Inside it, "\n" and Arabic digits can be escaped
        try:
            return json.dumps(redact(json.loads(data)), ensure_ascii=False)
        except ValueError:
            pass
    data = EMAIL.sub(lambda found: found[0] if found[0] in PUBLIC_EMAILS else "[email address]", data)
    return PHONE.sub(_replace_number, data)


def _redact_steps(*, params: Any) -> Any:
    """Langfuse calls this right before it sends. If it fails, Langfuse sends nothing"""
    from langfuse.types import MaskOtelSpansResult, OtelSpanPatch

    return MaskOtelSpansResult(
        span_patches={
            # The id of the chat stays as it is in any case: it is needed to delete the traces of a chat
            step_id: OtelSpanPatch(
                set_attributes={name: redact(value) for name, value in step.attributes.items() if name != "session.id"}
            )
            for step_id, step in params.spans.items()
        }
    )


def new_client(**options: Any) -> Any:
    """`options` are for the tests, which don't send anything"""
    from langfuse import Langfuse

    settings = get_settings()
    return Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=get_secret("langfuse_secret_key"),
        base_url=settings.langfuse_base_url,
        environment=settings.langfuse_environment,
        release=settings.langfuse_release or None,
        timeout=SEND_TIMEOUT_SECONDS,
        mask_otel_spans=_redact_steps,
        **options,
    )


def _get_client() -> Any:
    global _client
    if _client is None and get_settings().langfuse_public_key and get_secret("langfuse_secret_key"):
        _client = new_client()
    return _client


def _describe(error: BaseException) -> str:
    """The error and what caused it, e.g. "HTTPException: 504: Could not reach the AI service (APIConnectionError)" """
    cause = f" ({type(error.__cause__).__name__})" if error.__cause__ else ""
    return f"{type(error).__name__}: {error}{cause}"


class Step:
    """One step of a trace; `with` ends it, and records an error that passes through.

    Each step gets its parent explicitly. Langfuse could also find it by itself, through "the step that is
    running now", but FastAPI runs each piece of a streamed answer in a new context, where that is lost.
    """

    def __init__(self, observation: Any = None, session_id: str = "") -> None:
        self._observation = observation  # None: tracing is off
        self._session_id = session_id

    def _start(self, name: str, kind: str, details: dict[str, Any]) -> Any:
        if self._observation is None:
            return None
        with _safely():
            from langfuse import propagate_attributes

            with propagate_attributes(session_id=self._session_id, trace_name="answer-question"):
                return self._observation.start_observation(name=name, as_type=kind, **details)
        return None

    @property
    def trace_id(self) -> str | None:
        """Of the trace that this step belongs to; None if nothing is recorded"""
        trace_id: str | None = None
        if self._observation is not None:
            with _safely():
                trace_id = self._observation.trace_id
        return trace_id

    def step(self, name: str, kind: Literal["span", "tool", "agent"] = "span", **details: Any) -> "Step":
        """Start a step inside this one"""
        return Step(self._start(name, kind, details), self._session_id)

    def model_call(self, state: ChatCompletionStreamState[None], **details: Any) -> "ModelCall":
        """Start a call to the model inside this step. `state` puts the pieces of its answer together"""
        return ModelCall(self._start("generate-answer", "generation", details), self._session_id, state)

    def update(self, **details: Any) -> None:
        """Add details: input, output, metadata, level, status_message"""
        if self._observation is not None:
            with _safely():
                self._observation.update(**details)

    def failed(self, error: BaseException) -> None:
        self.update(level="ERROR", status_message=_describe(error))

    def end(self) -> None:
        if self._observation is not None:
            with _safely():
                self._observation.end()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, error: BaseException | None, traceback: TracebackType | None
    ) -> None:
        # GeneratorExit isn't an error: the visitor left while the answer was still being written
        if error is not None and not isinstance(error, GeneratorExit):
            self.failed(error)
        self.end()


class ModelCall(Step):
    """One streamed call to the model"""

    def __init__(self, observation: Any, session_id: str, state: ChatCompletionStreamState[None]) -> None:
        super().__init__(observation, session_id)
        self._state = state
        self._usage: CompletionUsage | None = None
        self._about: dict[str, Any] = {}
        self._started = False

    def saw(self, chunk: ChatCompletionChunk) -> None:
        """Look at one piece of the answer, after `state` has handled it"""
        if self._observation is None:
            return
        with _safely():
            delta = chunk.choices[0].delta if chunk.choices else None
            if not self._started and delta and (delta.content or delta.tool_calls):
                self._started = True
                self.update(completion_start_time=datetime.now(UTC))
            if chunk.usage:
                self._usage = chunk.usage
            self._about["generation_id"] = chunk.id
            if provider := (chunk.model_extra or {}).get("provider"):  # OpenRouter: who ran the model
                self._about["provider"] = provider
            self._about["answered_by_model"] = chunk.model  # the exact version, whatever name we asked for

    def end(self) -> None:
        if self._observation is not None:
            with _safely():
                self._record_answer()
            with _safely():
                self._record_usage()
        super().end()

    def _record_answer(self) -> None:
        if not self._about:
            return  # not a single piece arrived
        choice = self._state.current_completion_snapshot.choices[0]
        # OpenRouter repeats the role in every piece, and `state` joins them into "assistantassistant..."
        self.update(
            output={**choice.message.model_dump(exclude_none=True), "role": "assistant"},
            metadata={**self._about, "finish_reason": choice.finish_reason},
        )

    def _record_usage(self) -> None:
        if (usage := self._usage) is None:
            return
        cached = (usage.prompt_tokens_details and usage.prompt_tokens_details.cached_tokens) or 0
        reasoning = (usage.completion_tokens_details and usage.completion_tokens_details.reasoning_tokens) or 0
        # Langfuse adds these numbers up, so each token may be in only one of them
        self.update(
            usage_details={
                "input": usage.prompt_tokens - cached,
                "input_cached_tokens": cached,
                "output": usage.completion_tokens - reasoning,
                "output_reasoning_tokens": reasoning,
                "total": usage.total_tokens,
            }
        )
        # OpenRouter adds the exact price of the call
        if (cost := (usage.model_extra or {}).get("cost")) is not None:
            self.update(cost_details={"total": float(cost)})


# A step that records nothing, for callers without a trace
OFF = Step()


def start_answer(question: str, session_id: str, **metadata: Any) -> Step:
    """Start the trace of one question. All questions of a chat share its session_id"""
    client = None
    with _safely():
        client = _get_client()
    return Step(client, session_id).step("answer-question", "agent", input=question, metadata=metadata)


def send() -> None:
    """Send what was recorded, now: on Lambda, nothing runs anymore once the answer is finished"""
    if _client is not None:
        with _safely():
            _client.flush()
