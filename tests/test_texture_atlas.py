import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from arepy.asset_store import AssetStore
from arepy.bundle.components import Sprite
from arepy.engine.renderer import ArepyTexture, Color
from arepy.engine.renderer.texture_atlas import (
    TextureAtlas,
    TextureAtlasCollection,
    TextureAtlasRegion,
    _pack_texture_pages,
    validate_batch_tint,
)


def _make_texture(texture_id: int, size: tuple[int, int]) -> ArepyTexture:
    return ArepyTexture(texture_id, size)


def test_batch_tint_accepts_uniform_and_packed_or_strided_per_sprite_rgba():
    color = Color(30, 40, 50, 255)
    assert validate_batch_tint(color, 2) is color
    data = np.arange(16, dtype=np.uint8).reshape(4, 4)
    assert validate_batch_tint(data, 4) is data
    packed = validate_batch_tint(data[::-2], 2)
    assert packed.flags.c_contiguous
    np.testing.assert_array_equal(packed, data[[3, 1]])
    for bad in (data[:1], data[:, :3], data.astype(float), data.ravel()):
        with pytest.raises(ValueError, match="RGBA"):
            validate_batch_tint(bad, 4)


def test_native_batch_checks_tints_before_drawing_even_for_empty_groups():
    native = pytest.importorskip("arepy.arepy_renderer")
    from arepy.engine.integrations.raylib.renderer import native_batch

    assert native_batch.SUPPORTS_RGBA
    # No vertices are submitted. This works without a window or GL context.
    indices = np.empty(0, dtype=np.int64)
    src = np.empty(0, dtype=np.float32)
    dest = np.zeros(3, dtype=np.float64)
    args = (0, 1, 1, 1, 7, indices, *([src] * 4), *([dest] * 7))
    native.draw_texture_batch(*args, (1, 2, 3, 4))
    rgba = np.zeros((3, 4), dtype=np.uint8)
    native.draw_texture_batch(*args, rgba)
    for bad in (rgba[1:], rgba[:, :3], np.asfortranarray(rgba)):
        with pytest.raises(ValueError, match="RGBA"):
            native.draw_texture_batch(*args, bad)


def test_web_batch_preserves_per_sprite_alpha_when_atlas_groups_reorder(monkeypatch):
    calls = []

    def draw(texture, packed, alpha):
        calls.append((packed.copy(), alpha))

    runtime = SimpleNamespace(drawBatchPacked=draw)
    monkeypatch.setitem(sys.modules, "js", SimpleNamespace(arepyRuntime=runtime))
    backend = runpy.run_path(
        str(Path(__file__).parents[1] / "arepy/engine/integrations/web/renderer_2d.py")
    )
    pages = tuple(TextureAtlas(_make_texture(i, (8, 8)), i, (8, 8)) for i in range(2))
    atlas = TextureAtlasCollection(
        pages, {s: TextureAtlasRegion(i, 0, 0, 8, 8) for i, s in enumerate("ab")}
    )
    layout = atlas.get_batch_layout([Sprite(s, (0, 0, 8, 8), 0) for s in "aba"])
    args = (atlas, layout, *([np.zeros(3)] * 7))
    rgba = np.zeros((3, 4), dtype=np.uint8)
    rgba[:, 3] = [80, 90, 100]
    backend["draw_texture_batch"](*args, rgba)
    backend["draw_texture_batch"](*args, Color(1, 2, 3, 117))
    assert [packed[:, 11].tolist() for packed, _ in calls[:2]] == [[80, 100], [90]]
    assert all(packed.shape[1] == 11 and alpha == 117 for packed, alpha in calls[2:])


def test_pack_texture_pages_spills_when_page_is_full() -> None:
    texture_items = [
        ("hero", _make_texture(1, (32, 32))),
        ("enemy", _make_texture(2, (40, 16))),
        ("coin", _make_texture(3, (40, 20))),
    ]

    pages = _pack_texture_pages(texture_items, max_size=(64, 64), padding=0)

    assert len(pages) == 2
    assert tuple(placement.asset_id for placement in pages[0].placements) == (
        "hero",
        "enemy",
    )
    assert tuple(placement.asset_id for placement in pages[1].placements) == ("coin",)


