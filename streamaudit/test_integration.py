import json
import subprocess
import sys
import unittest

from .demo import demo
from .test_client import local_server


class EndToEndTests(unittest.TestCase):
    def test_local_cli_against_chunked_http(self):
        def reply(handler, stop):
            handler.send_response(200)
            handler.send_header("Content-Type", "text/event-stream")
            handler.send_header("Transfer-Encoding", "chunked")
            handler.end_headers()
            for _, data in demo():
                handler.wfile.write(b"%x\r\n" % len(data) + data + b"\r\n")
            handler.wfile.write(b"0\r\n\r\n")

        with local_server(reply) as (port, requests):
            proc = subprocess.run(
                [sys.executable, "-B", "-m", "streamaudit", "local",
                 "--port", str(port), "--model", "fixture"],
                timeout=15, capture_output=True, text=True,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(requests), 1)
        report = json.loads(proc.stdout)
        self.assertEqual(report["completion_tokens"], 9)
        self.assertEqual(report["text_events"], 3)
        self.assertLessEqual(report["first_text_ms"], report["done_ms"])
        self.assertNotIn("synthetic", proc.stdout)

    def test_bom_as_three_reads(self):
        from .audit import audit
        trace = demo()[1:]
        prefix = [(0, b"\xef"), (1, b"\xbb"), (2, b"\xbf")]
        self.assertEqual(audit(prefix + trace), audit(trace))
