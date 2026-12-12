from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Sequence

import numpy as np
from numpy.typing import NDArray

from ...bundle.components import Sprite
from . import ArepyTexture, Color, TextureFilter

_ffi: object | None = None
_rl: object | None = None

if TYPE_CHECKING:
    from ...asset_store import AssetStore
    from .renderer_2d import Renderer2D

Float32Array = NDArray[np.float32]
Float64Array = NDArray[np.float64]
Int64Array = NDArray[np.int64]
BatchTint = Color | NDArray[np.uint8]


def validate_batch_tint(color: BatchTint, count: int) -> BatchTint:
    """Keep per-sprite RGBA in destination order across all atlas pages."""
    if not isinstance(color, np.ndarray):
        return color
    if color.dtype != np.uint8 or color.shape != (count, 4):
        raise ValueError("Per-sprite RGBA must be a (entity_count, 4) uint8 array.")
    return np.ascontiguousarray(color)


@dataclass(frozen=True, slots=True)
class TextureAtlasRegion:
    atlas_index: int
    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class TextureAtlas:
    texture: ArepyTexture
    index: int
    size: tuple[int, int]


@dataclass(frozen=True, slots=True)
class TextureBatchGroup:
    texture: ArepyTexture
    entity_indices: Int64Array
    source_x: Float32Array
    source_y: Float32Array
    source_width: Float32Array
    source_height: Float32Array
    uses_dense_entity_order: bool = False


@dataclass(frozen=True, slots=True)
class TextureBatchLayout:
    groups: tuple[TextureBatchGroup, ...]
    default_dest_width: Float64Array
    default_dest_height: Float64Array


@dataclass(frozen=True, slots=True)
class _AtlasPlacement:
    asset_id: str
    texture: ArepyTexture
    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class _AtlasPageLayout:
    size: tuple[int, int]
    placements: tuple[_AtlasPlacement, ...]


@dataclass(slots=True)
class _LayoutCacheEntry:
    sprites: Sequence[Sprite]
    sprite_revision: int
    layout: TextureBatchLayout


@dataclass(slots=True)
class TextureAtlasCollection:
    atlases: tuple[TextureAtlas, ...]
    regions: dict[str, TextureAtlasRegion]
    _layout_cache: dict[tuple[int, int], _LayoutCacheEntry] = field(
        default_factory=dict
    )

    def get_batch_layout(self, sprites: Sequence[Sprite]) -> TextureBatchLayout:
        if not self.atlases:
            raise RuntimeError(
                "draw_texture_batch requires at least one texture atlas."
            )

        cache_key = (id(sprites), len(sprites))
        cached = self._layout_cache.get(cache_key)
        sprite_revision = Sprite.get_layout_revision()
        if (
            cached is not None
            and cached.sprites is sprites
            and cached.sprite_revision == sprite_revision
        ):
            return cached.layout

        grouped_entity_indices: dict[int, list[int]] = {}
        grouped_source_x: dict[int, list[float]] = {}
        grouped_source_y: dict[int, list[float]] = {}
        grouped_source_width: dict[int, list[float]] = {}
        grouped_source_height: dict[int, list[float]] = {}
        default_dest_width: list[float] = []
        default_dest_height: list[float] = []

        for entity_index, sprite in enumerate(sprites):
            region = self.regions.get(sprite.asset_id)
            if region is None:
                raise KeyError(
                    f"Texture atlas does not contain asset '{sprite.asset_id}'."
                )

            src_x = int(sprite.src_rect[0])
            src_y = int(sprite.src_rect[1])
            src_width = int(sprite.src_rect[2])
            src_height = int(sprite.src_rect[3])
            _validate_source_rect(
                sprite.asset_id, region, src_x, src_y, src_width, src_height
            )

            grouped_entity_indices.setdefault(region.atlas_index, []).append(
                entity_index
            )
            grouped_source_x.setdefault(region.atlas_index, []).append(
                float(region.x + src_x)
            )
            grouped_source_y.setdefault(region.atlas_index, []).append(
                float(region.y + src_y)
            )
            grouped_source_width.setdefault(region.atlas_index, []).append(
                float(src_width)
            )
            grouped_source_height.setdefault(region.atlas_index, []).append(
                float(src_height)
            )
            default_dest_width.append(float(region.width))
            default_dest_height.append(float(region.height))

        groups: list[TextureBatchGroup] = []
        for atlas in self.atlases:
            atlas_indices = grouped_entity_indices.get(atlas.index)
            if not atlas_indices:
                continue

            groups.append(
                TextureBatchGroup(
                    texture=atlas.texture,
                    entity_indices=np.asarray(atlas_indices, dtype=np.int64),
                    source_x=np.asarray(
                        grouped_source_x[atlas.index], dtype=np.float32
                    ),
                    source_y=np.asarray(
                        grouped_source_y[atlas.index], dtype=np.float32
                    ),
                    source_width=np.asarray(
                        grouped_source_width[atlas.index], dtype=np.float32
                    ),
                    source_height=np.asarray(
                        grouped_source_height[atlas.index], dtype=np.float32
                    ),
                    uses_dense_entity_order=all(
                        entity_index == dense_index
                        for dense_index, entity_index in enumerate(atlas_indices)
                    ),
                )
            )

        layout = TextureBatchLayout(
            tuple(groups),
            np.asarray(default_dest_width, dtype=np.float64),
            np.asarray(default_dest_height, dtype=np.float64),
        )
        self._layout_cache[cache_key] = _LayoutCacheEntry(
            sprites=sprites,
            sprite_revision=sprite_revision,
            layout=layout,
        )
        return layout

    def clear_layout_cache(self) -> None:
        self._layout_cache.clear()

    def unload(self, renderer: "Renderer2D") -> None:
        for atlas in self.atlases:
            renderer.unload_texture(atlas.texture)
        self.clear_layout_cache()


