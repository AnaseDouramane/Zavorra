"""The pytest side of a run: which tests to keep, and what became of each one."""

import os

import pytest
import zavorra_overlay as overlay
from _pytest.assertion.rewrite import AssertionRewritingHook

passed = set()
not_passed = set()
skipped = set()
missing = set()
test_files = set()
uncollected = False
os.environ["ZAVORRA_PID"] = str(os.getpid())


def _find_spec(self, name, path=None, target=None, find=AssertionRewritingHook.find_spec):
    """pytest reads plugins and the files it is given by itself: not those that changed."""
    found = find(self, name, path, target)
    if found is not None and os.path.realpath(found.origin or "") in overlay.spec["files"]:
        return None  # Python's own import is next, and gets the overlay
    return found


AssertionRewritingHook.find_spec = _find_spec


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    # Plugins that pick tests by what changed on disk, where nothing changes here.
    for option in ("impacta", "testmon", "picked"):
        if getattr(config.option, option, None):
            setattr(config.option, option, False)


def pytest_collectreport(report):
    global uncollected
    uncollected = uncollected or report.failed


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    wanted = overlay.spec["tests"]
    if overlay.spec["record"]:
        # A docstring with an example does not turn its file into a test.
        test_files.update(
            os.path.realpath(item.path) for item in items if type(item).__name__ != "DoctestItem"
        )
    if wanted is None:
        return
    wanted = set(wanted)
    if not uncollected:
        missing.update(wanted.difference(item.nodeid for item in items))
    dropped = [item for item in items if item.nodeid not in wanted]
    items[:] = [item for item in items if item.nodeid in wanted]
    config.hook.pytest_deselected(items=dropped)
    # A try stops at the first failure, so begin with the tests most likely to fail.
    first = {nodeid: n for n, nodeid in enumerate(overlay.spec["first"])}
    if first:
        items.sort(key=lambda item: first.get(item.nodeid, len(first)))


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_logstart(nodeid, location):
    overlay.start_test(nodeid)


def pytest_runtest_logreport(report):
    if report.when == "call" and report.passed and not hasattr(report, "wasxfail"):
        passed.add(report.nodeid)
    elif not report.passed:
        if report.skipped:
            skipped.add(report.nodeid)
        not_passed.add(report.nodeid)


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session, exitstatus):
    extra = {
        "passed": sorted(passed - not_passed),
        "not_passed": sorted(not_passed),
        "missing": sorted(missing),
        "skipped": len(skipped),
        "test_files": sorted(test_files),
        "rootdir": str(session.config.rootpath),
        "inifile": str(session.config.inipath or ""),
        "memory": overlay.memory_needed(),
    }
    overlay.save(overlay.spec["out"], extra)
