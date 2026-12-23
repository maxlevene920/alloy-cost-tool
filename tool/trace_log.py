"""Optional log of tool calls. Set ALLOY_TRACE to a file path to turn it on.

Off by default: the log holds the caller's alloys and private prices.
"""
import json
import os
import sys
import time
from datetime import datetime, timezone


def call(interface, tool, function, args):
    """Run function(**args) and log the input, the output or error, and the time taken."""
    path = os.environ.get("ALLOY_TRACE")
    if not path:
        return function(**args)
    entry = dict(time=datetime.now(timezone.utc).isoformat(), run=os.environ.get("ALLOY_TRACE_RUN"),
                 interface=interface, tool=tool, input=args)
    start = time.perf_counter()
    try:
        entry["output"] = function(**args)
        return entry["output"]
    except Exception as error:
        entry["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        entry["ms"] = round(1000 * (time.perf_counter() - start), 2)
        try:
            with open(path, "a") as f:
                f.write(json.dumps(entry) + "\n")
        except (OSError, TypeError, ValueError) as error:
            print(f"Trace not written: {error}", file=sys.stderr)
