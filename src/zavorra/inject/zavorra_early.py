"""`python -m zavorra_early`: a process that forks before pytest starts, for each try.

All it has done is to import pytest and the packages that the project uses. So it can do
what a fork with the tests collected cannot, such as a change outside of any function.
"""

import contextlib
import importlib
import os
import runpy
import sys
import time

import zavorra_overlay as overlay
import zavorra_server


def _importable(names, path):
    """Whether the changed files can be imported: a fork finds out, and keeps it to itself."""
    child = os.fork()
    if not child:
        try:
            sys.path[:] = path
            for name in names:
                importlib.import_module(name)
        except BaseException:
            os._exit(1)
        os._exit(0)
    return os.waitpid(child, 0)[1] == 0


if __name__ == "__main__":
    spec = overlay.spec
    names, path, limit = spec["names"], spec["path"], spec["collected"]
    for name in ("_pytest.config", "pytest", *spec["modules"]):
        with contextlib.suppress(Exception):
            importlib.import_module(name)
    # Not when a package that pytest needs is what changed: it is there already.
    if not overlay.loaded:
        sound = _importable(names, path)  # it can need something that only the tests do
        spec = zavorra_server.serve(spec["serve"], early=True)
        if spec is not None:
            overlay.become(spec)
            overlay.limit_time(time.process_time() + 1 + 8 * limit)
            if sound and not _importable(names, path):
                os._exit(1)  # so would every test, and it takes pytest longer to tell
            sys.argv = [sys.argv[0], *spec["arguments"]]
            sys.path[0] = os.getcwd()
            runpy.run_module("pytest", run_name="__main__", alter_sys=True)
