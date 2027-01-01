"""Look for a call in which a piece of code matters, though no test has one like it.

When a test calls the function, everything it needs is there: its arguments, the object it
belongs to, the globals. So that is the moment to call it with something else: with an empty
list, `None`, a constant from the code, or what another call had. Each such call happens twice,
with the piece and without it, each time in a fork, so nothing of it stays. The forks cannot
write files, start programs or reach a network: Python refuses that and, where Linux can, so
does the kernel, since a library in C can do it without Python knowing.
"""

import datetime
import decimal
import dis
import enum
import fcntl
import fractions
import io
import json
import os
import pathlib
import random
import select
import signal
import struct
import sys
import threading
import time
import types
import uuid

import zavorra_overlay as overlay
import zavorra_watch as watch

CALLS = 3  # of the function, to start from
SECONDS = 0.5  # for one call
VALUES = 60  # that a generator gives
ENOUGH = 400  # calls
AS_IT_IS = "the arguments of a test"
_RAISES = dis.opmap["RAISE_VARARGS"]
_WRONG_USE = {"TypeError", "AttributeError", "NameError", "UnboundLocalError"}
_LOCAL = {
    "socket.__new__",
    "os.listdir",
    "os.scandir",
    "os.walk",
    "os.fwalk",
    "os.putenv",
    "os.unsetenv",
    "os.chdir",
}
_OUTSIDE = (
    "os.", "socket.", "subprocess.", "shutil.", "ctypes.", "sqlite3.", "urllib.", "http.",
    "smtplib.", "ftplib.", "poplib.", "imaplib.", "webbrowser.", "pty.", "syslog.", "signal.",
)  # fmt: skip
_samples = {
    "str": "a", "int": 3, "float": 1.5, "bool": True, "bytes": b"a", "list": [], "tuple": (),
    "dict": {}, "set": set(), "frozenset": frozenset(), "complex": 1j, "range": range(2),
    "Path": pathlib.Path("a"), "Decimal": decimal.Decimal("1.5"), "UUID": uuid.UUID(int=1),
    "Fraction": fractions.Fraction(1, 2), "timedelta": datetime.timedelta(1),
    "datetime": datetime.datetime(2020, 2, 29), "date": datetime.date(2020, 2, 29),
    "bytearray": bytearray(b"a"), "None": None, "callable": len,
}  # fmt: skip
_tool = None
_end = None
_forked = False  # in one of the forks
_refused = False
_lock = None  # asks the kernel to refuse
_code = None  # that of the function
_free = {}  # name -> value, from the function around it
_twins = {}  # code with the piece -> code without it
_changes_too = []  # function, its code with the piece, and without it
_seen = []  # the arguments of the calls so far
_kinds = set()
_result = {"tried": 0, "same": 0, "example": None}
_weak = None  # an example in which only the error is another


def prepare(twins, changes):
    """`twins`: the code of the function, with the piece -> without it. `changes`: all others."""
    _twins.update(twins)
    _changes_too.extend(changes)


def start():
    """Wait for a call."""
    global _tool
    monitoring = sys.monitoring
    _tool = next((tool for tool in (3, 4) if monitoring.get_tool(tool) is None), None)
    if _tool is None:
        return
    watch._work = os.path.dirname(overlay.spec["out"])
    _make_lock()
    monitoring.use_tool_id(_tool, "zavorra probe")
    monitoring.register_callback(_tool, monitoring.events.PY_START, _on_start)
    for code in _twins:
        monitoring.set_local_events(_tool, code, monitoring.events.PY_START)
    monitoring.restart_events()
    sys.addaudithook(_on_audit)


def found():
    if _result["example"] is None:
        _result["example"] = _weak
    return _result


def _on_start(code, offset):
    global _code, _free, _end
    if _forked or threading.current_thread() is not threading.main_thread():
        return None
    if code not in _twins or code.co_flags & 0x200:  # an asynchronous generator
        return sys.monitoring.DISABLE
    frame = sys._getframe(1)
    _code = code
    _free = {name: frame.f_locals[name] for name in code.co_freevars if name in frame.f_locals}
    given = _arguments(code, frame.f_locals)
    kind = tuple(type(value) for value in given.values())
    if kind in _kinds and len(_seen) >= 1 and len(_kinds) < CALLS and len(_seen) < 20:
        _seen.append(given)
        return None
    _kinds.add(kind)
    if _end is None:
        _end = time.monotonic() + overlay.spec["probe"]["seconds"]
        # The limit of the test does not count on all these forks.
        signal.setitimer(signal.ITIMER_PROF, 0)
        overlay.limit_time(time.process_time() + 60)
    try:
        _try_others(code, given, frame.f_globals)
    except OSError:  # no more processes, or files
        _finish()
    _seen.append(given)
    if len(_kinds) >= CALLS or _is_over():
        _finish()
    return None


