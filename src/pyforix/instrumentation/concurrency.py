"""Generate non-address identities without keeping threads or tasks alive."""

import asyncio
import threading
import weakref
from typing import Any


class Lanes:
    def __init__(self) -> None:
        self.thread_number = 0
        self.task_number = 0
        self.entries: dict[int, tuple[weakref.ReferenceType[Any], str]] = {}
        self.thread()

    def identity(self, obj: object, prefix: str) -> str:
        index = id(obj)
        existing = self.entries.get(index)
        if existing and existing[0]() is obj:
            return existing[1]
        if prefix == "t":
            self.thread_number += 1
            label = f"t{self.thread_number}"
        else:
            self.task_number += 1
            label = f"a{self.task_number}"
        if len(self.entries) > 1024:
            self.entries = {k: v for k, v in self.entries.items() if v[0]() is not None}
        self.entries[index] = (weakref.ref(obj), label)
        return label

    def thread(self) -> str:
        return self.identity(threading.current_thread(), "t")

    def task(self) -> str | None:
        try:
            task = asyncio.current_task()
        except RuntimeError:
            return None
        return self.identity(task, "a") if task else None
