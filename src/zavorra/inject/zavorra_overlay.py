"""Give the changed files other contents on import, and note which of their lines run.

Nothing on disk is touched: many versions of a file can be tested at the same time, and
an editable install works like any other. Standard library only, since this runs inside
the project's own interpreter.
"""

import atexit
import json
import os
import signal
import sys
import time
import uuid
from importlib.machinery import SourceFileLoader

current = ""  # the test that is running
numbers = {}  # test -> its number
lines = {}  # (file, line) -> the numbers of the tests that run it
loaded = {}  # real path -> the name of the module
spec = {}
compiled = {}  # real path -> [(loader, code)], for a server
started = set()  # the ids of functions of theirs that ran while the tests were collected
blind = set()  # tests that read a changed file, or start a program that would not see ours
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
    limit_time(spec["cpu"])
    original = SourceFileLoader.get_code
    # All that change: the forks of a server can have others than it started with.
    names = {os.path.basename(path) for path in (*spec["files"], *spec.get("changed", ()))}

    def get_code(self, fullname):
        path = self.get_filename(fullname)
        if os.path.basename(path) not in names:
            return original(self, fullname)
        real = os.path.realpath(path)
        files = spec["files"]  # real path -> other source, or null for the file as it is
        if real not in files and real not in spec.get("changed", ()):
            return original(self, fullname)
        source = files.get(real)
        # Text needs no coding line; the bytes of the file go through its own.
        code = self.source_to_code(self.get_data(path) if source is None else source, path)
        loaded[real] = fullname
        if spec["record"]:
            judged = spec["judged"]
            _watch(code, real, None if judged is None else judged.get(real, ()))
        elif spec.get("watch"):
            import zavorra_watch

            zavorra_watch.watch(code, spec["watch"]["files"].get(real, ()))
        elif spec.get("serve"):
            compiled.setdefault(real, []).append((self, code))
            _note_starts(code)
        return code

    def exec_module(self, module, run=SourceFileLoader.exec_module):
        run(self, module)
        if module.__name__ == "_pytest.assertion.rewrite":
            _leave_to_python(module.AssertionRewritingHook)

    SourceFileLoader.get_code = get_code
    SourceFileLoader.exec_module = exec_module
    if spec["record"]:
        _start(sys.monitoring.events.LINE, _line)
        if _tool is not None:
            start = sys.monitoring.events.PY_START
            sys.monitoring.register_callback(_tool, start, _function)
        atexit.register(_save_child)
        global _child
        _child = "ZAVORRA_PID" in os.environ  # a program that a test has started
        if hasattr(os, "register_at_fork"):
            os.register_at_fork(after_in_child=_become_child)
        changed = {name for name in spec["files"]}
        sys.addaudithook(lambda event, args: _look(event, args, changed))
    elif spec.get("serve"):
        _start(sys.monitoring.events.PY_START, _note_start)


def _look(event, args, changed):
    if event == "open":
        if isinstance(args[0], str) and os.path.realpath(args[0]) in changed:
            frame = sys._getframe(2)
            while frame and frame.f_globals.get("__name__") in ("_io", "tokenize", "pathlib"):
                frame = frame.f_back
            by = frame.f_globals.get("__name__", "") if frame else ""
            if not by.startswith(("importlib.", "zavorra_", "linecache", "_frozen_importlib")):
                blind.add(current)
    elif event == "subprocess.Popen":
        _, command, _, env = args
        words = command.split() if isinstance(command, str) else map(str, command)
        options = list(words)[1:4]  # on Windows it is always one string
        if (env is not None and "ZAVORRA_SPEC" not in env) or {"-I", "-E", "-S"}.intersection(
            options
        ):
            blind.add(current)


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


def limit_time(seconds):
    """A loop without end uses the processor all the time, on a busy machine too."""
    try:
        import resource

        _, hard = resource.getrlimit(resource.RLIMIT_CPU)
        limit = int(seconds) + 1
        if seconds and (hard == resource.RLIM_INFINITY or limit < hard):
            resource.setrlimit(resource.RLIMIT_CPU, (limit, hard))
    except (ImportError, OSError, ValueError):
        pass  # not on this system


def processor_time():
    times = os.times()
    return times.user + times.system + times.children_user + times.children_system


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


def _start(event, callback):
    global _tool
    monitoring = sys.monitoring
    for tool in (4, 3):
        if monitoring.get_tool(tool) is None:
            _tool = tool
            monitoring.use_tool_id(tool, "zavorra")
            monitoring.register_callback(tool, event, callback)
            return


_child = False  # not in the process that runs the tests
_told = None  # where a child writes down its lines
# By the ids of code: two files can have the same function at the same line, which is equal.
_watched = {}  # -> its file, what to be told about it, and the code itself, so that it stays
_hit = set()  # what ran in this test