def _is_over():
    good = _result["example"] is not None
    return good or time.monotonic() > _end or _result["tried"] >= ENOUGH


def _finish():
    """Nothing else is needed from this process."""
    out = overlay.spec["out"]
    with open(out + ".part", "w", encoding="utf-8") as f:
        json.dump({"probe": found()}, f)
    os.replace(out + ".part", out)
    os._exit(0)


def _arguments(code, values):
    count = code.co_argcount + code.co_kwonlyargcount
    count += bool(code.co_flags & 4) + bool(code.co_flags & 8)
    return {name: values[name] for name in code.co_varnames[:count] if name in values}


def _try_others(code, given, everywhere):
    global _weak
    for changes in _changes(code, given, everywhere):
        if _is_over():
            return
        _result["tried"] += 1
        before = _outcome(0, given, changes, everywhere)
        if before is None or before["how"] == "never ends":
            continue
        after = _outcome(1, given, changes, everywhere)
        if after is None:
            continue
        if not _differ(before, after):
            _result["same"] += before["how"] != "raises" and not before["unclear"]
            continue
        only_error = False
        if before["how"] == "raises":
            if not before["explicit"] and before["text"] in _WRONG_USE:
                continue  # it was not made for this
            only_error = after["how"] == "raises"
            if only_error and (_weak is not None or not before["explicit"]):
                continue
        # Not by chance?
        if _differ(before, _outcome(0, given, changes, everywhere) or {}):
            continue
        if _differ(after, _outcome(1, given, changes, everywhere) or {}):
            continue
        example = {
            "call": ", ".join(f"{name} = {text}" for name, text, _ in changes) or AS_IT_IS,
            "with": _say(before, after),
            "without": _say(after, before, "another "),
            "only_error": only_error,
        }
        if only_error:
            _weak = example
        else:
            _result["example"] = example


def _differ(one, other):
    if one.get("how") != other.get("how"):
        return True
    if one["how"] == "raises":  # the same error with other words is the same
        return one["text"] != other["text"]
    return any(one[key] != other[key] for key in ("text", "result", "left", "printed"))


def _say(this, that, another=""):
    how = this["how"]
    if how != that["how"] or this["text"] != that["text"]:
        return f"{how} {this['text']}".strip()
    if this["result"] != that["result"]:
        return f"{how} {another}{this['text']}"
    names = this["left"].keys() | that["left"].keys()
    names = [name for name in names if this["left"].get(name) != that["left"].get(name)]
    if not names:
        return "prints something else" if another else "prints something"
    name = min(names, key=lambda name: ("." not in name, len(name), name))
    return f"leaves another {name}" if another else f"leaves one {name}"


def _changes(code, given, everywhere):
    """What to call it with: each time some names, how to write them, and how to set them."""
    yield []
    spec = overlay.spec["probe"]
    words = set(spec["words"])
    named = [everywhere[word] for word in sorted(words & everywhere.keys())]
    constants = [each for each in named if type(each) in _plain] + spec["constants"]
    samples = [_samples[word] for word in _samples if word in words]
    if words & {"Exception", "BaseException", "RuntimeError"}:
        samples.append(_Broken())
    is_method = "." in code.co_qualname and next(iter(given), "") in ("self", "cls", "mcs")
    ways = []  # for each name, all that it could be
    for n, (name, value) in enumerate(given.items()):
        if not (n == 0 and is_method):
            others = [seen[name] for seen in _seen if name in seen and type(seen[name]) in _simple]
            others += _parts(each for other, each in given.items() if other != name)
            values = list(_values(value, constants, samples, others))
            ways.append((name in words, [_argument(name, each) for each in values]))
        ways.extend(_attributes(name, value, constants, samples, words))
    for name in words & everywhere.keys():
        value = everywhere[name]
        if type(value) in _plain and name in code.co_names:
            values = list(_values(value, spec["constants"], [], []))[:6]
            ways.append((False, [_global(name, each, everywhere) for each in values]))
    likely = [way for is_likely, way in ways if is_likely]
    rest = [way for is_likely, way in ways if not is_likely]
    for some in (likely, rest):
        for n in range(max(map(len, some), default=0)):
            for way in some:
                if n < len(way):
                    yield [way[n]]
    draw = random.Random(0)
    every = [way for way in likely + rest if way]
    if len(every) > 1:
        for _ in range(ENOUGH):
            yield [draw.choice(way) for way in draw.sample(every, min(len(every), 2))]


