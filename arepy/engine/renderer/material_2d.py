"""Reusable bindings for a borrowed 2D shader."""

from collections.abc import Iterator
from contextlib import contextmanager

import numpy as np

from . import ArepyShader, ShaderValue
from . import ShaderUniformType as U
from .renderer_2d import Renderer2D


class Material2D:
    """Retain uniform values across draws. The caller owns the shader and textures."""

    def __init__(self, shader: ArepyShader):
        self.shader = shader
        self._values = {}
        self._arrays = {}

    def set(self, name: str, kind: U, value: ShaderValue) -> None:
        self._arrays.pop(name, None)
        if isinstance(value, (list, tuple, np.ndarray)):
            value = tuple(value)
        self._values[name] = (kind, value)

    def set_array(self, name: str, kind: U, values) -> None:
        """Store an independent snapshot of a nonempty array of scalar or vector rows."""
        if kind in (U.SAMPLER2D, U.MAT4):
            raise ValueError("Only scalar and vector arrays are supported")
        width = (kind.value % 4) + 1
        dtype = np.float32 if kind.value < U.INT.value else np.int32
        data = np.asarray(values, dtype=dtype)
        if data.ndim == 1 and width == 1:
            data = data[:, None]
        if data.ndim != 2 or data.shape[1] != width or not len(data):
            raise ValueError(f"Expected nonempty rows of {width} values")
        self._values.pop(name, None)
        previous = self._arrays.get(name)
        if (
            previous is not None
            and previous[0] == kind
            and np.array_equal(previous[1], data)
        ):
            return
        self._arrays[name] = (kind, data.copy(order="C"))

    @contextmanager
    def bind(self, renderer: Renderer2D) -> Iterator[None]:
        """Bind once around consecutive draws. Restore the default shader on exit."""
        shader = self.shader
        cache = shader._material_values
        renderer.begin_shader_mode(shader)
        try:
            for name, binding in self._values.items():
                kind, value = binding
                # Raylib resets auxiliary texture units when flushing a batch.
                cached = cache.get(name)
                if (
                    kind is U.SAMPLER2D
                    or cached is None
                    or cached[0] != kind
                    or isinstance(cached[1], np.ndarray)
                    or cached[1] != value
                ):
                    renderer.set_shader_value(shader, kind, name, value)
                    if kind is not U.SAMPLER2D:
                        cache[name] = binding
            for name, binding in self._arrays.items():
                if cache.get(name) is not binding:
                    kind, values = binding
                    renderer.set_shader_array(shader, kind, name, values)
                    cache[name] = binding
            yield
        finally:
            renderer.end_shader_mode()
