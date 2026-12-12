"""Fixed-capacity ballistic particle pools with stable compaction."""

import math
from operator import index

import numpy as np

from .renderer import ArepyTexture, Color, Rect
from .renderer.renderer_2d import Renderer2D
from .renderer.texture_atlas import (
    TextureAtlas,
    TextureAtlasCollection,
    TextureBatchGroup,
    TextureBatchLayout,
)

try:
    from ..arepy_renderer import advance_particles as _advance
except ImportError:
    _advance = None


class ParticleSystem2D:
    """Live columns contain x, y, vx, vy and time remaining in seconds."""

    def __init__(
        self,
        capacity: int,
        *,
        gravity: tuple[float, float] = (0.0, 0.0),
        backend: str = "auto",
    ):
        capacity = index(capacity)
        if capacity <= 0 or backend not in ("auto", "rust", "numpy"):
            raise ValueError(
                "Expected positive capacity and auto, rust or numpy backend"
            )
        if backend == "rust" and _advance is None:
            raise RuntimeError("Rebuild arepy_renderer to enable native particles")
        if len(gravity) != 2 or not all(map(math.isfinite, gravity)):
            raise ValueError("Gravity requires two finite values")
        self.gravity = tuple(gravity)
        self.capacity = capacity
        self.backend = (
            ("rust" if _advance is not None else "numpy")
            if backend == "auto"
            else backend
        )
        self._data = np.empty((5, capacity), dtype=np.float64)
        self.count = 0
        self.dropped = 0
        self._sprite = None

    @property
    def active(self) -> np.ndarray:
        """Borrow active rows only until the next emit, clear or update."""
        return self._data[:, : self.count]

    def clear(self) -> None:
        self.count = self.dropped = 0

    def emit(self, position, velocity, lifetime: float, *, count: int = 1) -> int:
        """Emit up to count particles. Keep existing ones on overflow."""
        count = index(count)
        if count < 0 or lifetime <= 0 or not math.isfinite(lifetime):
            raise ValueError("Expected non-negative count and positive finite lifetime")
        x, y = position
        vx, vy = velocity
        if not all(map(math.isfinite, (x, y, vx, vy))):
            raise ValueError("Expected finite position and velocity")
        n = min(count, self.capacity - self.count)
        if n:
            self._data[:, self.count : self.count + n] = np.asarray(
                (x, y, vx, vy, lifetime)
            )[:, None]
            self.count += n
        self.dropped += count - n
        return n

    def update(self, seconds: float) -> None:
        """Advance constant acceleration and retain survivors in emission order."""
        if seconds < 0 or not math.isfinite(seconds):
            raise ValueError("Expected a finite non-negative interval")
        if not self.count or seconds == 0:
            return
        if self.backend == "rust":
            self.count = _advance(self._data, self.count, seconds, *self.gravity)
            return
        data = self.active
        data[4] -= seconds
        keep = data[4] > 0
        n = int(np.count_nonzero(keep))
        if n != self.count:
            data[:, :n] = data[:, keep]
            self.count = n
        for axis, g in enumerate(self.gravity):
            dv = g * seconds
            speed = data[2 + axis, :n]
            data[axis, :n] += (speed + 0.5 * dv) * seconds
            speed += dv

    def draw(
        self, renderer: Renderer2D, texture: ArepyTexture, size: int, tint: Color
    ) -> None:
        """Draw one square per live particle using a shared sprite and tint."""
        if size <= 0:
            raise ValueError("Particle size must be positive")
        n = self.count
        if not n:
            return
        if _advance is None:
            src = Rect(0, 0, *texture.get_size())
            for x, y in self.active[:2].T:
                renderer.draw_texture_ex(
                    texture, src, Rect(x, y, size, size), (0, 0), 0, tint
                )
            return
        if (
            self._sprite is None
            or self._sprite.texture is not texture
            or self._sprite.size != size
        ):
            self._sprite = _ParticleSprite(texture, size, self.capacity)
        self._sprite.draw(renderer, self._data, n, tint)


class _ParticleSprite:
    """Reuse the engine's existing native atlas path for a single source region."""

    def __init__(self, texture: ArepyTexture, size: int, capacity: int):
        self.texture = texture
        self.size = size
        w, h = texture.get_size()
        self.atlases = TextureAtlasCollection((TextureAtlas(texture, 0, (w, h)),), {})
        self.indices = np.arange(capacity, dtype=np.int64)
        self.xy = np.zeros(capacity, dtype=np.float32)
        self.w = np.full(capacity, w, dtype=np.float32)
        self.h = np.full(capacity, h, dtype=np.float32)
        self.extent = np.full(capacity, size, dtype=np.float64)
        self.zero = np.zeros(capacity, dtype=np.float64)
        self.layout = None

    def draw(self, renderer, data, n, tint):
        if self.layout is None or len(self.layout.default_dest_width) != n:
            group = TextureBatchGroup(
                self.texture,
                self.indices[:n],
                self.xy[:n],
                self.xy[:n],
                self.w[:n],
                self.h[:n],
                True,
            )
            self.layout = TextureBatchLayout((group,), self.extent[:n], self.extent[:n])
        extent = self.layout.default_dest_width
        zero = self.zero[:n]
        renderer.draw_texture_batch(
            self.atlases,
            self.layout,
            data[0, :n],
            data[1, :n],
            extent,
            extent,
            zero,
            zero,
            zero,
            tint,
        )