def build_texture_atlas(
    asset_store: "AssetStore",
    renderer: "Renderer2D",
    *,
    max_size: tuple[int, int] = (2048, 2048),
    padding: int = 1,
) -> TextureAtlasCollection:
    texture_items = list(asset_store.textures.items())
    if not texture_items:
        return TextureAtlasCollection((), {})

    page_layouts = _pack_texture_pages(
        texture_items, max_size=max_size, padding=padding
    )
    atlases: list[TextureAtlas] = []
    regions: dict[str, TextureAtlasRegion] = {}

    for atlas_index, page_layout in enumerate(page_layouts):
        atlas_texture = _build_atlas_texture(page_layout, renderer)
        atlases.append(
            TextureAtlas(
                texture=atlas_texture,
                index=atlas_index,
                size=page_layout.size,
            )
        )
        for placement in page_layout.placements:
            regions[placement.asset_id] = TextureAtlasRegion(
                atlas_index=atlas_index,
                x=placement.x,
                y=placement.y,
                width=placement.width,
                height=placement.height,
            )

    return TextureAtlasCollection(tuple(atlases), regions)


def _pack_texture_pages(
    texture_items: Sequence[tuple[str, ArepyTexture]],
    *,
    max_size: tuple[int, int],
    padding: int,
) -> tuple[_AtlasPageLayout, ...]:
    if max_size[0] <= 0 or max_size[1] <= 0:
        raise ValueError("Texture atlas max_size must be positive.")
    if padding < 0:
        raise ValueError("Texture atlas padding cannot be negative.")

    max_width, max_height = max_size
    page_layouts: list[_AtlasPageLayout] = []
    placements: list[_AtlasPlacement] = []
    cursor_x = 0
    cursor_y = 0
    row_height = 0
    used_width = 0
    used_height = 0

    def flush_page() -> None:
        nonlocal placements, cursor_x, cursor_y, row_height, used_width, used_height
        if not placements:
            return
        page_layouts.append(
            _AtlasPageLayout(
                size=(max(used_width, 1), max(used_height, 1)),
                placements=tuple(placements),
            )
        )
        placements = []
        cursor_x = 0
        cursor_y = 0
        row_height = 0
        used_width = 0
        used_height = 0

    for asset_id, texture in texture_items:
        width, height = texture.get_size()
        if width <= 0 or height <= 0:
            raise ValueError(
                f"Texture '{asset_id}' has an invalid size: {(width, height)}"
            )
        if width > max_width or height > max_height:
            raise ValueError(
                f"Texture '{asset_id}' size {(width, height)} exceeds atlas max_size {max_size}."
            )

        if cursor_x > 0 and cursor_x + width > max_width:
            cursor_x = 0
            cursor_y += row_height + padding
            row_height = 0

        if cursor_y > 0 and cursor_y + height > max_height:
            flush_page()

        if cursor_x > 0 and cursor_x + width > max_width:
            cursor_x = 0
            cursor_y += row_height + padding
            row_height = 0

        if cursor_y > 0 and cursor_y + height > max_height:
            raise ValueError(
                f"Texture '{asset_id}' could not be packed into atlas size {max_size}."
            )

        placements.append(
            _AtlasPlacement(
                asset_id=asset_id,
                texture=texture,
                x=cursor_x,
                y=cursor_y,
                width=width,
                height=height,
            )
        )
        used_width = max(used_width, cursor_x + width)
        used_height = max(used_height, cursor_y + height)
        cursor_x += width + padding
        row_height = max(row_height, height)

    flush_page()
    return tuple(page_layouts)


