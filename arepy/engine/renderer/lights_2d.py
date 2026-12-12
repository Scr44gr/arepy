from collections.abc import Iterable

import numpy as np

from ...bundle.components.light_2d import Light2D
from . import Rect, ShaderUniformType
from .material_2d import Material2D


class LightBatch2D:
    """Pack visible lights into two vec4s each, in caller-defined priority order."""

    def __init__(self, capacity: int):
        if capacity <= 0:
            raise ValueError("Light capacity must be positive")
        self.capacity = capacity
        self._data = np.empty((2 * capacity, 4), dtype=np.float32)
        self.count = self.dropped = 0

    def apply(
        self, material: Material2D, lights: Iterable[Light2D], bounds: Rect
    ) -> None:
        self.count = self.dropped = 0
        right = bounds.x + bounds.width
        bottom = bounds.y + bounds.height
        for light in lights:
            x, y, r = light.x, light.y, light.radius
            if (
                not light.enabled
                or r <= 0
                or light.intensity <= 0
                or x + r < bounds.x
                or x - r > right
                or y + r < bounds.y
                or y - r > bottom
            ):
                continue
            if self.count >= self.capacity:
                self.dropped += 1
                continue
            self._data[2 * self.count] = x, y, r, light.intensity
            self._data[2 * self.count + 1] = (*light.color, 0)
            self.count += 1
        material.set("lightCount", ShaderUniformType.INT, self.count)
        if self.count:
            material.set_array(
                "lightData[0]", ShaderUniformType.VEC4, self._data[: 2 * self.count]
            )
