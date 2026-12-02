"""EventBus：SSE 事件总线，环形队列 500 条 + 按 project_id 过滤。"""
from __future__ import annotations

import asyncio
import itertools
from collections import deque
from dataclasses import dataclass, field
from typing import AsyncIterator


@dataclass
class Event:
    seq: int
    type: str
    data: dict
    project_id: str | None = None


class EventBus:
    CAPACITY = 500

    def __init__(self):
        self._seq = itertools.count(1)
        self._history: deque[Event] = deque(maxlen=self.CAPACITY)
        self._subscribers: dict[str | None, set[asyncio.Queue]] = {}

    def publish(self, event_type: str, data: dict, project_id: str | None = None) -> Event:
        ev = Event(next(self._seq), event_type, data, project_id)
        self._history.append(ev)
        for key in (None, project_id):
            for q in self._subscribers.get(key, set()):
                try:
                    q.put_nowait(ev)
                except asyncio.QueueFull:
                    pass
        return ev

    def subscribe(self, project_id: str | None = None, since_seq: int = 0) -> "Subscription":
        q: asyncio.Queue = asyncio.Queue(maxsize=self.CAPACITY)
        self._subscribers.setdefault(project_id, set()).add(q)
        return Subscription(self, q, project_id, since_seq)

    def unsubscribe(self, q: asyncio.Queue, project_id: str | None) -> None:
        subs = self._subscribers.get(project_id, set())
        subs.discard(q)
        if not subs:
            self._subscribers.pop(project_id, None)

    def replay(self, since_seq: int, project_id: str | None) -> list[Event]:
        return [e for e in self._history
                if e.seq > since_seq and (project_id is None or e.project_id in (None, project_id))]


class Subscription:
    def __init__(self, bus: EventBus, q: asyncio.Queue, project_id: str | None, since_seq: int):
        self.bus = bus
        self.q = q
        self.project_id = project_id
        self.since_seq = since_seq
        self._replayed = False

    async def events(self) -> AsyncIterator[Event]:
        for ev in self.bus.replay(self.since_seq, self.project_id):
            yield ev
        self._replayed = True
        try:
            while True:
                yield await self.q.get()
        finally:
            self.bus.unsubscribe(self.q, self.project_id)


bus = EventBus()