def test_texture_batch_layout_groups_sprites_by_atlas_and_reuses_cache() -> None:
    atlas_0 = TextureAtlas(texture=_make_texture(10, (64, 64)), index=0, size=(64, 64))
    atlas_1 = TextureAtlas(texture=_make_texture(11, (64, 64)), index=1, size=(64, 64))
    atlas_collection = TextureAtlasCollection(
        atlases=(atlas_0, atlas_1),
        regions={
            "hero": TextureAtlasRegion(atlas_index=0, x=0, y=0, width=32, height=32),
            "enemy": TextureAtlasRegion(atlas_index=1, x=8, y=4, width=16, height=16),
        },
    )
    sprites = [
        Sprite("hero", (0, 0, 16, 16), 0),
        Sprite("enemy", (0, 0, 16, 16), 0),
        Sprite("hero", (8, 8, 8, 8), 0),
    ]

    first_layout = atlas_collection.get_batch_layout(sprites)
    second_layout = atlas_collection.get_batch_layout(sprites)

    assert first_layout is second_layout
    assert len(first_layout.groups) == 2
    assert first_layout.default_dest_width.tolist() == [32.0, 16.0, 32.0]
    assert first_layout.default_dest_height.tolist() == [32.0, 16.0, 32.0]

    hero_group = first_layout.groups[0]
    enemy_group = first_layout.groups[1]

    assert hero_group.texture is atlas_0.texture
    assert hero_group.entity_indices.tolist() == [0, 2]
    assert hero_group.source_x.tolist() == [0.0, 8.0]
    assert hero_group.source_y.tolist() == [0.0, 8.0]
    assert hero_group.source_width.tolist() == [16.0, 8.0]
    assert hero_group.source_height.tolist() == [16.0, 8.0]
    assert hero_group.uses_dense_entity_order is False

    assert enemy_group.texture is atlas_1.texture
    assert enemy_group.entity_indices.tolist() == [1]
    assert enemy_group.source_x.tolist() == [8.0]
    assert enemy_group.source_y.tolist() == [4.0]


def test_texture_batch_layout_refreshes_when_sprite_frame_changes() -> None:
    atlas = TextureAtlas(texture=_make_texture(10, (64, 64)), index=0, size=(64, 64))
    atlas_collection = TextureAtlasCollection(
        atlases=(atlas,),
        regions={
            "hero": TextureAtlasRegion(atlas_index=0, x=4, y=6, width=32, height=32),
        },
    )
    sprites = [Sprite("hero", (0, 0, 16, 16), 0)]

    first_layout = atlas_collection.get_batch_layout(sprites)
    sprites[0].src_rect = (8, 12, 8, 8)
    second_layout = atlas_collection.get_batch_layout(sprites)

    assert second_layout is not first_layout
    assert second_layout.default_dest_width.tolist() == [32.0]
    assert second_layout.default_dest_height.tolist() == [32.0]
    assert second_layout.groups[0].source_x.tolist() == [12.0]
    assert second_layout.groups[0].source_y.tolist() == [18.0]
    assert second_layout.groups[0].source_width.tolist() == [8.0]
    assert second_layout.groups[0].source_height.tolist() == [8.0]
    assert second_layout.groups[0].uses_dense_entity_order is True


def test_texture_batch_layout_requires_at_least_one_atlas() -> None:
    atlas_collection = TextureAtlasCollection(atlases=(), regions={})

    with pytest.raises(RuntimeError, match="at least one texture atlas"):
        atlas_collection.get_batch_layout([Sprite("hero", (0, 0, 16, 16), 0)])


def test_asset_store_delegates_atlas_build_to_explicit_renderer_method() -> None:
    expected = TextureAtlasCollection(atlases=(), regions={})

    class Renderer:
        def build_texture_atlas(
            self,
            asset_store: AssetStore,
            *,
            max_size: tuple[int, int],
            padding: int,
        ) -> TextureAtlasCollection:
            assert max_size == (1024, 512)
            assert padding == 2
            return expected

    store = AssetStore()

    result = store.build_texture_atlas(
        Renderer(),  # type: ignore[arg-type]
        max_size=(1024, 512),
        padding=2,
    )

    assert result is expected


def test_atlas_blit_preserves_offset_and_color_without_a_window():
    from raylib import ffi, rl
    from arepy.engine.renderer.texture_atlas import _AtlasPlacement, _draw_atlas_image

    placement = _AtlasPlacement("tile", _make_texture(1, (2, 2)), 1, 2, 2, 2)
    dest = ffi.new("Image *", rl.GenImageColor(4, 4, (0, 0, 0, 0)))
    source = rl.GenImageColor(2, 2, (17, 91, 220, 255))
    try:
        _draw_atlas_image(dest, source, placement)
        pixel = rl.GetImageColor(dest[0], 2, 3)
        assert (pixel.r, pixel.g, pixel.b, pixel.a) == (17, 91, 220, 255)
        assert rl.GetImageColor(dest[0], 0, 1).a == 0
    finally:
        rl.UnloadImage(source)
        rl.UnloadImage(dest[0])