def _watch(code, path, judged):
    """Note which lines run, or, of a function without a line to judge, only that it does."""
    if _tool is None:
        return
    events = sys.monitoring.events
    own = [line for _, _, line in code.co_lines() if line]
    inside = judged is None or any(min(own) <= line <= max(own) for line in judged if own)
    event = events.LINE if inside else events.PY_START
    _watched[id(code)] = (path, event, code)
    sys.monitoring.set_local_events(_tool, code, event)
    for const in code.co_consts:
        if hasattr(const, "co_code"):
            _watch(const, path, judged)


def _line(code, line):
    watched = _watched.get(id(code))
    if watched is not None and _child:
        _tell(watched[0], line)
    elif watched is not None:
        number = numbers.setdefault(current, len(numbers))
        lines.setdefault((watched[0], line), []).append(number)
        _hit.add(id(code))
    return sys.monitoring.DISABLE


def _become_child():
    global _child, _told
    _child, _told = True, None


def _tell(path, line):
    """Another process, such as one of a pool, can end at any time and without a word."""
    global _told
    try:
        if _told is None:
            name = os.path.join(spec["children"], uuid.uuid4().hex + ".lines")
            _told = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        # It can have started in another test than the one that uses it now.
        with open(os.path.join(spec["children"], "test"), "rb", 0) as f:
            test = f.read(4000).rstrip(b"\0").decode() or current
        os.write(_told, json.dumps([test, path, line]).encode() + b"\n")
    except OSError:
        _told = None  # it has closed all of its files


def _function(code, offset):
    return _line(code, code.co_firstlineno)


def _see_again():
    """Every line counts once for each test. `restart_events` would slow all of pytest down."""
    watched = [_watched[each] for each in _hit]
    _hit.clear()
    for _, event, code in watched:
        sys.monitoring.set_local_events(_tool, code, 0)
        sys.monitoring.set_local_events(_tool, code, event)


def _note_starts(code):
    for const in code.co_consts if _tool is not None else ():
        if hasattr(const, "co_code"):
            if const.co_flags & 1:  # a function
                sys.monitoring.set_local_events(_tool, const, sys.monitoring.events.PY_START)
            _note_starts(const)


def _note_start(code, offset):
    started.add(id(code))
    return sys.monitoring.DISABLE


def stop_noting_starts():
    global _tool
    if _tool is not None:
        sys.monitoring.free_tool_id(_tool)
        _tool = None


forked = False


def become(new):
    """What a fork has to do, in place of what the server it comes from had to."""
    global forked
    forked = True
    spec.clear()
    spec.update(new)
    loaded.clear()
    work = os.path.dirname(spec["out"])
    os.environ["ZAVORRA_SPEC"] = os.path.join(work, "spec.json")
    os.environ["ZAVORRA_PID"] = str(os.getpid())
    os.environ["HYPOTHESIS_STORAGE_DIRECTORY"] = os.path.join(work, "hypothesis")
    # A fork ends at once, so what it leaves behind goes with the rest of this folder.
    os.environ["TMPDIR"] = os.path.join(work, "t")
    os.mkdir(os.environ["TMPDIR"])
    if "tempfile" in sys.modules:
        sys.modules["tempfile"].tempdir = None
    limit_each_test()
    # A new process has other random numbers each time, so each fork has some of its own.
    if spec["random"]:
        for name in ("random", "numpy.random"):
            if name in sys.modules:
                sys.modules[name].seed(spec["random"])


_now = None  # where to write the name of the running test, for when it never ends


def limit_each_test():
    global _now
    path = os.path.join(os.path.dirname(spec["out"]), "now")
    _now = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)


_test = None  # where the other processes find its name


def start_test(nodeid):
    global current
    current = nodeid
    if _now is not None:
        os.pwrite(_now, nodeid.encode().ljust(1000, b"\0"), 0)
        limit = 0.3 + 8 * (spec["times"].get(nodeid, 0) + spec["setup"])
        limit_time(time.process_time() + limit + 1)  # if the test has a use for the signal
        signal.setitimer(signal.ITIMER_PROF, limit)
    os.environ["ZAVORRA_TEST"] = nodeid.replace("\0", "")
    if _tool is not None and spec["record"] and not _child:
        global _test
        if _test is None:
            _test = os.open(os.path.join(spec["children"], "test"), os.O_WRONLY | os.O_CREAT, 0o600)
        os.lseek(_test, 0, os.SEEK_SET)
        os.write(_test, nodeid.encode("utf-8", "replace")[:4000].ljust(4000, b"\0"))
    if _tool is not None:
        _see_again()


def _save_child():
    if _child and (loaded or blind):
        save(os.path.join(spec["children"], uuid.uuid4().hex + ".json"), {})


def save(path, extra):
    payload = {
        "tests": list(numbers),
        "lines": [[*place, ran] for place, ran in lines.items()],
        "loaded": loaded,
        "blind": sorted(blind - {""}),
        **extra,
    }
    with open(path + ".part", "w", encoding="utf-8") as f:
        json.dump(payload, f)
    os.replace(path + ".part", path)
