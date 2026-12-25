import json
import random
import tempfile
import unittest
from pathlib import Path

from .__main__ import replay
from .audit import AuditError, audit
from .demo import demo, frame
from .sse import events

DONE = b"data: [DONE]\n\n"
STOP = frame({}, "stop")
TEXT = frame({"content": "Hi"})


class TransportTests(unittest.TestCase):
    def test_first_bom_only_even_across_reads(self):
        wire = b"\xef\xbb\xbf" + "data: \ufeffpayload\r\n\r\n".encode()
        for cut in range(len(wire)):
            reads = [(0, wire[:cut]), (5, wire[cut:])]
            self.assertEqual(list(events(reads))[0][1], "\ufeffpayload")

    def test_all_single_split_points(self):
        wire = b"".join(data for _, data in demo())
        expected = audit([(1, wire)])
        for cut in range(len(wire) + 1):
            self.assertEqual(audit([(1, wire[:cut]), (1, wire[cut:])]), expected)

    def test_randomized_partitions(self):
        wire = b"".join(data for _, data in demo())
        rng = random.Random(123)
        for _ in range(50):
            cuts = sorted(rng.sample(range(1, len(wire)), 30))
            offsets = [0, *cuts, len(wire)]
            stream = [(i, wire[a:b]) for i, (a, b) in enumerate(zip(offsets, offsets[1:]))]
            result = audit(stream)
            self.assertEqual((result.text_events, result.text_chars), (3, 7))
            self.assertLessEqual(result.first_text_ms, result.finish_ms)

    def test_multiline_comments_and_unknown_fields(self):
        data = b": ping\nid: xyz\ndata: one\rdata:  two\r\n\r"
        self.assertEqual(list(events([(9, data), (11, b"\n")])), [(9, "one\n two")])

    def test_bare_cr_and_delimiter_timing(self):
        self.assertEqual(list(events([(1, b"data:x\r"), (4, b"\r")])), [(4, "x")])

    def test_limits(self):
        for data in [b"\x80\n\n", b"data: unfinished\n", b"x" * 1_048_577]:
            with self.assertRaises(AuditError):
                list(events([(0, data)]))

    def test_invalid_clock(self):
        for t in [True, float("nan"), float("inf"), -1, 2]:
            with self.assertRaises(AuditError):
                audit([(3, TEXT), (t, STOP + DONE)])


class ChatTests(unittest.TestCase):
    def test_replay_and_demo(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.jsonl"
            path.write_text("\n".join(json.dumps({"ms": ms, "hex": chunk.hex()})
                                       for ms, chunk in demo()), encoding="utf-8")
            self.assertEqual(audit(replay(path)), audit(demo()))
        r = audit(demo())
        self.assertEqual((r.first_data_ms, r.first_text_ms, r.last_text_ms), (8, 41, 77))
        self.assertEqual((r.finish_ms, r.done_ms, r.max_text_gap_ms), (77, 83, 36))
        self.assertEqual((r.completion_tokens, r.text_chars, r.text_events), (9, 7, 3))

    def test_no_text(self):
        r = audit([(2, frame({"tool_calls": [{}]}, "tool_calls") + DONE)])
        self.assertEqual(r.text_events, 0)
        self.assertIsNone(r.first_text_ms)
        self.assertIsNone(r.max_text_gap_ms)
        self.assertIsNone(r.completion_tokens)

    def test_whitespace_and_length(self):
        r = audit([(0, frame({"content": " "}, "length") + DONE)])
        self.assertEqual((r.first_text_ms, r.finish_reason, r.text_chars), (0, "length", 1))

    def test_coalesced(self):
        r = audit([(4, TEXT + TEXT + STOP + DONE)])
        self.assertEqual(r.max_text_gap_ms, 0.0)

    def test_incomplete_and_out_of_order(self):
        for wire in (DONE, TEXT + DONE, STOP, STOP + DONE + TEXT, STOP + STOP + DONE,
                     STOP + DONE + DONE, STOP + DONE[:-1]):
            with self.assertRaises(AuditError):
                audit([(0, wire)])

    def test_bad_usage_choice_json_and_error(self):
        for data in (b"null", b"{", b'{"error":"sensitive"}',
                     b'{"choices":[],"usage":{"completion_tokens":false}}',
                     b'{"choices":[{"delta":{"content":3}}]}',
                     b'{"choices":[{"index":1,"delta":{}}]}',
                     b'{"choices":[{},{}]}'):
            with self.assertRaises(AuditError) as ctx:
                audit([(0, b"data: " + data + b"\n\n" + STOP + DONE)])
            self.assertNotIn("sensitive", str(ctx.exception))
