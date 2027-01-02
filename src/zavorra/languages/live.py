"""A check that stays there and answers again and again, such as the one of types."""

from __future__ import annotations

import contextlib
import json
import queue
import subprocess
import threading
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any


class Live:
    def __init__(self, command: Sequence[str], directory: Path) -> None:
        self.seconds = 0.0  # that the last answer took
        self._lock = threading.Lock()
        self._answers: queue.SimpleQueue[str] = queue.SimpleQueue()
        self._process = subprocess.Popen(
            command, cwd=directory, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, start_new_session=True,
        )  # fmt: skip
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self._process.stdout is not None
        for line in self._process.stdout:
            self._answers.put(line.decode(errors="replace"))
        self._answers.put("")

    def ask(self, sources: Mapping[Path, str], timeout: float | None) -> Counter[str] | None:
        """The errors with these files in place of those on disk, or None if it is no more."""
        asked = json.dumps({str(path): source for path, source in sources.items()})
        answer = self.tell(asked, timeout)
        return None if answer is None else Counter(answer)

    def tell(self, line: str, timeout: float | None) -> Any:
        """What it answers to a line, or None if it is no more."""
        with self._lock:
            started = time.monotonic()
            try:
                assert self._process.stdin is not None
                self._process.stdin.write(line.encode() + b"\n")
                self._process.stdin.flush()
                found = json.loads(self._answers.get(timeout=timeout))
            except (OSError, ValueError, queue.Empty):
                self.close()
                return None
            self.seconds = time.monotonic() - started
            return found

    def close(self) -> None:
        self._process.kill()
        with contextlib.suppress(OSError):
            assert self._process.stdin is not None
            self._process.stdin.close()
        self._process.wait()
