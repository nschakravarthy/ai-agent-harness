# src/harness/retry.py
"""Retry a stream, but only before it has said anything.

The rule that shapes this whole module: **once an event has been yielded,
the attempt is no longer retryable.** Text has reached the user's screen. A
second attempt would start a second answer underneath the first, and the
two would not agree. So `started` is checked before `retryable` — a
retryable error that arrives mid-stream is re-raised anyway.

That is the honest limit of transparent retry on a streaming transport.
Recovering from a mid-stream failure means starting the turn over, which
only the caller can decide to do.
"""
from __future__ import annotations

import asyncio
import random
from collections.abc import AsyncIterator, Callable
from typing import TypeVar

from pydantic import BaseModel, ConfigDict, Field

from harness.errors import HarnessError

T = TypeVar("T")


class RetryPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    #: Total attempts, not retries. 3 means one try and two more.
    max_attempts: int = Field(default=3, ge=1)
    base_delay: float = Field(default=0.5, gt=0)
    max_delay: float = Field(default=8.0, gt=0)
    #: Jitter is not politeness. Without it, every request that failed in
    #: the same second retries in the same later second, and the overloaded
    #: provider gets the same spike again — a thundering herd we caused.
    jitter: bool = True

    def delay(self, attempt: int) -> float:
        """Seconds to wait before `attempt` (0-based), capped and jittered."""
        raw = min(self.base_delay * (2 ** attempt), self.max_delay)
        if not self.jitter:
            return raw
        # Full jitter: anywhere in [0, raw]. Spreads retries across the
        # whole window rather than clustering them at the end of it.
        return random.uniform(0, raw)


async def with_retry(
    make_stream: Callable[[], AsyncIterator[T]],
    policy: RetryPolicy | None = None,
    on_retry: Callable[[int, float, HarnessError], None] | None = None,
) -> AsyncIterator[T]:
    """Yield from `make_stream()`, restarting it on early retryable errors.

    `make_stream` is a factory, not a stream: a stream that failed cannot
    be rewound, so each attempt needs a fresh one.
    """
    policy = policy or RetryPolicy()
    attempt = 0

    while True:
        started = False
        try:
            async for item in make_stream():
                started = True
                yield item
            return
        except HarnessError as exc:
            last_attempt = attempt >= policy.max_attempts - 1
            # Order matters: `started` is checked first, so a retryable
            # error after the first event is still re-raised.
            if started or not exc.retryable or last_attempt:
                raise
            wait = policy.delay(attempt)
            if on_retry is not None:
                on_retry(attempt, wait, exc)
            await asyncio.sleep(wait)
            attempt += 1