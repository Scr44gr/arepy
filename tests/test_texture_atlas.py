import pytest

from arepy.asset_store import AssetStore
from arepy.bundle.components import Sprite
from arepy.engine.renderer import ArepyTexture
from arepy.engine.renderer.texture_atlas import (
    TextureAtlas,
    TextureAtlasCollection,
    TextureAtlasRegion,
    _pack_texture_pages,
)


def _make_texture(texture_id: int, size: tuple[int, int]) -> ArepyTexture:
    return ArepyTexture(texture_id, size)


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