class _Broken:
    """Something that cannot be used in any way."""

    def _raise(self, *args):
        raise RuntimeError("broken")

    __str__ = __repr__ = __len__ = __iter__ = __bool__ = __int__ = __float__ = _raise
    __eq__ = __lt__ = __gt__ = __le__ = __ge__ = __add__ = __contains__ = __getitem__ = _raise
    __hash__ = object.__hash__


_plain = {bool, int, float, str}
_simple = {
    bool, int, float, complex, str, bytes, type(None), list, tuple, dict, set, frozenset,
}  # fmt: skip


def _parts(values):
    """What the other arguments hold: a name of a column among the names of all, perhaps."""
    parts = []
    for value in values:
        if type(value) in (list, tuple, dict, set):
            parts.extend(list(value)[:3])
        elif type(value) in (str, int):
            parts.append(value)
    return [part for part in parts if type(part) in (str, int)][:4]


def _argument(name, value):
    def change(arguments):
        arguments[name] = value

    return name, _write(value), change


def _attribute(name, owner, attribute, value):
    def change(arguments):
        object.__setattr__(arguments[name], attribute, value)

    private = f"_{type(owner).__name__.lstrip('_')}__"
    shown = attribute.replace(private, "__", 1) if attribute.startswith(private) else attribute
    return f"{name}.{shown}", _write(value), change


def _global(name, value, everywhere):
    def change(arguments):
        everywhere[name] = value

    return name, _write(value), change


def _write(value):
    try:
        text = "an object that raises errors" if type(value) is _Broken else repr(value)
    except Exception:
        text = type(value).__qualname__
    if type(value).__name__.endswith("_iterator"):
        text = "an iterator"
    elif text.startswith("<") and text.endswith(">"):
        text = f"a {type(value).__qualname__}"
    return text if len(text) <= 40 else text[:39] + "…"


def _attributes(name, value, constants, samples, words):
    if type(value) in _simple or isinstance(value, (type, types.ModuleType, enum.Enum)):
        return
    for attribute, held in list((watch._attributes(value) or {}).items())[:40]:
        if type(held) in _simple and isinstance(attribute, str) and attribute[-2:] != "__":
            likely = attribute in words
            values = list(_values(held, constants, samples, []))[: 30 if likely else 12]
            yield likely, [_attribute(name, value, attribute, each) for each in values]


def _values(value, constants, samples, others):
    """Other values for something that is `value` now, the most telling ones first."""
    kind = type(value)
    fitting = [each for each in constants if type(each) is kind or value is None]
    seen = set()
    for each in _some(value, kind, fitting, constants, samples, others):
        try:
            key = (type(each), repr(each))
        except Exception:
            key = (type(each), id(each))
        if key not in seen and key != (kind, repr(value) if kind in _simple else None):
            seen.add(key)
            yield each


