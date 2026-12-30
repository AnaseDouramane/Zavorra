"""Give the changed files other contents on import, and note which of their lines run.

Nothing on disk is touched: many versions of a file can be tested at the same time, and
an editable install works like any other. Standard library only, since this runs inside
the project's own interpreter.
"""

import atexit
import json
import os
import sys
import uuid
from importlib.machinery import SourceFileLoader

current = ""  # the test that is running
lines = {}  # test -> {(file, line)}
loaded = set()
spec = {}
_tool = None


def install():
    try:
        with open(os.environ["ZAVORRA_SPEC"], encoding="utf-8") as f:
            spec.update(json.load(f))
    except (OSError, ValueError):
        return
    global current
    current = os.environ.get("ZAVORRA_TEST", "")
    _limit_memory(spec["memory"])
    files = spec["files"]  # real path -> replacement source, or null for the file as it is
    names = {os.path.basename(path) for path in files}
    original = SourceFileLoader.get_code

    def get_code(self, fullname):
        path = self.get_filename(fullname)
        if os.path.basename(path) not in names:
            return original(self, fullname)
        real = os.path.realpath(path)
        if real not in files:
            return original(self, fullname)
        source = files[real]
        # Text needs no coding line; the bytes of the file go through its own.
        code = self.source_to_code(self.get_data(path) if source is None else source, path)
        loaded.add(real)
        if spec["record"]:
            _watch(code, real)
        return code

    def exec_module(self, module, run=SourceFileLoader.exec_module):
        run(self, module)
        if module.__name__ == "_pytest.assertion.rewrite":
            _leave_to_python(module.AssertionRewritingHook)

    SourceFileLoader.get_code = get_code
    SourceFileLoader.exec_module = exec_module
    if spec["record"]:
        _start()
        atexit.register(_save_child)


def _leave_to_python(hook):
    """pytest reads plugins, and the files it is given, by itself: not those that changed."""
    find = hook.find_spec

    def find_spec(self, name, path=None, target=None):
        found = find(self, name, path, target)
        if found is not None and os.path.realpath(found.origin or "") in spec["files"]:
            return None  # Python's own import is next
        return found

    hook.find_spec = find_spec


def _limit_memory(size):
    """Without some line, a loop can fill the memory of the machine well before the timeout."""
    try:
        import resource

        _, hard = resource.getrlimit(resource.RLIMIT_DATA)
        if size and (hard == resource.RLIM_INFINITY or size < hard):
            resource.setrlimit(resource.RLIMIT_DATA, (size, hard))
    except (ImportError, OSError, ValueError):
        pass  # not on this system


def memory_needed():
    """A limit that the tests stay well under when all of the change is there."""
    try:
        import resource
    except ImportError:
        return 0
    who = (resource.RUSAGE_SELF, resource.RUSAGE_CHILDREN)
    peak = max(resource.getrusage(each).ru_maxrss for each in who)
    needed = 4 * (peak if sys.platform == "darwin" else peak * 1024)
    try:
        # The limit counts what is reserved as well, such as the stacks of many threads.
        with open("/proc/self/status", encoding="ascii") as f:
            reserved = next(int(line.split()[1]) for line in f if line.startswith("VmPeak"))
    except (OSError, StopIteration, ValueError):
        return needed
    return max(needed, 2 * 1024 * reserved)


def _start():
    global _tool
    monitoring = sys.monitoring
    for tool in (4, 3):
        if monitoring.get_tool(tool) is None:
            _tool = tool
            monitoring.use_tool_id(tool, "zavorra")
            monitoring.register_callback(tool, monitoring.events.LINE, _line)
            return


_paths = {}


def _watch(code, path):
    if _tool is None:
        return
    _paths[code] = path
    sys.monitoring.set_local_events(_tool, code, sys.monitoring.events.LINE)
    for const in code.co_consts:
        if hasattr(const, "co_code"):
            _watch(const, path)


def _line(code, line):
    path = _paths.get(code)
    if path is not None:
        lines.setdefault(current, set()).add((path, line))
    return sys.monitoring.DISABLE


def start_test(nodeid):
    global current
    current = nodeid
    os.environ["ZAVORRA_TEST"] = nodeid.replace("\0", "")
    if _tool is not None:
        sys.monitoring.restart_events()


def _save_child():
    if not lines or os.environ.get("ZAVORRA_PID") == str(os.getpid()):
        return
    save(os.path.join(spec["children"], uuid.uuid4().hex + ".json"), {})


def save(path, extra):
    payload = {
        "lines": {test: sorted(hits) for test, hits in lines.items()},
        "loaded": sorted(loaded),
        **extra,
    }
    with open(path + ".part", "w", encoding="utf-8") as f:
        json.dump(payload, f)
    os.replace(path + ".part", path)
