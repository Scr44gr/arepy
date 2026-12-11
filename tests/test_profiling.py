import pytest

from arepy import Profiler


def test_bounded_profile_disabled_and_exception_safe(monkeypatch):
    stamps = iter([0, 9, 0, 4, 0, 3, 0, 8, 0, 1])
    monkeypatch.setattr(
        "arepy.profiling.perf_counter_ns", lambda: next(stamps) * 1_000_000
    )
    profile = Profiler(window=3, max_scopes=1)
    with profile.scope("idle"):
        pass
    assert not profile.snapshot()["scopes"]
    profile.enabled = True
    for _ in range(4):
        with profile.scope("run"):
            pass
    with pytest.raises(RuntimeError):
        with profile.scope("extra"):
            raise RuntimeError
    stats = profile.snapshot()
    assert stats["dropped_samples"] == 1
    assert stats["scopes"]["run"] == {
        "calls": 4,
        "samples": 3,
        "last_ms": 8,
        "p50_ms": 4,
        "p95_ms": 8,
        "p99_ms": 8,
    }
    profile.reset()
    assert not profile.snapshot()["scopes"]
