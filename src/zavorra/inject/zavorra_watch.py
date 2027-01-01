"""Note all that the changed functions do in the tests, to compare it with another version.

That the tests pass does not say that nothing changed. Here each call of a function leaves a
mark: what it returned or raised, and how it left what it was given. What a test printed,
logged, or did to files and to other programs leaves one too, and so does the work it took:
the functions of the project that ran, and the lines of the watched ones. Two versions that
leave the same marks are the same, for all that the tests do.
"""

import array
import collections
import datetime
import decimal
import enum
import fractions
import hashlib
import io
import logging
import os
import pathlib
import re
import sys
import threading
import types
import uuid
import weakref

import zavorra_overlay as overlay

CALLS = 300  # of one function in one test: enough to see a difference
NODES = 4000  # of one value, with all that it holds
IN_A_TEST = 20_000  # nodes, of all the values. A limit on time would not be the same in each run.
IN_ALL = 1_000_000
marks = {}  # test -> function -> {"count": times it ended, "marks": the first ones}
work = {}  # test -> functions of the project that ran, and lines and calls of the watched ones
_nodes = collections.Counter()  # test, or None for all -> what was read of their values
_names = {}  # the id of a code -> how to call it
_kept = []  # the code, so that nothing else gets its id
_methods = set()  # names of methods to watch wherever they are defined
_active = {}  # (thread, method, object) -> how many are running
_given = {}  # frame that runs now -> what it was given, by name
_opened = set()  # files to write to
_SUSPENDS = 0x20 | 0x80 | 0x200  # generators and coroutines
_tool = None
_root = ""
_work = ""
_plain = (type(None), bool, int, float, complex, type(...), type(NotImplemented))
_by_text = (
    datetime.date, datetime.time, datetime.timedelta, datetime.tzinfo, decimal.Decimal,
    fractions.Fraction, pathlib.PurePath, uuid.UUID, re.Pattern, range, slice, array.array,
)  # fmt: skip
_functions = (
    types.FunctionType, types.BuiltinFunctionType, types.MethodDescriptorType,
    types.WrapperDescriptorType, types.MethodWrapperType, types.ClassMethodDescriptorType,
    types.GetSetDescriptorType, types.MemberDescriptorType,
)  # fmt: skip
_written = {
    "os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.truncate", "os.chmod", "os.link",
    "os.symlink", "os.system", "os.putenv", "os.unsetenv", "os.kill", "os.exec", "os.chdir",
    "socket.connect", "socket.bind", "socket.sendto", "subprocess.Popen", "sqlite3.connect",
}  # fmt: skip


def start(root, work):
    """Watch from now on. `overlay.spec["watch"]` has the functions, and the methods by name."""
    global _tool, _root, _work
    _root, _work = root + os.sep, work
    _methods.update(overlay.spec["watch"]["methods"])
    monitoring = sys.monitoring
    _tool = next((tool for tool in (4, 3) if monitoring.get_tool(tool) is None), None)
    if _tool is None:
        return
    monitoring.use_tool_id(_tool, "zavorra")
    events = monitoring.events
    for event, callback in (
        (events.PY_START, _on_start),
        (events.PY_RETURN, _on_return),
        (events.PY_YIELD, _on_yield),
        (events.PY_UNWIND, _on_unwind),
        (events.LINE, _on_line),
        (events.CALL, _on_line),
    ):
        monitoring.register_callback(_tool, event, callback)
    monitoring.set_events(_tool, events.PY_UNWIND | events.PY_START)
    monitoring.restart_events()  # in a fork: those that the server has turned off
    sys.addaudithook(_on_audit)


def watch(code, functions):
    """Find in a module the functions that begin on certain lines."""
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            watch_function(const, functions)


def watch_function(code, functions):
    if code.co_firstlineno in functions and code.co_flags & 1:
        _names[id(code)] = f"{code.co_qualname}:{code.co_firstlineno}"
        _kept.append(code)
    watch(code, functions)


def found():
    return {"marks": marks, "work": work}


def report(kind, text):
    """Something that is not of one function, such as what a test printed."""
    _mark("output", kind, "", {"": text})