def _some(value, kind, fitting, constants, samples, others):
    # Those that are messages come last: nobody calls a function with one.
    yield from [each for each in fitting if str(each).count(" ") < 2][:8]
    if kind is bool:
        yield not value
    elif kind is int:
        yield from (0, -1, 1, value + 1, value - 1)
        yield from (near for each in fitting[:4] for near in (each + 1, each - 1))
        yield from (1000, -value, 2)
    elif kind is float:
        yield from (0.0, -value, value + 0.5, 1.0, -1.0, float("inf"), float("nan"))
    elif kind is str:
        yield from ("", " ", value + " ", " " + value, value[:-1], value[1:], value.upper())
        yield from (value.lower(), value + value, value + "\n", "é", "\ud800", "0", "a b", "-1")
        yield from (each for text in fitting[:4] for each in (value + text, text + value))
    elif kind is bytes:
        yield from (b"", value + b"\0", value[:-1], b"\xff")
    elif kind in (list, tuple):
        yield from (kind(), value[:1], value[:-1], value + value, value[::-1])
        yield tuple(value) if kind is list else list(value)
        for n, each in enumerate(value[:2]):
            for other in list(_values(each, constants, samples, []))[:6]:
                yield kind([*value[:n], other, *value[n + 1 :]])
        yield iter(value)
        yield kind([None])
        yield from (kind([*value, each]) for each in constants[:4])
    elif kind in (set, frozenset):
        yield from (kind(), kind(list(value)[1:]))
        yield from (kind([*value, each]) for each in constants[:4])
    elif kind is dict:
        yield {}
        keys = sorted(value, key=lambda key: key not in constants)[:6]
        for key in keys:
            yield {each: held for each, held in value.items() if each != key}
        for key in keys[:4]:
            for other in list(_values(value[key], constants, samples, []))[:6]:
                yield value | {key: other}
        for key in constants[:4]:
            if isinstance(key, str) and key not in value:
                yield from (value | {key: each} for each in ("", None, 1, "a", [], True))
    elif isinstance(value, enum.Enum):
        yield from (each for each in list(kind)[:6] if each is not value)
    elif isinstance(value, datetime.date):
        yield from (value + datetime.timedelta(1), value - datetime.timedelta(1))
        yield value.replace(year=1970)
    yield None
    yield from others[:8]
    yield from samples
    if value is None:
        yield from (0, 1, "", "a", [], {}, True, False)
    yield from fitting[:8]


def _outcome(version, given, changes, everywhere):
    """Call the function in a fork. None: nothing can be said about it."""
    reads, writes = os.pipe()
    child = _fork()
    if not child:
        try:
            os.close(reads)
            _run(version, given, changes, everywhere, writes)
        finally:
            os._exit(1)
    os.close(writes)
    parts = []
    try:
        limit = time.monotonic() + SECONDS + 0.5
        while (left := limit - time.monotonic()) > 0 and select.select([reads], [], [], left)[0]:
            part = os.read(reads, 1 << 16)
            if not part:
                break
            parts.append(part)
        else:
            os.kill(child, signal.SIGKILL)
    finally:
        os.close(reads)
        _, status = os.waitpid(child, 0)
    if parts:
        try:
            return json.loads(b"".join(parts))
        except ValueError:
            return None
    ended_by = os.WTERMSIG(status) if os.WIFSIGNALED(status) else 0
    if ended_by in (signal.SIGPROF, signal.SIGVTALRM):  # it was busy all the time
        nothing = {"text": "", "result": "", "left": {}, "printed": "", "unclear": True}
        nothing["explicit"] = False
        return {"how": "never ends", **nothing}
    return None


def _fork():
    import zavorra_server

    return zavorra_server._fork()


def _run(version, given, changes, everywhere, writes):
    global _forked
    if _lock is not None:
        _lock()  # before Python refuses anything: that would include this
    _forked = True
    for each in (signal.SIGPROF, signal.SIGALRM, signal.SIGINT, signal.SIGTERM):
        signal.signal(each, signal.SIG_DFL)
    signal.setitimer(signal.ITIMER_PROF, SECONDS / 2)
    signal.setitimer(signal.ITIMER_REAL, SECONDS)
    _cut_off(writes)
    printed = io.StringIO()
    sys.stdout = sys.stderr = printed
    for function, *codes in _changes_too:
        function.__code__ = codes[version]
    code = _twins[_code] if version else _code
    cells = [
        types.CellType(_free[name]) if name in _free else types.CellType()
        for name in code.co_freevars
    ]
    function = types.FunctionType(code, everywhere, code.co_name, None, tuple(cells))
    arguments = dict(given)
    for _, _, change in changes:
        change(arguments)
    how, value = "returns", None
    try:
        value = _call(function, code, arguments)
        if isinstance(value, types.GeneratorType) and code.co_flags & 0x20:
            how, value = "yields", [each for each, _ in zip(value, range(VALUES), strict=False)]
        elif isinstance(value, types.CoroutineType) and code.co_flags & 0x80:
            import asyncio

            asyncio._set_running_loop(None)  # that of the test is not in this process
            value = asyncio.run(value)
    except Exception as error:
        how, value = "raises", error
    if _refused:
        return
    result, unclear = watch._digest([value])
    left = {}
    names = {*_code.co_names, *_twins[_code].co_names}
    here = arguments | {
        name: everywhere[name] for name in names if type(everywhere.get(name, len)) in _simple
    }
    for name, held in here.items():
        left[name], unclear_too = watch._digest([held])
        unclear = unclear or unclear_too
        for attribute, each in (watch._attributes(held) or {}).items():
            left[f"{name}.{attribute}"] = watch._digest([each])[0]
    outcome = {
        "how": how, "text": watch._short(value), "result": result, "left": left,
        "printed": watch._digest([printed.getvalue()])[0], "unclear": unclear,
        "explicit": how == "raises" and _is_explicit(value),
    }  # fmt: skip
    data = json.dumps(outcome).encode()
    while data:
        data = data[os.write(writes, data) :]
    os._exit(0)


