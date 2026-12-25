"""Distinguish first protocol event, answer text and terminal completion."""

import json
from collections.abc import Iterable
from dataclasses import dataclass

from .sse import AuditError, Read, events


@dataclass(frozen=True)
class Report:
    first_data_ms: float
    first_text_ms: float | None
    last_text_ms: float | None
    finish_ms: float
    done_ms: float
    text_events: int
    text_chars: int
    max_text_gap_ms: float | None
    completion_tokens: int | None
    finish_reason: str


def audit(reads: Iterable[Read]) -> Report:
    """Validate a complete, single-choice chat stream without retaining its text."""
    first = first_text = last_text = finish = done = None
    tokens = max_gap = reason = None
    count = chars = 0

    for at, payload in events(reads):
        if done is not None:
            raise AuditError("Data after [DONE]")
        if payload.strip() == "[DONE]":
            done = at
            continue
        if first is None:
            first = at
        try:
            event = json.loads(payload)
        except (ValueError, RecursionError):
            raise AuditError("Malformed JSON") from None
        if not isinstance(event, dict) or "error" in event:
            raise AuditError("Invalid response or server error")
        usage = event.get("usage")
        if usage is not None:
            if not isinstance(usage, dict):
                raise AuditError("Invalid usage")
            latest = usage.get("completion_tokens")
            if latest is not None:
                if type(latest) is not int or latest < 0:
                    raise AuditError("Invalid completion token count")
                tokens = latest

        choices = event.get("choices")
        if choices == [] and usage is not None:
            continue
        if not isinstance(choices, list) or len(choices) != 1:
            raise AuditError("Expected one choice or an empty usage frame")
        choice = choices[0]
        if not isinstance(choice, dict) or choice.get("index", 0) != 0:
            raise AuditError("Unexpected choice")
        if finish is not None:
            raise AuditError("Choice after finish")
        delta = choice.get("delta")
        if not isinstance(delta, dict):
            raise AuditError("Expected a chat delta")
        content = delta.get("content")
        if content is not None and not isinstance(content, str):
            raise AuditError("Expected text or null")
        if content:
            if first_text is None:
                first_text = at
            if last_text is not None:
                max_gap = max(max_gap or 0.0, at - last_text)
            last_text = at
            count += 1
            chars += len(content)
        label = choice.get("finish_reason")
        if label is not None:
            if label not in ("stop", "length", "tool_calls", "function_call", "content_filter"):
                raise AuditError("Unsupported finish reason")
            reason = label
            finish = at

    if done is None or finish is None or first is None or reason is None:
        raise AuditError("Incomplete stream requires a finish reason and [DONE]")
    return Report(first, first_text, last_text, finish, done, count, chars, max_gap,
                  tokens, reason)