def _on_start(code, offset):
    name = _name(code)
    if name is None:
        return _count(code)
    frame = sys._getframe(1)
    count = code.co_argcount + code.co_kwonlyargcount
    count += bool(code.co_flags & 4) + bool(code.co_flags & 8)
    values = frame.f_locals
    given = code.co_varnames[:count]
    if id(code) not in _names:  # a method that is watched by its name: only the outermost one
        key = (threading.get_ident(), code.co_name, id(values.get(given[0])))
        _active[key] = _active.get(key, 0) + 1
    if not code.co_flags & _SUSPENDS:  # one that waits for ever would keep them alive
        _given[frame] = {each: values[each] for each in given if each in values}
    events = sys.monitoring.events
    if not sys.monitoring.get_local_events(_tool, code) & events.PY_RETURN:
        local = events.PY_RETURN | events.PY_YIELD | events.LINE | events.CALL
        sys.monitoring.set_local_events(_tool, code, local)
    _count(code)
    return None


def _name(code):
    name = _names.get(id(code))
    if name is None and code.co_name in _methods and code.co_flags & 1 and code.co_argcount:
        return "." + code.co_name
    return name


def _on_return(code, offset, value):
    _end(sys._getframe(1), "returns", value)


def _on_unwind(code, offset, error):
    if _name(code) is not None:
        _end(sys._getframe(1), "raises", error)


def _on_yield(code, offset, value):
    name = _name(code)
    if name is not None and not code.co_flags & 0x80:  # what a coroutine gives is for its loop
        _mark(name, "yields", value, _around(sys._getframe(1)))


def _end(frame, how, value):
    code = frame.f_code
    given = _given.pop(frame, None)
    name = _name(code)
    if name is None:
        return
    if given is None:
        here = frame.f_locals
        given = {name: here[name] for name in code.co_varnames[:1] if name in here}
    if id(code) not in _names:
        first = next(iter(given.values()), None)
        key = (threading.get_ident(), code.co_name, id(first))
        _active[key] = _active.get(key, 1) - 1
        if _active[key]:
            return
        # Another class can have it in its place, with other arguments.
        _mark(f"{name} of {type(first).__qualname__}", how, value, {"self": first})
        return
    _mark(name, how, value, given | _around(frame))


def _around(frame):
    """What a function can change without being given it, by name."""
    code = frame.f_code
    here, everywhere = frame.f_locals, frame.f_globals
    skip = (types.ModuleType, type, *_functions)
    return {name: here[name] for name in code.co_freevars if name in here} | {
        name: everywhere[name]
        for name in code.co_names
        if name in everywhere and not isinstance(everywhere[name], skip)
    }


def _files():
    """What is in the files that were opened to write, now that the function is over."""
    found = {}
    for path in sorted(_opened):
        try:
            with open(path, "rb") as f:
                found["file " + str(path).replace(_work, "<work>")] = f.read(10**7)
        except OSError:
            continue
    _opened.clear()
    return found


def _mark(name, how, value, state):
    seen = marks.setdefault(overlay.current, {}).setdefault(name, {"count": 0, "marks": []})
    seen["count"] += 1
    if _nodes[overlay.current] > IN_A_TEST or _nodes[None] > IN_ALL:
        return
    if seen["count"] <= CALLS and len(seen["marks"]) == seen["count"] - 1:
        result, unclear = _digest([value])
        if name != "output" and not _given:
            state = state | _files()
        left = {}
        for each, held in state.items():
            left[each], unclear_too = _digest([held])
            unclear = unclear or unclear_too
            attributes = getattr(type(held), "__dictoffset__", 0) and _attributes(held)
            for name, attribute in (attributes or {}).items():
                left[f"{each}.{name}"] = _digest([attribute])[0]
        seen["marks"].append([how, _short(value), result, left, unclear])


def _count(code):
    if not code.co_filename.startswith(_root) or "site-packages" in code.co_filename:
        return sys.monitoring.DISABLE
    work[overlay.current] = work.get(overlay.current, 0) + 1
    return None


def _on_line(code, *rest):
    work[overlay.current] = work.get(overlay.current, 0) + 1


def _on_audit(event, args):
    if event == "open":
        path, mode, flags = args
        if not (mode and set(mode) & set("wax+")) and not (flags or 0) & (
            os.O_WRONLY | os.O_RDWR | os.O_CREAT
        ):
            return
        if isinstance(path, int) or not _given or str(path).endswith(".pyc"):
            return
        _opened.add(path)
        args = (path, mode)
    elif event not in _written:
        return
    if _given:  # not what the test does by itself
        _mark("output", event, "", {"": args})


def _short(value):
    if isinstance(value, BaseException):
        return type(value).__qualname__
    if type(value) in _plain or type(value) in (str, bytes):
        text = repr(value) if type(value) is not int or abs(value) < 10**40 else "a large int"
    elif isinstance(value, _by_text) and not isinstance(value, array.array):
        text = repr(value).removeprefix("datetime.")
    elif type(value) in (list, tuple, dict, set, frozenset):
        size = len(value)
        text = repr(value) if not size else f"{type(value).__name__} of {size}"
    else:
        text = type(value).__qualname__
    return text if len(text) <= 40 else text[:39] + "…"


