import asyncio
from collections import deque
from math import ceil
from time import monotonic

from fastapi import HTTPException, Request


class RateLimits:
    def __init__(self):
        self.events: dict[str, deque[float]] = {}
        self.lock = asyncio.Lock()
        self.last_cleanup = monotonic()

    async def check(self, key: str, limit: int, cost: int = 1):
        current = monotonic()
        cutoff = current - 60
        async with self.lock:
            if self.last_cleanup < cutoff:
                self.events = {
                    name: values for name, values in self.events.items()
                    if values and values[-1] > cutoff
                }
                self.last_cleanup = current
            values = self.events.setdefault(key, deque())
            while values and values[0] <= cutoff:
                values.popleft()
            if len(values) + cost > limit:
                retry = ceil(values[0] - cutoff) if values else 60
                raise HTTPException(429, "Too many requests. Try again shortly.", {"Retry-After": str(retry)})
            values.extend([current] * cost)


async def limit_ip(request: Request, action: str, count: int):
    ip = request.client.host if request.client else "unknown"
    await request.app.state.rates.check(f"{action}:{ip}", count)
