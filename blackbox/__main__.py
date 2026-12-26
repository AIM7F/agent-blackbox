"""A private stdio service. No local HTTP port, remote connections or provider authentication."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

from .messages import code_for, message
from .service import Service
from .storage import dump

MAX_REQUEST = 2 * 1024 * 1024


def _unique_fields(pairs):
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("invalid_request")
    return record


def _invalid_number(value):
    raise ValueError("invalid_request")


def serve(service: Service):
    clean = False
    try:
        stream = sys.stdin.buffer
        while True:
            line = stream.readline(MAX_REQUEST + 1)
            if not line:
                break
            method, ident = "", None
            try:
                if len(line) > MAX_REQUEST:
                    while line and not line.endswith(b"\n"):
                        line = stream.readline(MAX_REQUEST + 1)
                    raise ValueError("too_large")
                request = json.loads(line.decode("utf-8"), object_pairs_hook=_unique_fields,
                                     parse_constant=_invalid_number)
                if not isinstance(request, dict):
                    raise ValueError("invalid_request")
                ident = request["id"]
                if not (type(ident) is int or isinstance(ident, str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", ident)):
                    ident = None
                    raise ValueError("invalid_request")
                method = request["method"]
                if method == "shutdown":
                    clean = True
                    service.close()
                    response = {"id": ident, "result": True}
                else:
                    response = {"id": ident, "result": service.request(method, request.get("params", {}))}
                encoded = dump(response).encode()
                if len(encoded) > 31 * 1024 * 1024:
                    raise ValueError("too_large")
            except Exception as exc:
                code = code_for(exc, method if isinstance(method, str) else "")
                encoded = dump({"id": ident, "error": {"code": code, "message": message(code, service.language)}}).encode()
            sys.stdout.buffer.write(encoded + b"\n")
            sys.stdout.buffer.flush()
            if clean:
                break
    finally:
        service.close(clean=clean)


def main():
    parser = argparse.ArgumentParser(description="Agent Blackbox local desktop service")
    parser.add_argument("--data", required=True, type=Path)
    args = parser.parse_args()
    try:
        serve(Service(args.data))
    except BrokenPipeError:
        return 1
    except (OSError, RuntimeError, ValueError):
        # Avoid including host paths, user content or provider details in startup logs.
        print("Agent Blackbox could not open the local library.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
