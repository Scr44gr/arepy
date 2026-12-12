"""Opt-in wall-time measurements. Only snapshotting sorts the samples."""

from collections import deque
from contextlib import contextmanager, nullcontext
from math import ceil
from time import perf_counter_ns
from typing import ContextManager, Iterator


class Profiler:
    def __init__(
        self,
        *,
        window: int = 240,
        max_scopes: int = 512,
        reserved: tuple[str, ...] = (),
    ):
        if window < 1 or max_scopes < 1:
            raise ValueError("window and max_scopes must be positive")
        self.enabled = False
        self._window = window
        self._limit = max_scopes
        if len(set(reserved)) > max_scopes:
            raise ValueError("Too many reserved scopes")
        self._reserved = reserved
        self._samples: dict[str, deque[int]] = {}
        self._counts: dict[str, int] = {}
        self.reset()

    def reset(self) -> None:
        self._samples.clear()
        self._counts.clear()
        for name in self._reserved:
            self._samples[name] = deque(maxlen=self._window)
            self._counts[name] = 0
        self._dropped = 0

    def scope(self, name: str) -> ContextManager[None]:
        return self._measure(name) if self.enabled else nullcontext()

    @contextmanager
    def _measure(self, name: str) -> Iterator[None]:
        start = perf_counter_ns()
        try:
            yield
        finally:
            self._record(name, perf_counter_ns() - start)

    def _record(self, name: str, elapsed: int) -> None:
        samples = self._samples.get(name)
        if samples is None:
            if len(self._samples) >= self._limit:
                self._dropped += 1
                return
            samples = self._samples[name] = deque(maxlen=self._window)
            self._counts[name] = 0
        samples.append(elapsed)
        self._counts[name] += 1

    def snapshot(self) -> dict[str, object]:
        """Return nearest-rank percentiles in milliseconds and lifetime calls."""
        scopes = {}
        for name, samples in self._samples.items():
            if not samples:
                continue
            ordered = sorted(samples)
            n = len(ordered)
            scopes[name] = {
                "calls": self._counts[name],
                "samples": n,
                "last_ms": samples[-1] / 1e6,
                **{
                    f"p{p}_ms": ordered[ceil(n * p / 100) - 1] / 1e6
                    for p in (50, 95, 99)
                },
            }
        return {
            "schema": "arepy.profile.v1",
            "enabled": self.enabled,
            "window": self._window,
            "dropped_samples": self._dropped,
            "scopes": scopes,
        }