def _digest(values):
    """A digest of some values with all they hold, and whether some of it could not be read."""
    shape = _Shape()
    shape.add(values)
    for each in (overlay.current, None):
        _nodes[each] += len(shape.text)
    text = "\0".join(shape.text).encode("utf-8", "surrogatepass")
    return hashlib.blake2b(text, digest_size=8).hexdigest(), shape.unclear


def _attributes(value):
    try:
        attributes = object.__getattribute__(value, "__dict__")
    except (AttributeError, TypeError):
        return None
    return attributes if type(attributes) is dict else None


class _Shape:
    """Read values without running any code of theirs."""

    def __init__(self):
        self.text = []
        self.seen = {}
        self.unclear = False

    def add(self, value, depth=0):
        kind = type(value)
        text = self.text
        if len(text) > NODES or depth > 60:
            self.unclear = True
            return
        if kind is str:
            text.append("s" + value.replace(_work, "<work>"))
            return
        if kind in _plain:
            text.append(hex(value) if kind is int else repr(value))
            return
        if kind is bytes:
            text.append(repr(value))
            return
        if id(value) in self.seen:
            text.append(f"@{self.seen[id(value)][0]}")
            return
        self.seen[id(value)] = (len(self.seen), value)
        text.append(kind.__qualname__)
        depth += 1
        if isinstance(value, type):
            text.append(f"{value.__module__}.{value.__qualname__}")
        elif isinstance(value, _functions):
            text.append(getattr(value, "__qualname__", None) or getattr(value, "__name__", ""))
        elif isinstance(value, types.MethodType):
            self.add(value.__func__, depth)
            self.add(value.__self__, depth)
        elif isinstance(value, types.ModuleType):
            text.append(value.__name__)
        elif isinstance(value, _by_text):
            text.append(repr(value).replace(_work, "<work>"))
        elif isinstance(value, enum.Enum):
            text.append(str(value._name_))
        else:
            self._add_other(value, kind, depth)

    def _add_other(self, value, kind, depth):
        known = False
        for base in (int, float, complex, str, bytes, bytearray):
            if isinstance(value, base):
                known = True
                self.text.append(base.__repr__(value))
        if isinstance(value, dict):
            known = True
            for key, each in list(dict.items(value)):
                self.add(key, depth)
                self.add(each, depth)
        elif isinstance(value, (set, frozenset)):
            known = True
            self._add_unordered(value, depth)
        for base in (list, tuple, collections.deque):
            if isinstance(value, base):
                known = True
                for each in list(base.__iter__(value)):
                    self.add(each, depth)
        if isinstance(value, BaseException):
            known = True
            self.add(value.args, depth)
            self.add(value.__cause__, depth)
        elif isinstance(value, types.MappingProxyType):
            known = True
            self.add(dict(value), depth)
        elif isinstance(value, weakref.ref):
            known = True
            self.add(weakref.ref.__call__(value), depth)
        elif kind in (io.StringIO, io.BytesIO):
            known = True
            self.add(None if value.closed else value.getvalue(), depth)
        elif isinstance(value, logging.Logger):
            self.text.append(value.name)
            return
        elif kind.__name__ in ("lock", "RLock", "_local", "object"):
            known = True
        elif kind.__module__ == "numpy" and hasattr(kind, "tobytes") and value.nbytes < 10**7:
            known = True
            self.text.append(f"{value.dtype}{value.shape}")
            self.text.append(hashlib.blake2b(value.tobytes(), digest_size=8).hexdigest())
        attributes = _attributes(value)
        if attributes is not None:
            known = True
            for key in sorted(attributes, key=str):
                self.add(key, depth)
                self.add(attributes[key], depth)
        for base in kind.__mro__:
            for slot in base.__dict__.values():
                if type(slot) is types.MemberDescriptorType and base.__flags__ & 1 << 9:
                    known = True
                    try:
                        self.add(slot.__get__(value), depth)
                    except AttributeError:
                        self.text.append("unset")
        if not known:
            self.unclear = True

    def _add_unordered(self, value, depth):
        found = []
        for each in value:
            inner = _Shape()
            inner.seen = dict(self.seen)
            inner.add(each, depth)
            self.unclear = self.unclear or inner.unclear
            found.append("\0".join(inner.text))
        self.text.extend(sorted(found))
