"""Keep a pytest process that has collected the tests, and fork it for each try.

Starting Python, importing the project and collecting its tests takes longer than most
tries. A fork has all that done. It gives other code to the functions that change, and
pytest goes on as if nothing had happened. When more than functions change, or a function
that changes has run already, the answer is "unfit": see `zavorra_early.py` for those.
"""

import ast
import contextlib
import gc
import json
import os
import signal
import threading
import time
import types
import warnings

import zavorra_overlay as overlay

# By the ids of code: two files can have the same function at the same line, which is equal.
_codes = {}  # -> the code
_functions = {}  # -> the functions made from it
_same = (
    "co_code", "co_names", "co_varnames", "co_freevars", "co_cellvars", "co_flags",
    "co_argcount", "co_posonlyargcount", "co_kwonlyargcount", "co_exceptiontable",
)  # fmt: skip


def serve(channels, missing=(), early=False):
    """In each fork, return what it has to do. Return None in the server, when it is over."""
    if any(not each.daemon for each in threading.enumerate()[1:]):
        return None  # a fork has none of the threads, and may wait for them for ever
    overlay.stop_noting_starts()
    for modules in overlay.compiled.values():
        for _, module in modules:
            _codes.update((id(code), code) for code in _functions_in(module))
    for each in gc.get_objects():
        if type(each) is types.FunctionType and id(each.__code__) in _codes:
            _functions.setdefault(id(each.__code__), []).append(each)
    for channel in channels:
        for end in channel:
            os.set_inheritable(end, False)
    gc.collect()
    gc.freeze()
    workers = []
    for requests, replies in channels:
        worker = _fork()
        if not worker:
            for channel in channels:
                for end in channel:
                    if end not in (requests, replies):
                        os.close(end)
            return _work(requests, replies, missing, early)
        workers.append(worker)
    for channel in channels:
        for end in channel:
            os.close(end)
    for worker in workers:
        os.waitpid(worker, 0)
    return None


def _work(requests, replies, missing, early):
    def reply(**answer):
        os.write(replies, json.dumps(answer).encode() + b"\n")

    reply(ready=True, missing=missing)
    lines = os.fdopen(requests, encoding="utf-8")
    for line in lines:
        path = line.rstrip("\n")
        try:
            with open(path, encoding="utf-8") as f:
                spec = json.load(f)
            patches = {} if early else _patches(spec["files"])
            probe = spec.get("probe")
            others = _patches(probe["files"]) if probe and patches is not None else {}
        except SyntaxError:
            reply(done="invalid")
            continue
        except Exception:
            patches = others = None
        if patches is None or others is None:
            reply(done="unfit")
            continue
        if spec.get("ask"):
            reply(done="fit")
            continue
        child = _fork()
        if not child:
            os.setsid()
            os.close(replies)
            lines.close()
            for before, after in patches.items():
                for function in _functions.get(before, ()):
                    function.__code__ = after
            if probe:
                _prepare_probe(probe, patches, others)
            if spec["watch"] and not early:
                import zavorra_watch

                for path, functions in spec["watch"]["files"].items():
                    for _, module in overlay.compiled.get(path, ()):
                        zavorra_watch.watch(module, functions)
                    for code in patches.values():
                        zavorra_watch.watch_function(code, functions)
            return spec
        reply(child=child)
        ended = _wait(child, spec["timeout"])
        _kill_all(child)
        if not ended:
            os.waitpid(child, 0)
        reply(done="ended" if ended else "timeout")
    os._exit(0)


def _prepare_probe(probe, patches, others):
    """Find the function in both versions, and what else is not the same in them."""
    import zavorra_probe

    outer = [
        code
        for _, module in overlay.compiled.get(probe["file"], ())
        for code in _functions_in(module, inside=False)
    ]
    here, there = (
        {
            code.co_qualname: code
            for each in outer
            for code in _with_inner(version.get(id(each), each))
            if code.co_firstlineno == probe["line"]
        }
        for version in (patches, others)
    )
    twins = {code: there[name] for name, code in here.items() if name in there}
    changes = [
        (function, patches.get(each, _codes[each]), others.get(each, _codes[each]))
        for each in patches.keys() | others.keys()
        for function in _functions.get(each, ())
    ]
    zavorra_probe.prepare(twins, changes)


def _fork():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # about threads: whether it works is tried at once
        return os.fork()


def _wait(child, timeout):
    end = time.monotonic() + timeout
    pause = 0.0005
    while time.monotonic() < end:
        if os.waitpid(child, os.WNOHANG)[0]:
            return True
        time.sleep(pause)
        pause = min(pause * 1.3, 0.01)
    return False


def _kill_all(child):
    try:
        os.killpg(child, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        with contextlib.suppress(ProcessLookupError):
            os.kill(child, signal.SIGKILL)


def _with_inner(code):
    return code, *_functions_in(code)


def _functions_in(code, inside=True):
    """The functions of a module and of its classes, and those `inside` functions."""
    for const in code.co_consts:
        if isinstance(const, types.CodeType):
            if const.co_flags & 1:  # CO_OPTIMIZED: a function
                yield const
            if inside or not const.co_flags & 1:
                yield from _functions_in(const, inside)


def _patches(files):
    """The id of the code of each function to change -> its new one. None: not enough."""
    patches = {}
    for path, source in files.items():
        for loader, old in overlay.compiled.get(path, ()):
            pairs = []
            new = loader.source_to_code(source, old.co_filename)
            if not _compare(old, new, pairs):
                return None
            if any(a.co_freevars != b.co_freevars for a, b in pairs):
                # `super()` went, and with it the only use of a cell that the function has.
                new = _with_cells(loader, source, old.co_filename, pairs)
                pairs = []
                if new is None or not _compare(old, new, pairs):
                    return None
            for before, after in pairs:
                if id(before) not in _functions or not _change(before, after, patches):
                    return None
    return patches


def _change(before, after, patches):
    """Whether it can still change: not what it has done already, when it has run."""
    if before.co_freevars != after.co_freevars:
        return False
    if id(before) in overlay.started:
        # A decorator, for example. The functions that it has made can still change.
        inner = []
        if not _compare(before, after, inner):
            return False
        if not all(_change(a, b, patches) for a, b in inner):
            return False
    patches[id(before)] = after
    return True


def _compare(old, new, pairs):
    """Collect the functions that differ. False: what is around them does too."""
    if any(getattr(old, name) != getattr(new, name) for name in _same):
        return False
    if len(old.co_consts) != len(new.co_consts):
        return False
    for a, b in zip(old.co_consts, new.co_consts, strict=True):
        if type(a) is not type(b):
            return False
        if isinstance(a, types.CodeType):
            if a.co_name != b.co_name or a.co_firstlineno != b.co_firstlineno:
                return False
            if a.co_flags & 1:
                if a != b:
                    pairs.append((a, b))
            elif not _compare(a, b, pairs):
                return False
        elif repr(a) != repr(b):
            return False
    return True


def _with_cells(loader, source, filename, pairs):
    lines = {b.co_firstlineno for a, b in pairs if set(a.co_freevars) - set(b.co_freevars)}
    if any(set(a.co_freevars) - set(b.co_freevars) - {"__class__"} for a, b in pairs):
        return None
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            if first in lines:
                use = ast.Expr(ast.Name("__class__", ast.Load()))
                node.body.append(ast.If(ast.Constant(False), [use], []))
    return loader.source_to_code(ast.fix_missing_locations(tree), filename)
