"""Loaded by every Python program a pubtest scenario runs (its directory is
first on PYTHONPATH then): at exit, a program that replayed calls from a
cassette writes which recorded calls it used to INTEGRATIONS_CASSETTE_REPORT,
so the scenario fails on a recorded call no process made. And under
pubtest.record, with the test in PUBTEST_RECORDER_TEST, it notes which of the
package's functions the program starts (pubtest.record.child).

What it used is integrations' to say (`transports.cassette_reports()`). A
sitecustomize of the program's own, further along sys.path, still runs after
this one.
"""

import atexit
import json
import os
import sys


def _report() -> None:
    path = os.environ.get("INTEGRATIONS_CASSETTE_REPORT")
    transports = sys.modules.get("integrations.transports")
    if not path or transports is None or "integrations.shim" in sys.modules:  # a shim reports itself
        return
    for report in transports.cassette_reports():
        with open(path, "a", encoding="utf-8") as out:
            out.write(json.dumps({"pid": os.getpid(), "language": "python", **report}) + "\n")


def _chain() -> None:
    """The next sitecustomize on sys.path, which this one would otherwise hide."""
    import importlib.machinery  # noqa: PLC0415
    import importlib.util  # noqa: PLC0415
    here = os.path.dirname(os.path.abspath(__file__))
    rest = [p for p in sys.path if os.path.abspath(p or os.curdir) != here]
    spec = importlib.machinery.PathFinder.find_spec("sitecustomize", rest)
    if spec is not None and spec.loader is not None:
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)


def _record() -> None:
    if not os.environ.get("PUBTEST_RECORDER_TEST") or sys.version_info < (3, 12):
        return
    try:
        from pubtest import record  # noqa: PLC0415
    except ImportError:  # a program in another environment, without pubtest
        return
    try:
        record.child()
    except Exception as failed:  # noqa: BLE001 - the program runs on, and its own sitecustomize loads
        print(f"pubtest.record: this program is not recorded: {failed}", file=sys.stderr)


atexit.register(_report)
_record()
_chain()
