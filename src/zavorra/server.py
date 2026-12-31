"""The other end of `inject/zavorra_server.py`: a pytest process that forks for each try."""

from __future__ import annotations

import contextlib
import json
import os
import queue
import select
import signal
import subprocess
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

AVAILABLE = hasattr(os, "fork")


class Server:
    """Up to `jobs` tries at a time. What it cannot do is left to a process of its own."""

    def __init__(
        self, command: Sequence[str], directory: Path, env: Mapping[str, str],
        spec: dict[str, Any], work: Path, jobs: int,
    ) -> None:  # fmt: skip
        self.missing: frozenset[str] = frozenset()  # tests that it did not find
        self._channels: queue.SimpleQueue[_Channel] = queue.SimpleQueue()
        self._all: list[_Channel] = []
        theirs: list[list[int]] = []
        for _ in range(jobs):
            their_in, our_out = os.pipe()
            our_in, their_out = os.pipe()
            theirs.append([their_in, their_out])
            self._all.append(_Channel(our_in, our_out))
        path = work / "spec.json"
        path.write_text(json.dumps({**spec, "serve": theirs}), encoding="utf-8")
        ends = [end for channel in theirs for end in channel]
        with (work / "log").open("wb") as log:
            self._process = subprocess.Popen(
                command, cwd=directory, env={**env, "ZAVORRA_SPEC": str(path)}, pass_fds=ends,
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True,
            )  # fmt: skip
        for end in ends:
            os.close(end)
        self._lock = threading.Lock()
        self._closed = False

    def ready(self, timeout: float) -> bool:
        end = time.monotonic() + timeout
        for channel in self._all:
            answer = channel.read(end - time.monotonic())
            if answer is None or not answer.get("ready"):
                return False
            self.missing = frozenset(answer["missing"])
            self._channels.put(channel)
        return True

    def ask(self, spec: Path, timeout: float) -> str:
        """Run a try. "ended", "timeout", "unfit" or "invalid" (nothing ran),
        "fit" (only asked) or "lost".
        """
        channel = self._channels.get()
        try:
            return channel.ask(spec, timeout)
        except OSError:
            return "lost"
        finally:
            self._channels.put(channel)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
        for channel in self._all:
            channel.kill()
        for channel in self._all:
            channel.close()
        try:  # it may have something of its own to clean up
            self._process.wait(5)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(self._process.pid, signal.SIGKILL)
            self._process.wait()

    def interrupt(self) -> None:
        """End the tries that run now, from another thread."""
        for channel in self._all:
            channel.kill()

    def kill(self) -> None:
        """End everything now, from another thread."""
        self.interrupt()
        with contextlib.suppress(ProcessLookupError):
            os.killpg(self._process.pid, signal.SIGKILL)


class _Channel:
    def __init__(self, answers: int, requests: int) -> None:
        self._answers = answers
        self._requests = requests
        self._read = b""
        self._child: int | None = None
        self._lost = False

    def ask(self, spec: Path, timeout: float) -> str:
        if self._lost:
            return "lost"
        os.write(self._requests, f"{spec}\n".encode())
        end = time.monotonic() + timeout + 30  # the server ends what takes too long
        while True:
            answer = self.read(end - time.monotonic())
            if answer is None:
                self.kill()
                self._lost = True  # an answer that comes later would be for another try
                return "lost"
            if "child" in answer:
                self._child = answer["child"]
            if "done" in answer:
                self._child = None
                done: str = answer["done"]
                return done

    def read(self, timeout: float) -> dict[str, Any] | None:
        end = time.monotonic() + timeout
        while b"\n" not in self._read:
            ready, _, _ = select.select([self._answers], [], [], max(0.0, end - time.monotonic()))
            more = os.read(self._answers, 65536) if ready else b""
            if not more:
                return None
            self._read += more
        line, self._read = self._read.split(b"\n", 1)
        answer: dict[str, Any] = json.loads(line)
        return answer

    def kill(self) -> None:
        if (child := self._child) is not None:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(child, signal.SIGKILL)

    def close(self) -> None:
        for end in (self._answers, self._requests):
            with contextlib.suppress(OSError):
                os.close(end)
