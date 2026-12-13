import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from arepy.asset_store import AssetStore
from arepy.engine.integrations.raylib import images
from arepy.engine.integrations.raylib.audio import audio_device
from arepy.engine.integrations.raylib.display import display_repository
from arepy.engine.integrations.raylib.renderer import renderer_2d
from arepy.runtime_assets import media_reader, read_media, resolve_asset_path


def test_media_mount_has_priority_and_never_falls_back_to_disk(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("texture.png").write_bytes(b"loose override")
    monkeypatch.setenv("AREPY_ASSET_PACK", "missing.assets")
    monkeypatch.setenv("AREPY_ASSET_KEY", "unused")
    assets = {"texture.png": b"packed texture", "fx.ogg": b"packed sound"}

    def read(path):
        if path.name not in assets:
            raise FileNotFoundError(path)
        return assets[path.name]

    store = AssetStore()
    renderer = SimpleNamespace(create_texture=read_media)
    device = SimpleNamespace(load_sound=read_media)
    with pytest.raises(FileNotFoundError), media_reader(read):
        store.load_texture(renderer, "sprite", "./texture.png")
        store.load_sound(device, "fx", "./fx.ogg")
        assert store.textures["sprite"] == b"packed texture"
        assert store.sounds["fx"] == b"packed sound"
        with pytest.raises(RuntimeError, match="already mounted"), media_reader(read):
            pytest.fail("overrode a mounted reader")
        Path("missing.png").write_bytes(b"untrusted loose file")
        store.load_texture(renderer, "bad", "./missing.png")
    assert read_media("texture.png") is None
    assert "bad" not in store.textures


def test_virtual_images_are_released_after_window_and_texture_uploads(monkeypatch):
    icon, texture = object(), object()
    fake = SimpleNamespace(
        LoadImageFromMemory=Mock(side_effect=[icon, texture]),
        IsImageValid=Mock(return_value=True),
        SetWindowIcon=Mock(),
        LoadTextureFromImage=Mock(return_value=SimpleNamespace(id=0)),
        UnloadImage=Mock(),
    )
    for module in (images, display_repository, renderer_2d):
        monkeypatch.setattr(module, "rl", fake)
    with media_reader(lambda path: path.name.encode()):
        display_repository.set_window_icon(Path("icon.png"))
        fake.LoadImageFromMemory.assert_called_once_with(b".png", b"icon.png", 8)
        fake.SetWindowIcon.assert_called_once_with(icon)
        fake.UnloadImage.assert_called_once_with(icon)
        fake.UnloadImage.reset_mock()
        with pytest.raises(RuntimeError, match="upload"):
            renderer_2d.create_texture(Path("texture.png"))
        fake.LoadTextureFromImage.assert_called_once_with(texture)
        fake.UnloadImage.assert_called_once_with(texture)


def test_virtual_font_preserves_glyphs_and_rejects_raylib_fallback(monkeypatch):
    font = SimpleNamespace(texture=SimpleNamespace(id=12))
    default = SimpleNamespace(texture=SimpleNamespace(id=1))
    fake = SimpleNamespace(
        LoadFontFromMemory=Mock(side_effect=[font, default]),
        IsFontValid=Mock(return_value=True),
        GetFontDefault=Mock(return_value=default),
    )
    monkeypatch.setattr(renderer_2d, "rl", fake)
    with media_reader(lambda _: b"font"):
        glyphs = [65, 241]
        loaded = renderer_2d.load_font_ex(Path("title.ttf"), 18, glyphs, 2)
        fake.LoadFontFromMemory.assert_called_once_with(
            b".ttf", b"font", 4, 18, glyphs, 2
        )
        assert loaded._ref_font is font
        with pytest.raises(ValueError, match="font"):
            renderer_2d.load_font_ex(Path("invalid.ttf"), 18, None, 0)


def test_reader_does_not_release_stream_data_before_native_unload(monkeypatch):
    source = b"encoded music"
    native = SimpleNamespace(frameCount=1)
    fake = SimpleNamespace(
        LoadMusicStreamFromMemory=Mock(return_value=native), UnloadMusicStream=Mock()
    )
    monkeypatch.setattr(audio_device, "rl", fake)
    with media_reader(lambda _: source):
        music = audio_device.load_music(Path("music.ogg"))
    assert music._encoded_data is source
    audio_device.unload_music(music)
    fake.UnloadMusicStream.assert_called_once_with(native)
    assert music._encoded_data is None


def test_failed_audio_upload_releases_decoded_wave(monkeypatch):
    wave = object()
    fake = SimpleNamespace(
        LoadWaveFromMemory=Mock(return_value=wave),
        IsWaveValid=Mock(return_value=True),
        LoadSoundFromWave=Mock(return_value=object()),
        IsSoundValid=Mock(return_value=False),
        UnloadWave=Mock(),
    )
    monkeypatch.setattr(audio_device, "rl", fake)
    with media_reader(lambda _: b"sample"), pytest.raises(RuntimeError, match="sound"):
        audio_device.load_sound(Path("fx.ogg"))
    fake.UnloadWave.assert_called_once_with(wave)


def test_web_zip_asset_resolves_to_decrypted_filesystem_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = Path("/assets/bunny.png")
    monkeypatch.setenv("AREPY_PLATFORM", "web")
    monkeypatch.setattr(sys, "path", ["/game.zip"])
    monkeypatch.setattr(Path, "is_file", lambda path: path == expected)

    resolved = resolve_asset_path("/game.zip/assets/bunny.png")

    assert resolved == expected


def test_web_zip_asset_drops_source_module_directories(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected = Path("/assets/bunny.png")
    monkeypatch.setenv("AREPY_PLATFORM", "web")
    monkeypatch.setattr(sys, "path", ["/game.zip"])
    monkeypatch.setattr(Path, "is_file", lambda path: path == expected)

    resolved = resolve_asset_path("/game.zip/examples/assets/bunny.png")

    assert resolved == expected


def test_web_zip_asset_prefers_the_longest_existing_suffix(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exact = Path("/examples/assets/bunny.png")
    fallback = Path("/assets/bunny.png")
    monkeypatch.setenv("AREPY_PLATFORM", "web")
    monkeypatch.setattr(sys, "path", ["/game.zip"])
    monkeypatch.setattr(
        Path,
        "is_file",
        lambda path: path in {exact, fallback},
    )

    resolved = resolve_asset_path("/game.zip/examples/assets/bunny.png")

    assert resolved == exact


def test_web_zip_asset_rejects_archive_that_is_not_an_import_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requested = Path("/other.zip/assets/bunny.png")
    monkeypatch.setenv("AREPY_PLATFORM", "web")
    monkeypatch.setattr(sys, "path", ["/game.zip"])
    monkeypatch.setattr(Path, "is_file", lambda _path: True)

    assert resolve_asset_path(requested) == requested


def test_web_zip_asset_rejects_parent_traversal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requested = Path("/game.zip/assets/../../private.txt")
    monkeypatch.setenv("AREPY_PLATFORM", "web")
    monkeypatch.setattr(sys, "path", ["/game.zip"])
    monkeypatch.setattr(Path, "is_file", lambda _path: True)

    assert resolve_asset_path(requested) == requested


def test_desktop_does_not_remap_zip_shaped_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requested = Path("/game.zip/assets/bunny.png")
    monkeypatch.delenv("AREPY_PLATFORM", raising=False)
    monkeypatch.setattr(sys, "path", ["/game.zip"])
    monkeypatch.setattr(Path, "is_file", lambda _path: True)

    assert resolve_asset_path(requested) == requested
