"""Offline demo, recorded transport replay, or a single local model request."""

import argparse
import json
import sys
from contextlib import closing
from dataclasses import asdict

from .audit import AuditError, audit
from .client import ClientError, stream
from .demo import demo


def replay(path):
    with open(path, encoding="utf-8") as rows:
        for n, line in enumerate(rows, 1):
            try:
                obj = json.loads(line)
                yield obj["ms"], bytes.fromhex(obj["hex"])
            except (KeyError, ValueError, TypeError, RecursionError):
                raise AuditError(f"Malformed read at line {n}") from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("demo")
    trace = modes.add_parser("replay")
    trace.add_argument("path")
    live = modes.add_parser("local")
    live.add_argument("--model", required=True)
    live.add_argument("--port", default=8000, type=int)
    live.add_argument("--timeout", default=10.0, type=float)
    args = parser.parse_args()
    try:
        if args.mode == "local":
            # A fixed public prompt keeps secrets out of shell history.
            with closing(stream(args.port, args.model, "Count from one to five.", args.timeout)) as reads:
                result = audit(reads)
        elif args.mode == "replay":
            with closing(replay(args.path)) as reads:
                result = audit(reads)
        else:
            result = audit(demo())
    except (AuditError, ClientError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    except (OSError, UnicodeError):
        print('{"error": "Could not read trace"}', file=sys.stderr)
        return 2
    print(json.dumps(asdict(result), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