def _is_explicit(error):
    """Whether the function itself raised it, with `raise`."""
    trace = error.__traceback__
    while trace.tb_next is not None:
        trace = trace.tb_next
    code = trace.tb_frame.f_code
    return code in (_code, _twins[_code]) and code.co_code[trace.tb_lasti] == _RAISES


def _call(function, code, arguments):
    names = code.co_varnames
    plain = names[: code.co_argcount]
    after = code.co_argcount + code.co_kwonlyargcount
    by_name = {name: arguments[name] for name in names[code.co_argcount : after]}
    more = ()
    if code.co_flags & 4:
        more = arguments[names[after]] or ()
        after += 1
    if code.co_flags & 8:
        by_name |= arguments[names[after]] or {}
    return function(*(arguments[name] for name in plain), *more, **by_name)


def _cut_off(keep):
    """Turn all that can be written to into nothing: files and connections of the test."""
    nothing = os.open(os.devnull, os.O_RDWR)
    folder = "/proc/self/fd" if os.path.isdir("/proc/self/fd") else "/dev/fd"
    for name in os.listdir(folder):
        number = int(name)
        if number in (keep, nothing):
            continue
        try:
            if fcntl.fcntl(number, fcntl.F_GETFL) & (os.O_WRONLY | os.O_RDWR):
                os.dup2(nothing, number)
        except OSError:
            continue


def _make_lock():
    """Landlock, which is in Linux since 5.13: any process can give up rights, for ever."""
    global _lock
    if sys.platform != "linux":
        return
    try:
        import ctypes

        libc = ctypes.CDLL(None)
        prctl, syscall = libc.prctl, libc.syscall
        create, add, restrict = (ctypes.c_long(number) for number in (444, 445, 446))
        version = syscall(create, None, ctypes.c_size_t(0), 1)
        if version < 1:
            return
        cut = (version >= 3) << 14  # to cut a file short
        # To write, make, remove or start any file; TCP; to send signals to other processes.
        asked = struct.pack("QQQ", 0x1FF3 | cut, 3 * (version >= 4), 3 * (version >= 6))
        size = 24 if version >= 6 else 16 if version >= 4 else 8
        rules = syscall(create, asked, ctypes.c_size_t(size), 0)
        nothing = os.open(os.devnull, os.O_PATH)
        syscall(add, rules, 1, struct.pack("=Qi", 2 | cut, nothing), 0)
        os.close(nothing)
    except (ImportError, OSError, AttributeError):
        return

    def lock():
        prctl(38, 1, 0, 0, 0)  # no more rights from programs either: the kernel wants that
        syscall(restrict, rules, 0)

    _lock = lock


class _Refused(BaseException):
    pass


def _on_audit(event, args):
    global _refused
    if _forked and not _is_harmless(event, args):
        _refused = True
        raise _Refused(event)


def _is_harmless(event, args):
    if event == "open":
        path, mode, flags = args
        writes = os.O_WRONLY | os.O_RDWR | os.O_CREAT
        return path == os.devnull or not (set(mode or "") & set("wax+") or (flags or 0) & writes)
    if event.startswith("sqlite3."):
        return event != "sqlite3.connect" or args[0] == ":memory:"
    return event in _LOCAL or not event.startswith(_OUTSIDE)
