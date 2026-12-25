"""Exercise the transport against a disposable HTTP service on loopback."""

import json
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

from .client import ClientError, stream


@contextmanager
def local_server(reply):
    requests = []
    stop = Event()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            requests.append((self.path, self.headers, json.loads(raw)))
            self.close_connection = True
            reply(self, stop)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            yield server.server_port, requests
        finally:
            stop.set()
            server.shutdown()
            thread.join()


class LocalStreamTests(unittest.TestCase):
    def test_stream_keeps_split_utf8_and_timestamps(self):
        parts = (b'data: {"content":"\xe2', b'\x98\x83"}\n\n', b"data: [DONE]\n\n")

        def reply(handler, stop):
            handler.send_response(200)
            handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
            handler.send_header("Transfer-Encoding", "chunked")
            handler.end_headers()
            for part in parts:
                handler.wfile.write(b"%X\r\n" % len(part) + part + b"\r\n")
            handler.wfile.write(b"0\r\n\r\n")

        with local_server(reply) as (port, requests):
            samples = list(stream(port, "demo", "hello \u2603"))
        self.assertEqual(len(requests), 1)
        path, headers, payload = requests[0]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(headers["Host"], f"127.0.0.1:{port}")
        self.assertEqual(headers["Accept"], "text/event-stream")
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertNotIn("Authorization", headers)
        self.assertEqual(payload["model"], "demo")
        self.assertEqual(payload["messages"], [{"role": "user", "content": "hello \u2603"}])
        self.assertIs(payload["stream"], True)
        self.assertIs(payload["stream_options"]["include_usage"], True)
        stamps, chunks = zip(*samples)
        self.assertGreaterEqual(stamps[0], 0)
        self.assertEqual(list(stamps), sorted(stamps))
        self.assertGreaterEqual(len(chunks), len(parts))
        self.assertEqual(b"".join(chunks), b"".join(parts))

    def test_rejects_redirect_error_and_wrong_mime_without_echoing_text(self):
        for status in (307, 503, 200):
            with self.subTest(status=status):
                def reply(handler, stop):
                    # Flush headers and body in one write. The client can close
                    # the connection as soon as it sees the invalid headers.
                    handler.wfile.write(
                        b"HTTP/1.1 %d server detail\r\nLocation: /elsewhere\r\n"
                        b"Content-Type: text/plain\r\nContent-Length: 6\r\n"
                        b"Connection: close\r\n\r\ndetail" % status
                    )

                with local_server(reply) as (port, requests):
                    with self.assertRaises(ClientError) as ctx:
                        list(stream(port, "demo", "sample prompt"))
                self.assertEqual(len(requests), 1)
                self.assertNotIn("detail", str(ctx.exception))
                self.assertNotIn("sample prompt", str(ctx.exception))

    def test_detects_short_response(self):
        def reply(handler, stop):
            handler.send_response(200)
            handler.send_header("Content-Type", "text/event-stream")
            handler.send_header("Content-Length", "500")
            handler.send_header("Connection", "close")
            handler.end_headers()
            handler.wfile.write(b"data: partial\n\n")

        with local_server(reply) as (port, _):
            with self.assertRaises(ClientError):
                list(stream(port, "demo", "test"))

    def test_times_out_after_headers(self):
        def reply(handler, stop):
            handler.send_response(200)
            handler.send_header("Content-Type", "text/event-stream")
            handler.send_header("Connection", "close")
            handler.end_headers()
            stop.wait(3)

        with local_server(reply) as (port, _):
            with self.assertRaisesRegex(ClientError, "timed out"):
                list(stream(port, "demo", "test", timeout=0.15))

    def test_bad_arguments(self):
        for port in (-1, 0, 65536, True, "8000"):
            with self.assertRaisesRegex(ClientError, "Port"):
                list(stream(port, "demo", "test"))
        for timeout in (0, -1, float("nan"), float("inf"), True):
            with self.assertRaisesRegex(ClientError, "Timeout"):
                list(stream(8000, "demo", "test", timeout))