def _build_atlas_texture(
    page_layout: _AtlasPageLayout,
    renderer: "Renderer2D",
) -> ArepyTexture:
    ffi, rl = _raylib_modules()

    atlas_image = ffi.new(
        "Image *",
        rl.GenImageColor(page_layout.size[0], page_layout.size[1], (0, 0, 0, 0)),
    )
    try:
        for placement in page_layout.placements:
            texture_ref = _require_texture_ref(placement.texture)
            source_image = rl.LoadImageFromTexture(texture_ref)
            try:
                _draw_atlas_image(atlas_image, source_image, placement)
            finally:
                rl.UnloadImage(source_image)

        texture_ref = rl.LoadTextureFromImage(atlas_image[0])
    finally:
        rl.UnloadImage(atlas_image[0])

    atlas_texture = ArepyTexture(texture_ref.id, page_layout.size)
    atlas_texture._ref_texture = texture_ref
    renderer.set_texture_filter(atlas_texture, TextureFilter.NEAREST)
    return atlas_texture


def _draw_atlas_image(atlas_image, source_image, placement: _AtlasPlacement) -> None:
    _, rl = _raylib_modules()
    tint = _make_color(255, 255, 255, 255)
    source = _make_rectangle(0.0, 0.0, placement.width, placement.height)
    x, y = float(placement.x), float(placement.y)
    if hasattr(rl, "ImageDrawImageRec"):  # Raylib 6
        rl.ImageDrawImageRec(atlas_image, source_image, source, (x, y), tint)
    else:
        dest = _make_rectangle(x, y, placement.width, placement.height)
        rl.ImageDraw(atlas_image, source_image, source, dest, tint)


def _require_texture_ref(texture: ArepyTexture) -> object:
    if texture._ref_texture is None:
        raise RuntimeError(
            "Texture atlas building requires loaded raylib textures with a live native reference."
        )
    return texture._ref_texture


def _make_rectangle(x: float, y: float, width: int, height: int) -> object:
    ffi, _ = _raylib_modules()

    return ffi.new(
        "Rectangle *",
        (float(x), float(y), float(width), float(height)),
    )[0]


def _make_color(r: int, g: int, b: int, a: int) -> object:
    ffi, _ = _raylib_modules()

    return ffi.new("Color *", (r, g, b, a))[0]


def _raylib_modules() -> tuple[object, object]:
    global _ffi, _rl
    if _ffi is None or _rl is None:
        from raylib import ffi, rl

        _ffi = ffi
        _rl = rl
    return _ffi, _rl


def _validate_source_rect(
    asset_id: str,
    region: TextureAtlasRegion,
    src_x: int,
    src_y: int,
    src_width: int,
    src_height: int,
) -> None:
    if src_x < 0 or src_y < 0:
        raise ValueError(f"Sprite '{asset_id}' has a negative source offset.")
    if src_width <= 0 or src_height <= 0:
        raise ValueError(f"Sprite '{asset_id}' must use a positive source size.")
    if src_x + src_width > region.width or src_y + src_height > region.height:
        raise ValueError(
            f"Sprite '{asset_id}' source rect {(src_x, src_y, src_width, src_height)} exceeds atlas region {(region.width, region.height)}."
        )


__all__ = [
    "TextureAtlas",
    "TextureAtlasCollection",
    "TextureAtlasRegion",
    "TextureBatchGroup",
    "TextureBatchLayout",
    "build_texture_atlas",
]
