# Streaming Inference Audit

**How long did a user wait for an answer?** A chat endpoint can send a role, a reasoning delta and a partial UTF-8 character before the first piece of answer text arrives. A timer that stops at the first data event can miss most of that wait.

This small Python tool replays timed reads, or sends one chat request to a model on localhost. It reports text arrival, delivery gaps and completion separately. It never assumes one network read equals one token.

## Run the example

Python 3.10+ and the standard library are enough. Run at the root.

```sh
python -m streamaudit demo
python -m unittest discover -v
```

| Time in the synthetic trace | What arrived | What the user could read |
| ---: | --- | --- |
| 2 ms | Heartbeat comment | Nothing |
| 8 ms | Role and empty content | Nothing |
| 16 ms | Reasoning delta | Nothing in the answer channel |
| 20 ms | First byte of a three-byte character | No complete text event |
| 41 ms | Rest of the event plus a second event | 雪! |
| 77 ms | Final text with a stop reason | 雪! End. |
| 80 ms | Usage | Unchanged |
| 83 ms | `[DONE]` | Unchanged |

The first data frame arrived **33 ms before the first answer text**. Two events arrived together, followed by a 36 ms gap. The fixture declares nine completion tokens and emits three text events containing seven Unicode code points. These counts describe different things. All times here are invented for the example.

## Probe a local chat server

Use a running OpenAI-compatible server with a model you are authorized to run. Replace the model value with the ID served by the local endpoint. For example, use port 8000 or your configured vLLM or SGLang port.

```sh
python -m streamaudit local --model your-local-model --port 8000 --timeout 15
```

The client sends one fixed prompt, "Count from one to five.", directly to `127.0.0.1` at `/v1/chat/completions`. It requests streaming and usage, uses no credentials, does not follow redirects and writes no trace files. The endpoint must support unauthenticated local access. The timeout applies to each blocking I/O operation.

The clock starts before the HTTP request and includes connection time. Each read gets one monotonic timestamp. Parsing and buffering can delay subsequent reads. Reported times reflect what this client observed. Measuring decode speed, renderer time or the model's first generated token requires additional instrumentation.

## Replay without a model

Each line in a local JSONL trace contains elapsed milliseconds and the hex-encoded body bytes of one read. To create a sample and reproduce the demo:

```sh
python -c "import json; from streamaudit.demo import demo; from pathlib import Path; Path('sample.jsonl').write_text(chr(10).join(json.dumps(dict(ms=t,hex=b.hex())) for t,b in demo()),encoding='utf-8')"
python -m streamaudit replay sample.jsonl
```

Use UTF-8 for the trace. Raw traces can contain private text. Hex encoding is reversible. Keep real traces out of version control.

## Audit contract

- [SSE framing](streamaudit/sse.py) handles CR, LF, CRLF, comments, multiple data lines, and one leading UTF-8 byte order mark. A blank line dispatches a frame. The clock uses the read containing the event delimiter. An event over 1 MiB of normalized framing is rejected.
- [Chat semantics](streamaudit/audit.py) require one choice, a recognized finish reason and a final `[DONE]`. An empty choices array is allowed for usage. Missing termination, invalid data and late choices fail the audit with a nonzero CLI exit.
- `first_data_ms` counts the first JSON data event. `first_text_ms` counts the first nonempty string in `delta.content`, including whitespace. Role metadata, internal reasoning and tool arguments are excluded. Tool-only responses have null text times.
- `max_text_gap_ms` is the largest gap between consecutive text events. It is null for fewer than two events. `completion_tokens` is the latest count reported by the server, or null if absent. Neither field estimates per-token latency.
- A valid terminal stream may still finish due to a length limit or content filter. Interpret `finish_reason` before counting useful completions. Streaming APIs with other schemas need separate adapters.

## Verification and scope

[Parser tests](streamaudit/test_audit.py) check every single split of the fixture plus seeded multi-split cases. [Transport tests](streamaudit/test_client.py) use a disposable HTTP server. [End-to-end tests](streamaudit/test_integration.py) exercise a chunked response through the CLI and a leading UTF-8 marker delivered in three pieces.

This is an independent diagnostic developed with AI assistance. Local tests use fixtures and a loopback service. No GPU performance or upstream contribution is claimed.

[Event stream format](https://html.spec.whatwg.org/multipage/server-sent-events.html#event-stream-interpretation) · [vLLM serving](https://docs.vllm.ai/en/latest/serving/openai_compatible_server/) · [SGLang documentation](https://docs.sglang.ai/)
