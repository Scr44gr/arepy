from unittest.mock import Mock

import numpy as np
import pytest

from arepy import ArepyTexture, Color, ParticleSystem2D
from arepy.engine import particles


def run_pool(backend):
    pool = ParticleSystem2D(4, gravity=(2.0, -4.0), backend=backend)
    pool.emit((1, 1), (0, 1), 0.2)
    pool.emit((2, 3), (1, 3), 2)
    pool.emit((3, 4), (1, 0), 0.5)
    assert pool.emit((4, 5), (2, 0), 1, count=10) == 1 and pool.dropped == 9
    pool.update(0.5)
    np.testing.assert_allclose(
        pool.active, [[2.75, 5.25], [4.0, 4.5], [2.0, 3.0], [1.0, -2.0], [1.5, 0.5]]
    )
    pool.emit((0, 0), (1, 1), 2, count=2)
    pool.update(0.5)
    assert pool.count == 3
    return pool.active.copy()


def test_numpy_and_fallback(monkeypatch):
    expected = run_pool("numpy")
    monkeypatch.setattr(particles, "_advance", None)
    np.testing.assert_array_equal(run_pool("auto"), expected)
    with pytest.raises(RuntimeError):
        ParticleSystem2D(3, backend="rust")


@pytest.mark.skipif(particles._advance is None, reason="native particles unavailable")
def test_native_matches_numpy_and_checks_input():
    np.testing.assert_array_equal(run_pool("rust"), run_pool("numpy"))
    for data in (np.empty((4, 5)), np.empty((5, 1)), np.empty((5, 8))[:, ::2]):
        with pytest.raises(ValueError):
            particles._advance(data, 2, 0.1, 0.0, 0.0)


def test_pool_draw_and_reuse():
    pool = ParticleSystem2D(100)
    renderer = Mock()
    sprite = ArepyTexture(1, (1, 1))
    white = Color(255, 255, 255, 255)
    pool.emit((10, 20), (0, 0), 1, count=5)
    pool.draw(renderer, sprite, 4, white)
    if particles._advance is None:
        assert renderer.draw_texture_ex.call_count == 5
    else:
        renderer.draw_texture_batch.assert_called_once()
        np.testing.assert_array_equal(
            renderer.draw_texture_batch.call_args.args[2], [10] * 5
        )
    pool.clear()
    assert pool.count == pool.dropped == 0
    with pytest.raises(ValueError):
        pool.update(-1)
