from __future__ import annotations

import collections
import time
from dataclasses import dataclass
from typing import Deque, Tuple


@dataclass
class UsageEvent:
    timestamp: float
    tokens: int


class SlidingWindowLimiter:
    """Sequential RPM/TPM limiter suitable for reproducible API experiments."""

    def __init__(self, requests_per_minute: int = 0, tokens_per_minute: int = 0, min_interval: float = 0.0) -> None:
        self.rpm = max(0, int(requests_per_minute))
        self.tpm = max(0, int(tokens_per_minute))
        self.min_interval = max(0.0, float(min_interval))
        self.request_times: Deque[float] = collections.deque()
        self.token_events: Deque[UsageEvent] = collections.deque()
        self.last_request_at = 0.0

    def _prune(self, now: float) -> None:
        cutoff = now - 60.0
        while self.request_times and self.request_times[0] <= cutoff:
            self.request_times.popleft()
        while self.token_events and self.token_events[0].timestamp <= cutoff:
            self.token_events.popleft()

    def wait(self, estimated_tokens: int) -> float:
        total_slept = 0.0
        while True:
            now = time.time()
            self._prune(now)
            waits = [max(0.0, self.last_request_at + self.min_interval - now)]
            if self.rpm and len(self.request_times) >= self.rpm:
                waits.append(max(0.0, self.request_times[0] + 60.0 - now))
            if self.tpm:
                used = sum(event.tokens for event in self.token_events)
                if used + max(0, estimated_tokens) > self.tpm and self.token_events:
                    waits.append(max(0.0, self.token_events[0].timestamp + 60.0 - now))
            wait_for = max(waits)
            if wait_for <= 0.001:
                self.request_times.append(now)
                self.token_events.append(UsageEvent(now, max(0, int(estimated_tokens))))
                self.last_request_at = now
                return total_slept
            time.sleep(min(wait_for, 5.0))
            total_slept += min(wait_for, 5.0)

    def reconcile_tokens(self, estimated_tokens: int, actual_tokens: int) -> None:
        difference = int(actual_tokens) - int(estimated_tokens)
        if difference == 0:
            return
        self.token_events.append(UsageEvent(time.time(), difference))
