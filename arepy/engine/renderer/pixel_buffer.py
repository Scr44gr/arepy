"""Desktop textures with explicit, synchronous region updates."""

from operator import index

import numpy as np

from . import Color, Rect, ShaderUniformType
from .material_2d import Material2D
from .renderer_2d import Renderer2D

_PALETTE_SHADER = """#version 330
in vec2 fragTexCoord;
out vec4 finalColor;
uniform sampler2D texture0;
uniform sampler2D palette;
void main(){
    int id = int(texture(texture0,fragTexCoord).r*255.0+0.5);
    finalColor = texelFetch(palette,ivec2(id,0),0);
}
"""


class PixelBuffer:
    """An editable RGBA or indexed texture, with an optional 256-entry GPU palette."""

    def __init__(
        self,
        renderer: Renderer2D,
        width: int,
        height: int,
        *,
        indexed: bool = False,
        pixels: np.ndarray | None = None,
    ):
        if width <= 0 or height <= 0:
            raise ValueError("Pixel dimensions must be positive")
        shape = (height, width) if indexed else (height, width, 4)
        if pixels is None:
            pixels = np.zeros(shape, dtype=np.uint8)
        if (
            pixels.shape != shape
            or pixels.dtype != np.uint8
            or not pixels.flags.c_contiguous
        ):
            raise ValueError(f"Expected contiguous uint8 pixels of shape {shape}")
        self.pixels = pixels
        self.renderer = renderer
        self.indexed = indexed
        self.texture = renderer.create_pixel_texture(pixels)
        self.palette = None
        self._default = None
        self.closed = False

    def _check(self):
        if self.closed:
            raise RuntimeError("PixelBuffer is closed")

    def set_palette(self, colors) -> None:
        self._check()
        colors = np.asarray(colors, dtype=np.uint8)
        if (
            not self.indexed
            or colors.ndim != 2
            or not 1 <= len(colors) <= 256
            or colors.shape[1] not in (3, 4)
        ):
            raise ValueError("Indexed buffers require 1 to 256 RGB or RGBA rows")
        table = np.zeros((1, 256, 4), dtype=np.uint8)
        table[0, : len(colors), 3] = 255
        table[0, : len(colors), : colors.shape[1]] = colors
        if self.palette is None:
            self.palette = self.renderer.create_pixel_texture(table)
        else:
            self.renderer.update_pixel_texture(self.palette, 0, 0, table)

    def upload(self, region: tuple[int, int, int, int] | None = None) -> int:
        """Upload all pixels or (x, y, width, height). Return submitted bytes."""
        self._check()
        data = self.pixels
        x = y = 0
        if region is not None:
            x, y, w, h = map(index, region)
            if (
                min(x, y) < 0
                or min(w, h) < 1
                or x + w > data.shape[1]
                or y + h > data.shape[0]
            ):
                raise ValueError("Invalid pixel region")
            data = np.ascontiguousarray(data[y : y + h, x : x + w])
        self.renderer.update_pixel_texture(self.texture, x, y, data)
        return data.nbytes

    def draw(self, dest: Rect, material: Material2D | None = None) -> None:
        self._check()
        if self.indexed:
            if self.palette is None:
                raise ValueError("Set the palette before drawing an indexed buffer")
            if material is None:
                if self._default is None:
                    self._default = Material2D(
                        self.renderer.compile_shader(fragment_source=_PALETTE_SHADER)
                    )
                material = self._default
            material.set("palette", ShaderUniformType.SAMPLER2D, self.palette)
        if material is None:
            self._draw(dest)
        else:
            with material.bind(self.renderer):
                self._draw(dest)

    def _draw(self, dest: Rect) -> None:
        w, h = self.texture.get_size()
        self.renderer.draw_texture_ex(
            self.texture, Rect(0, 0, w, h), dest, (0, 0), 0, Color(255, 255, 255, 255)
        )

    def close(self) -> None:
        if self.closed:
            return
        if self._default is not None:
            self.renderer.unload_shader(self._default.shader)
        if self.palette is not None:
            self.renderer.unload_texture(self.palette)
        self.renderer.unload_texture(self.texture)
        self.closed = True
