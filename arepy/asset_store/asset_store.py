from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any, Dict

from ..engine.audio import ArepyMusic, ArepySound, AudioDevice
from ..engine.renderer import ArepyTexture
from ..engine.renderer.renderer_2d import Renderer2D
from ..engine.renderer.texture_atlas import TextureAtlasCollection
from ..runtime_assets import has_media_reader, media_path, resolve_asset_path

if TYPE_CHECKING:
    from ..engine.renderer.renderer_3d import (
        ArepyMaterial,
        ArepyMesh,
        ArepyModel,
        Renderer3D,
    )


class TextureFilter(Enum):
    NEAREST = 0
    LINEAR = 1


@dataclass(slots=True)
class AssetStore:
    textures: Dict[str, ArepyTexture] = field(default_factory=dict)
    fonts: Dict[str, Any] = field(default_factory=dict)
    sounds: Dict[str, ArepySound] = field(default_factory=dict)
    musics: Dict[str, ArepyMusic] = field(default_factory=dict)
    # 3D assets
    models: Dict[str, "ArepyModel"] = field(default_factory=dict)
    meshes: Dict[str, "ArepyMesh"] = field(default_factory=dict)
    materials: Dict[str, "ArepyMaterial"] = field(default_factory=dict)
    texture_atlas: TextureAtlasCollection | None = None

    def create_render_texture(
        self,
        renderer: Renderer2D,
        name: str,
        width: int,
        height: int,
    ) -> ArepyTexture:
        self._invalidate_texture_atlas(renderer)
        texture = renderer.create_render_texture(width, height)
        self.textures[name] = texture
        return texture

    def load_texture(
        self,
        renderer: Renderer2D,
        name: str,
        path: str,
    ) -> None:
        resolved_path = media_path(path)
        if not has_media_reader() and not resolved_path.exists():
            raise FileNotFoundError(f"Texture file not found: {path}")

        self._invalidate_texture_atlas(renderer)
        self.textures[name] = renderer.create_texture(path=resolved_path)

    def load_font(self, name: str, path: str, size: int) -> None: ...
    def get_texture(self, name: str) -> ArepyTexture:
        return self.textures[name]

    def get_font(self, name: str) -> Any:
        return self.fonts[name]

    def unload_texture(self, renderer: Renderer2D, name: str) -> None:
        self._invalidate_texture_atlas(renderer)

        texture = self.textures.pop(name)
        renderer.unload_texture(texture)

    def build_texture_atlas(
        self,
        renderer: Renderer2D,
        *,
        max_size: tuple[int, int] = (2048, 2048),
        padding: int = 1,
    ) -> TextureAtlasCollection:
        self._invalidate_texture_atlas(renderer)
        atlas = renderer.build_texture_atlas(
            self,
            max_size=max_size,
            padding=padding,
        )
        self.texture_atlas = atlas
        return atlas

    def clear_texture_atlas(self, renderer: Renderer2D | None = None) -> None:
        atlas = self.texture_atlas
        if atlas is None:
            return
        if renderer is not None:
            atlas.unload(renderer)
        self.texture_atlas = None

    def get_texture_atlas(self) -> TextureAtlasCollection | None:
        return self.texture_atlas

    def _invalidate_texture_atlas(self, renderer: Renderer2D | None) -> None:
        atlas = self.texture_atlas
        if atlas is None:
            return
        if renderer is not None:
            atlas.unload(renderer)
        self.texture_atlas = None

    # Audio related methods
    def load_sound(self, audio_device: AudioDevice, name: str, path: str):
        sound = audio_device.load_sound(media_path(path))
        self.sounds[name] = sound

    def load_music(self, audio_device: AudioDevice, name: str, path: str):
        music = audio_device.load_music(media_path(path))
        self.musics[name] = music

    def get_sound(self, name: str) -> ArepySound:
        return self.sounds[name]

    def get_music(self, name: str) -> ArepyMusic:
        return self.musics[name]

    def unload_sound(self, audio_device: AudioDevice, name: str):
        sound = self.sounds.pop(name)
        audio_device.unload_sound(sound)

    def unload_music(self, audio_device: AudioDevice, name: str):
        music = self.musics.pop(name)
        audio_device.unload_music(music)

    # 3D Asset methods
    def load_model(self, renderer: "Renderer3D", name: str, path: str) -> None:
        """Load a 3D model from file."""
        resolved_path = resolve_asset_path(path)
        if not resolved_path.exists():
            raise FileNotFoundError(f"Model file not found: {path}")

        self.models[name] = renderer.load_model(resolved_path)

    def create_mesh_cube(
        self,
        renderer: "Renderer3D",
        name: str,
        width: float,
        height: float,
        length: float,
    ) -> None:
        """Create a cube mesh."""
        self.meshes[name] = renderer.generate_mesh_cube(width, height, length)

    def create_mesh_sphere(
        self,
        renderer: "Renderer3D",
        name: str,
        radius: float,
        rings: int = 16,
        slices: int = 16,
    ) -> None:
        """Create a sphere mesh."""
        self.meshes[name] = renderer.generate_mesh_sphere(radius, rings, slices)

    def create_mesh_plane(
        self,
        renderer: "Renderer3D",
        name: str,
        width: float,
        length: float,
        res_x: int = 1,
        res_z: int = 1,
    ) -> None:
        """Create a plane mesh."""
        self.meshes[name] = renderer.generate_mesh_plane(width, length, res_x, res_z)

    def create_material(self, renderer: "Renderer3D", name: str) -> None:
        """Create a new material."""
        self.materials[name] = renderer.create_material()

    def load_material_default(self, renderer: "Renderer3D", name: str) -> None:
        """Load the default material."""
        self.materials[name] = renderer.load_material_default()

    def get_model(self, name: str) -> "ArepyModel":
        """Get a model by name."""
        return self.models[name]

    def get_mesh(self, name: str) -> "ArepyMesh":
        """Get a mesh by name."""
        return self.meshes[name]

    def get_material(self, name: str) -> "ArepyMaterial":
        """Get a material by name."""
        return self.materials[name]

    def unload_model(self, renderer: "Renderer3D", name: str) -> None:
        """Unload a model."""
        model = self.models.pop(name)
        renderer.unload_model(model)

    def unload_mesh(self, renderer: "Renderer3D", name: str) -> None:
        """Unload a mesh."""
        mesh = self.meshes.pop(name)
        renderer.unload_mesh(mesh)

    def unload_material(self, renderer: "Renderer3D", name: str) -> None:
        """Unload a material."""
        material = self.materials.pop(name)
        renderer.unload_material(material)
