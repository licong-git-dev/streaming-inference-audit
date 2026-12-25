"""A deterministic sequence of reads with one split character and merged events."""

import json

from .sse import Read


def frame(delta, reason=None):
    obj = {"choices": [{"index": 0, "delta": delta, "finish_reason": reason}]}
    return ("data: " + json.dumps(obj, ensure_ascii=False) + "\r\n\r\n").encode()


def demo() -> list[Read]:
    answer = frame({"content": "雪"})
    cut = answer.index("雪".encode()) + 1
    return [
        (2, b": heartbeat\n\n"),
        (8, frame({"role": "assistant", "content": ""})),
        (16, frame({"reasoning_content": "synthetic"})),
        (20, answer[:cut]),
        (41, answer[cut:] + frame({"content": "!"})),
        (77, frame({"content": " End."}, "stop")),
        (80, b'data: {"choices": [], "usage": {"completion_tokens": 9}}\n\n'),
        (83, b"data: [DONE]\n\n"),
    ]
