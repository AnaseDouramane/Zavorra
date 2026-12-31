"""The pytest side of a run: which tests to keep, and what became of each one."""

import os
import site
import sys
import sysconfig
from importlib import metadata

import pytest
import zavorra_overlay as overlay

passed = set()
not_passed = set()
skipped = set()
missing = set()
test_files = set()
setup = [0.0]
seconds = {}  # test -> how long it took, with what it needed first
uncollected = False
os.environ["ZAVORRA_PID"] = str(os.getpid())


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
    if overlay.spec["record"]:
        # A docstring with an example does not turn its file into a test.
        test_files.update(
            os.path.realpath(item.path) for item in items if type(item).__name__ != "DoctestItem"
        )
    dropped = _choose(items)
    if dropped:
        config.hook.pytest_deselected(items=dropped)


def _choose(items):
    wanted = overlay.spec["tests"]
    if wanted is None:
        return []
    wanted = set(wanted)
    missing.clear()
    if not uncollected:
        missing.update(wanted.difference(item.nodeid for item in items))
    dropped = [item for item in items if item.nodeid not in wanted]
    items[:] = [item for item in items if item.nodeid in wanted]
    # A try stops at the first failure, so begin with the tests most likely to fail, and
    # end with those that did not come to an end.
    first, last = overlay.spec["first"], overlay.spec["last"]
    order = {nodeid: n for n, nodeid in enumerate(first)} | dict.fromkeys(last, len(first) + 1)
    if order:
        items.sort(key=lambda item: order.get(item.nodeid, len(first)))
    return dropped


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session):
    """In a server, and in each of its forks once: there pytest goes on after this."""
    channels = overlay.spec.get("serve")
    if not channels or session.config.option.collectonly:
        _watch(session)
        return None
    import zavorra_server

    spec = None if session.testsfailed else zavorra_server.serve(channels, sorted(missing))
    if spec is None:
        return True  # the server is over, and has nothing to run
    overlay.become(spec)
    try:
        _start_afresh(session)
    except Exception:
        os._exit(1)
    _watch(session)
    return None


def _watch(session):
    if overlay.spec.get("watch"):
        import zavorra_watch

        zavorra_watch.start(str(session.config.rootpath), os.path.dirname(overlay.spec["out"]))
    if overlay.spec.get("probe"):
        import zavorra_probe

        zavorra_probe.start()


def _start_afresh(session):
    """What pytest sets up once, and forks that run at the same time must not share."""
    work = os.path.dirname(overlay.spec["out"])
    config = session.config
    # Its files have one position, that of the server and all of its forks.
    # A project can turn any of these off.
    capture = config.pluginmanager.getplugin("capturemanager")
    if capture is not None:
        capture.stop_global_capturing()
        capture.start_global_capturing()
    factory = getattr(config, "_tmp_path_factory", None)
    if factory is not None:
        factory._given_basetemp = type(config.rootpath)(work, "tmp")
        factory._basetemp = None
    cache = getattr(config, "cache", None)
    if cache is not None:
        cache._cachedir = type(config.rootpath)(work, "cache")
    config.option.maxfail = overlay.spec["maxfail"]
    _choose(session.items)
    session.testscollected = len(session.items)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_logstart(nodeid, location):
    overlay.start_test(nodeid)


def pytest_runtest_logreport(report):
    if report.outcome == "rerun":  # pytest-rerunfailures tries again, and tells how that went
        return
    if overlay.spec.get("watch") and report.when == "teardown":
        for title, content in report.sections:
            sys.modules["zavorra_watch"].report("prints", title + content)
    seconds[report.nodeid] = seconds.get(report.nodeid, 0) + report.duration
    if report.when == "setup":
        setup.append(report.duration)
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
    if overlay.spec["record"]:
        extra["seconds"] = seconds
        extra["setup"] = max(setup)
        extra["processor"] = overlay.processor_time()
        extra["modules"] = _packages()
        extra["path"] = sys.path
    if overlay.spec.get("watch"):
        extra |= sys.modules["zavorra_watch"].found()
    if overlay.spec.get("probe"):
        extra["probe"] = sys.modules["zavorra_probe"].found()
    overlay.save(overlay.spec["out"], extra)
    if overlay.forked:
        # What the server made, such as a temporary folder, is not this process's to delete.
        os._exit(0)


def _packages():
    """What was imported that is not part of the project, nor a plugin.

    pytest wants to be the one that imports plugins.
    """
    plugins = {
        str(file).split("/")[0].removesuffix(".py")
        for package in metadata.distributions()
        if any(entry.group == "pytest11" for entry in package.entry_points)
        for file in package.files or ()
    }
    places = [p + os.sep for p in {*site.getsitepackages(), sysconfig.get_path("stdlib")}]
    found = []
    for name, module in list(sys.modules.items()):
        origin = getattr(getattr(module, "__spec__", None), "origin", None) or ""
        if name.split(".")[0] in plugins:
            continue
        if origin in {"built-in", "frozen"} or any(map(origin.startswith, places)):
            found.append(name)
    return found
