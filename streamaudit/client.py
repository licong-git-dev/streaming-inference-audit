"""Collect timed bytes from one local OpenAI-compatible chat endpoint."""

import json
import math
from collections.abc import Iterator
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from time import perf_counter_ns


class ClientError(Exception):
    """The client could not obtain a complete HTTP event stream."""


def stream(
    port: int, model: str, prompt: str, timeout: float = 10.0
) -> Iterator[tuple[float, bytes]]:
    """Yield (elapsed milliseconds, body bytes) for each successful read.

    The clock starts immediately before the POST, including connect time.
    Consume the iterator promptly, as consumer work delays the next read.
    The timeout applies to each blocking socket operation, not the whole run.
    """
    if type(port) is not int or not 1 <= port <= 65535:
        raise ClientError("Port must be an integer from 1 through 65535")
    if not isinstance(model, str) or not model.strip() or not isinstance(prompt, str):
        raise ClientError("Supply a nonempty model name and a text prompt")
    if type(timeout) not in (int, float) or not 0 < timeout < math.inf:
        raise ClientError("Timeout must be finite and positive")

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
    # HTTPConnection opens a direct socket. It never reads proxy settings,
    # follows redirects, or attaches credentials from the environment.
    try:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        with closing(HTTPConnection("127.0.0.1", port, timeout=timeout)) as conn:
            start_ns = perf_counter_ns()
            conn.request("POST", "/v1/chat/completions", body=body, headers=headers)
            with conn.getresponse() as response:
                if response.status != 200:
                    raise ClientError(f"Expected HTTP 200, received {response.status}")
                if response.headers.get_content_type() != "text/event-stream":
                    raise ClientError("Expected a text/event-stream response")
                if response.getheader("Content-Encoding", "identity").lower() != "identity":
                    raise ClientError("Expected uncompressed event data")
                # A read can split a UTF-8 character or include several events.
                while data := response.read1(16 * 1024):
                    yield (perf_counter_ns() - start_ns) / 1_000_000, data
                if response.length:
                    raise ClientError("Stream ended before the declared content length")
    except TimeoutError:
        raise ClientError("Local stream timed out") from None
    except (OSError, HTTPException, ValueError, OverflowError):
        # HTTP exceptions can include raw server messages or partial bodies.
        raise ClientError("Could not read the local chat stream") from None
