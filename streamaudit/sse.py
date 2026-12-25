"""Reassemble server-sent events while preserving read completion times."""

import math
from collections.abc import Iterable, Iterator

Read = tuple[float, bytes]
MAX_EVENT_BYTES = 1_048_576


class AuditError(ValueError):
    """The response does not satisfy the audit profile."""


def events(reads: Iterable[Read]) -> Iterator[tuple[float, str]]:
    """Dispatch at the read that completes the blank line, including a bare CR."""
    line = bytearray()
    parts: list[str] = []
    size = 0
    previous = 0.0
    first = True
    after_cr = False
    for at, chunk in reads:
        if type(at) not in (float, int) or not previous <= at < math.inf:
            raise AuditError("Read times must be finite, nonnegative and ordered")
        previous = at
        if not isinstance(chunk, bytes):
            raise AuditError("Expected raw bytes")
        for b in chunk:
            if after_cr and b == 10:
                after_cr = False
                continue
            after_cr = b == 13
            size += 1
            if size > MAX_EVENT_BYTES:
                raise AuditError("Event exceeds the size limit")
            if b not in (10, 13):
                line.append(b)
                continue
            try:
                text = line.decode("utf-8-sig" if first else "utf-8")
            except UnicodeDecodeError:
                raise AuditError("Malformed UTF-8") from None
            first = False
            line.clear()
            if not text:
                if parts:
                    yield at, "\n".join(parts)
                parts.clear()
                size = 0
            else:
                field, _, value = text.partition(":")
                if field == "data":
                    parts.append(value.removeprefix(" "))
    if line or parts:
        raise AuditError("Stream ended inside an event")
