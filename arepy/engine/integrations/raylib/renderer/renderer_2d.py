from collections.abc import Sequence
from numbers import Integral, Real
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import numpy as np
import raylib as rl
from numpy.typing import NDArray
from pyray import Camera2D as rlCamera2D
from pyray import Matrix as rlMatrix
from pyray import Vector2 as rlVector2

from arepy.bundle.components.camera import Camera2D
from arepy.engine.integrations.raylib.images import load_image
from arepy.engine.integrations.raylib.renderer import native_batch as _native_batch
from arepy.engine.integrations.raylib.renderer import stencil as _stencil
from arepy.engine.integrations.raylib.renderer import streaming as _streaming
from arepy.engine.renderer import (
    ArepyFont,
    ArepyShader,
    ArepyTexture,
    Color,
    Rect,
    ShaderUniformType,
    ShaderValue,
    TextureFilter,
)
from arepy.engine.renderer.texture_atlas import (
    BatchTint,
    TextureAtlasCollection,
    TextureBatchLayout,
    validate_batch_tint,
)
from arepy.engine.renderer.texture_atlas import (
    build_texture_atlas as build_raylib_texture_atlas,
)
from arepy.runtime_assets import has_media_reader, read_media

if TYPE_CHECKING:
    from arepy.asset_store import AssetStore

_SHADER_UNIFORM_TYPE_MAP = {
    ShaderUniformType.FLOAT: rl.SHADER_UNIFORM_FLOAT,
    ShaderUniformType.VEC2: rl.SHADER_UNIFORM_VEC2,
    ShaderUniformType.VEC3: rl.SHADER_UNIFORM_VEC3,
    ShaderUniformType.VEC4: rl.SHADER_UNIFORM_VEC4,
    ShaderUniformType.INT: rl.SHADER_UNIFORM_INT,
    ShaderUniformType.IVEC2: rl.SHADER_UNIFORM_IVEC2,
    ShaderUniformType.IVEC3: rl.SHADER_UNIFORM_IVEC3,
    ShaderUniformType.IVEC4: rl.SHADER_UNIFORM_IVEC4,
    ShaderUniformType.SAMPLER2D: rl.SHADER_UNIFORM_SAMPLER2D,
}

_FLOAT_UNIFORM_LENGTHS = {
    ShaderUniformType.FLOAT: 1,
    ShaderUniformType.VEC2: 2,
    ShaderUniformType.VEC3: 3,
    ShaderUniformType.VEC4: 4,
}

_INT_UNIFORM_LENGTHS = {
    ShaderUniformType.INT: 1,
    ShaderUniformType.IVEC2: 2,
    ShaderUniformType.IVEC3: 3,
    ShaderUniformType.IVEC4: 4,
}


def _ensure_shader_stage(
    vertex_stage: Optional[str | PathLike[str]],
    fragment_stage: Optional[str | PathLike[str]],
) -> None:
    if vertex_stage is None and fragment_stage is None:
        raise ValueError("At least one shader stage must be provided.")


def _encode_optional_text(value: Optional[str | PathLike[str]]) -> object:
    if value is None:
        return rl.ffi.NULL
    return str(value).encode("utf-8")


def _wrap_shader(shader_ref: object) -> ArepyShader:
    try:
        shader_id = shader_ref.id
    except AttributeError:
        shader_id = 0
    arepy_shader = ArepyShader(shader_id)
    arepy_shader._ref_shader = shader_ref
    return arepy_shader


def _get_shader_location(shader: ArepyShader, name: str) -> int:
    location = shader._uniform_locations.get(name)
    if location is not None:
        return location

    location = rl.GetShaderLocation(
        shader._ref_shader,  # type: ignore[arg-type]
        name.encode("utf-8"),
    )
    if location < 0:
        raise ValueError(f"Shader uniform '{name}' was not found.")

    shader._uniform_locations[name] = location
    return location


def _coerce_sequence(
    value: ShaderValue,
    expected_length: int,
    numeric_type: type[Real] | type[Integral],
    caster: type[float] | type[int],
) -> list[float] | list[int]:
    # Most per-draw uniforms are short tuples of built-in numbers. Avoid
    # copying them and consulting numeric ABCs for every channel.
    if type(value) is tuple or type(value) is list:
        items = value
    elif type(value) is float or type(value) is int:
        items = (value,)
    elif isinstance(value, (Real, Integral)) and not isinstance(value, ArepyTexture):
        items = [value]
    else:
        if not isinstance(value, Sequence) or isinstance(
            value, (str, bytes, bytearray)
        ):
            raise TypeError(
                "Shader uniform value must be numeric or a numeric sequence."
            )
        items = list(value)

    if len(items) != expected_length:
        raise ValueError(
            f"Expected {expected_length} values for shader uniform, received {len(items)}."
        )

    converted: list[float] | list[int] = []
    plain_types = (float, int) if numeric_type is Real else (int,)
    for item in items:
        if type(item) not in plain_types and not isinstance(item, numeric_type):
            raise TypeError("Shader uniform value contains a non-numeric entry.")
        converted.append(caster(item))
    return converted


def _coerce_matrix(value: ShaderValue) -> object:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        raise TypeError("Matrix uniforms require a sequence of 16 numeric values.")

    items = list(value)
    if len(items) != 16:
        raise ValueError(
            f"Expected 16 values for a MAT4 uniform, received {len(items)}."
        )

    converted: list[float] = []
    for item in items:
        if not isinstance(item, Real):
            raise TypeError("Matrix uniforms require numeric values.")
        converted.append(float(item))

    return rlMatrix(*converted)


def load_shader(
    vertex_path: Optional[PathLike[str]] = None,
    fragment_path: Optional[PathLike[str]] = None,
) -> ArepyShader:
    """Load a shader from disk. At least one stage must be provided."""
    _ensure_shader_stage(vertex_path, fragment_path)
    shader = rl.LoadShader(
        _encode_optional_text(vertex_path),
        _encode_optional_text(fragment_path),
    )
    return _wrap_shader(shader)


def compile_shader(
    vertex_source: Optional[str] = None,
    fragment_source: Optional[str] = None,
) -> ArepyShader:
    """Compile a shader from in-memory source strings."""
    _ensure_shader_stage(vertex_source, fragment_source)
    shader = rl.LoadShaderFromMemory(
        _encode_optional_text(vertex_source),
        _encode_optional_text(fragment_source),
    )
    return _wrap_shader(shader)


def unload_shader(shader: ArepyShader) -> None:
    """Unload a shader and clear cached uniform locations."""
    rl.UnloadShader(shader._ref_shader)  # type: ignore[arg-type]
    shader._uniform_locations.clear()
    shader._material_values.clear()
    shader._ref_shader = None


def begin_shader_mode(shader: ArepyShader) -> None:
    """Begin drawing with a shader."""
    rl.BeginShaderMode(shader._ref_shader)  # type: ignore[arg-type]


def end_shader_mode() -> None:
    """Stop drawing with the current shader."""
    rl.EndShaderMode()


def set_shader_value(
    shader: ArepyShader,
    uniform_type: ShaderUniformType,
    name: str,
    value: ShaderValue,
) -> None:
    """Set a shader uniform by name and cache its backend location."""
    shader._material_values.pop(name, None)
    location = _get_shader_location(shader, name)

    if uniform_type is ShaderUniformType.SAMPLER2D:
        if not isinstance(value, ArepyTexture):
            raise TypeError("SAMPLER2D uniforms require an ArepyTexture value.")
        rl.SetShaderValueTexture(
            shader._ref_shader,  # type: ignore[arg-type]
            location,
            value._ref_texture,  # type: ignore[arg-type]
        )
        return

    if uniform_type is ShaderUniformType.MAT4:
        rl.SetShaderValueMatrix(
            shader._ref_shader,  # type: ignore[arg-type]
            location,
            _coerce_matrix(value),
        )
        return

    if uniform_type in _FLOAT_UNIFORM_LENGTHS:
        buffer = rl.ffi.new(
            f"float[{_FLOAT_UNIFORM_LENGTHS[uniform_type]}]",
            _coerce_sequence(
                value,
                _FLOAT_UNIFORM_LENGTHS[uniform_type],
                Real,
                float,
            ),
        )
        rl.SetShaderValue(
            shader._ref_shader,  # type: ignore[arg-type]
            location,
            buffer,
            _SHADER_UNIFORM_TYPE_MAP[uniform_type],
        )
        return

    if uniform_type in _INT_UNIFORM_LENGTHS:
        buffer = rl.ffi.new(
            f"int[{_INT_UNIFORM_LENGTHS[uniform_type]}]",
            _coerce_sequence(
                value,
                _INT_UNIFORM_LENGTHS[uniform_type],
                Integral,
                int,
            ),
        )
        rl.SetShaderValue(
            shader._ref_shader,  # type: ignore[arg-type]
            location,
            buffer,
            _SHADER_UNIFORM_TYPE_MAP[uniform_type],
        )
        return

    raise ValueError(f"Unsupported shader uniform type: {uniform_type!r}")


def set_shader_array(
    shader: ArepyShader, uniform_type: ShaderUniformType, name: str, values: np.ndarray
) -> None:
    """Upload all rows in a single Raylib call."""
    size = _FLOAT_UNIFORM_LENGTHS.get(uniform_type) or _INT_UNIFORM_LENGTHS.get(
        uniform_type
    )
    if size is None or values.ndim != 2 or values.shape[1] != size or not len(values):
        raise ValueError("Invalid uniform array shape or type")
    dtype = np.float32 if uniform_type in _FLOAT_UNIFORM_LENGTHS else np.int32
    if (
        type(values) is np.ndarray
        and values.dtype == dtype
        and values.flags.c_contiguous
        and values.flags.aligned
    ):
        data = values
    else:
        data = np.require(values, dtype=dtype, requirements=("C", "ALIGNED"))
    shader._material_values.pop(name, None)
    rl.SetShaderValueV(
        shader._ref_shader,
        _get_shader_location(shader, name),
        rl.ffi.from_buffer(data),
        _SHADER_UNIFORM_TYPE_MAP[uniform_type],
        len(data),
    )


def create_pixel_texture(pixels: np.ndarray) -> ArepyTexture:
    """Upload an unsigned byte R8 or RGBA8 image without taking ownership."""
    if (
        pixels.dtype != np.uint8
        or not pixels.flags.c_contiguous
        or pixels.ndim not in (2, 3)
        or min(pixels.shape) < 1
        or (pixels.ndim == 3 and pixels.shape[2] != 4)
    ):
        raise ValueError("Expected a contiguous uint8 R8 or RGBA8 image")
    h, w = pixels.shape[:2]
    fmt = (
        rl.PIXELFORMAT_UNCOMPRESSED_GRAYSCALE
        if pixels.ndim == 2
        else rl.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8
    )
    data = rl.ffi.from_buffer(pixels)
    image = rl.ffi.new("Image *", (data, w, h, 1, fmt))
    native = rl.LoadTextureFromImage(image[0])
    if not native.id:
        raise RuntimeError("Pixel texture allocation failed")
    texture = ArepyTexture(native.id, (w, h))
    texture._ref_texture = native
    set_texture_filter(texture, TextureFilter.NEAREST)
    return texture


def update_pixel_texture(
    texture: ArepyTexture, x: int, y: int, pixels: np.ndarray
) -> None:
    ref = texture._ref_texture
    if ref is None or pixels.dtype != np.uint8 or not pixels.flags.c_contiguous:
        raise ValueError("Expected a live texture and contiguous uint8 pixels")
    if ref.format == rl.PIXELFORMAT_UNCOMPRESSED_GRAYSCALE:
        valid = pixels.ndim == 2
    else:
        valid = (
            ref.format == rl.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8
            and pixels.ndim == 3
            and pixels.shape[2] == 4
        )
    if not valid:
        raise ValueError("Pixel format does not match texture")
    h, w = pixels.shape[:2]
    if min(w, h) <= 0 or min(x, y) < 0 or x + w > ref.width or y + h > ref.height:
        raise ValueError("Update lies outside texture")
    rl.rlDrawRenderBatchActive()
    rl.UpdateTextureRec(ref, (x, y, w, h), rl.ffi.from_buffer(pixels))


def create_render_texture(width: int, height: int) -> ArepyTexture:
    """
    Create a render texture.

    Args:
        width (int): The width of the render texture.
        height (int): The height of the render texture.

    Returns:
        ArepyTexture: The created render texture.
    """
    render_texture = rl.LoadRenderTexture(width, height)
    arepy_texture = ArepyTexture(render_texture.texture.id, (width, height))
    arepy_texture._ref_texture = render_texture.texture
    arepy_texture._ref_render_texture = render_texture
    set_texture_filter(arepy_texture, arepy_texture._filter)
    return arepy_texture


def create_texture(path: PathLike[str]) -> ArepyTexture:
    """
    Create a texture from a file path.

    Args:
        path (PathLike[str]): The path to the texture file.

    Returns:
        ArepyTexture: The created texture.
    """
    if has_media_reader():
        image = load_image(path)
        try:
            texture = rl.LoadTextureFromImage(image)
            if not texture.id:
                raise RuntimeError(f"Cannot upload texture: {path}")
        finally:
            rl.UnloadImage(image)
    else:
        texture = rl.LoadTexture(str(path).encode("utf-8"))
    arepy_texture = ArepyTexture(texture.id, (texture.width, texture.height))
    arepy_texture._ref_texture = texture
    set_texture_filter(arepy_texture, arepy_texture._filter)
    return arepy_texture


def unload_texture(texture: ArepyTexture) -> None:
    """
    Unload a texture.

    Args:
        texture (ArepyTexture): The texture to unload.
    """
    if texture._ref_render_texture is not None:
        rl.UnloadRenderTexture(texture._ref_render_texture)  # type: ignore[arg-type]
        texture._ref_render_texture = None
        texture._ref_texture = None
        return

    if texture._ref_texture is not None:
        rl.UnloadTexture(texture._ref_texture)  # type: ignore[arg-type]
        texture._ref_texture = None


def build_texture_atlas(
    asset_store: "AssetStore",
    *,
    max_size: tuple[int, int] = (2048, 2048),
    padding: int = 1,
) -> TextureAtlasCollection:
    return build_raylib_texture_atlas(
        asset_store,
        renderer=_RAYLIB_ATLAS_BUILDER,  # type: ignore[arg-type]
        max_size=max_size,
        padding=padding,
    )


class _RaylibAtlasBuilder:
    def set_texture_filter(
        self,
        texture: ArepyTexture,
        filter: TextureFilter,
    ) -> None:
        set_texture_filter(texture, filter)


_RAYLIB_ATLAS_BUILDER = _RaylibAtlasBuilder()


def set_max_framerate(max_frame_rate: int) -> None:
    """
    Set the maximum framerate.

    Args:
        max_frame_rate (int): The maximum framerate.
    """
    rl.SetTargetFPS(max_frame_rate)


def set_window_resized(resized: bool) -> None:
    """
    Manually set the window resized state.
    Args:
        resized (bool): The new resized state.
    """
    if resized:
        rl.SetWindowState(rl.FLAG_WINDOW_RESIZABLE)
    else:
        rl.ClearWindowState(rl.FLAG_WINDOW_RESIZABLE)


def draw_texture(
    texture: ArepyTexture, src_rect: Rect, dst_rect: Rect, color: Color
) -> None:
    """
    Draw a texture.

    Args:
        texture (ArepyTexture): The texture to draw.
        src_rect (Rect): The source rectangle.
        dst_rect (Rect): The destination rectangle.
        color (Color): The color to tint the texture.
    """
    # the rl.Texture doesnt exists in raylib(works in the pyray module)
    # texture._ref = cast(rl.Texture, texture._ref)
    rl.DrawTextureRec(
        texture._ref_texture,  # type: ignore
        src_rect.to_tuple(),
        (dst_rect.x, dst_rect.y),
        (color.r, color.g, color.b, color.a),
    )


def draw_texture_ex(
    texture: ArepyTexture,
    src_rect: Rect,
    dst_rect: Rect,
    origin: tuple[float, float],
    rotation: float,
    color: Color,
) -> None:
    """
    Draw a texture with extended parameters.

    Args:
        texture (ArepyTexture): The texture to draw.
        src_rect (Rect): The source rectangle.
        dst_rect (Rect): The destination rectangle.
        rotation (float): The rotation angle.
        color (Color): The color to tint the texture.
    """
    rl.DrawTexturePro(
        texture._ref_texture,  # type: ignore
        src_rect.to_tuple(),
        dst_rect.to_tuple(),
        origin,
        rotation,
        (color.r, color.g, color.b, color.a),
    )


def draw_texture_batch(
    atlases: TextureAtlasCollection,
    layout: TextureBatchLayout,
    dest_x: NDArray[np.float64],
    dest_y: NDArray[np.float64],
    dest_width: NDArray[np.float64],
    dest_height: NDArray[np.float64],
    origin_x: NDArray[np.float64],
    origin_y: NDArray[np.float64],
    rotation: NDArray[np.float64],
    color: BatchTint,
) -> None:
    if not atlases.atlases:
        raise RuntimeError("draw_texture_batch requires at least one texture atlas.")
    entity_count = layout.default_dest_height.shape[0]
    if (
        len(dest_x) != entity_count
        or len(dest_y) != entity_count
        or len(dest_width) != entity_count
        or len(dest_height) != entity_count
        or len(origin_x) != entity_count
        or len(origin_y) != entity_count
        or len(rotation) != entity_count
    ):
        raise ValueError(
            "draw_texture_batch requires destination, origin, and rotation views with the same length."
        )
    color = validate_batch_tint(color, entity_count)
    if not layout.groups:
        return

    for group in layout.groups:
        _native_batch.draw_texture_batch_group(
            group,
            dest_x,
            dest_y,
            dest_width,
            dest_height,
            origin_x,
            origin_y,
            rotation,
            color,
        )

    rl.rlDrawRenderBatchActive()


def draw_unfilled_circle(
    center: tuple[float, float], radius: float, color: Color
) -> None:
    """
    Draw an unfilled circle.

    Args:
        center (tuple[float, float]): The center of the circle.
        radius (float): The radius of the circle.
        color (Color): The color of the circle.
    """
    rl.DrawCircleLines(
        int(center[0]),
        int(center[1]),
        radius,
        (color.r, color.g, color.b, color.a),
    )


def draw_circle(center: tuple[float, float], radius: float, color: Color) -> None:
    """
    Draw a circle.

    Args:
        center (tuple[float, float]): The center of the circle.
        radius (float): The radius of the circle.
        color (Color): The color of the circle.
    """
    rl.DrawCircle(
        int(center[0]),
        int(center[1]),
        radius,
        (color.r, color.g, color.b, color.a),
    )


def bind_render_texture(texture: ArepyTexture) -> None:
    """
    Bind a render texture.

    Args:
        texture (ArepyTexture): The render texture to bind.
    """
    rl.BeginTextureMode(texture._ref_render_texture)  # type: ignore


def unbind_render_texture() -> None:
    """
    Unbind a render texture.
    """
    rl.EndTextureMode()


def draw_rectangle(rect: Rect, color: Color) -> None:
    """
    Draw a rectangle.

    Args:
        rect (Rect): The rectangle to draw.
        color (Color): The color to tint the rectangle.
    """

    rl.DrawRectangle(
        int(rect.x),
        int(rect.y),
        int(rect.width),
        int(rect.height),
        (color.r, color.g, color.b, color.a),
    )


def draw_rectangle_ex(rect: Rect, rotation: float, color: Color) -> None:
    """
    Draw a rectangle with rotation.

    Args:
        rect (Rect): The rectangle to draw.
        rotation (float): The rotation angle.
        color (Color): The color to tint the rectangle.
    """

    rl.DrawRectanglePro(
        (rect.x, rect.y, rect.width, rect.height),
        (rect.width or 2 / 2, rect.height or 2 / 2),
        rotation,
        (color.r, color.g, color.b, color.a),
    )


def draw_unfilled_rectangle(rect: Rect, color: Color) -> None:
    """
    Draw lines.

    Args:
        points (list[tuple[float, float]]): The points to draw lines between.
        color (Color): The color of the lines.
    """
    rl.DrawRectangleLines(
        int(rect.x),
        int(rect.y),
        int(rect.width),
        int(rect.height),
        (color.r, color.g, color.b, color.a),
    )


def draw_text(
    text: str, position: tuple[float, float], font_size: int, color: Color
) -> None:
    """
    Draw text.

    Args:
        text (str): The text to draw.
        position (tuple[float, float]): The position to draw the text.
        font_size (int): The size of the font.
        color (Color): The color of the text.
    """
    rl.DrawText(
        text.encode("utf-8"),
        int(position[0]),
        int(position[1]),
        font_size,
        (color.r, color.g, color.b, color.a),
    )


def draw_lines(points: list[tuple[float, float]], color: Color) -> None:
    """
    Draw lines.

    Args:
        points (list[tuple[float, float]]): The points to draw lines between.
        color (Color): The color of the lines.
    """
    if len(points) < 2:
        return
    rl.DrawLineStrip(
        [(int(p[0]), int(p[1])) for p in points],
        len(points),
        (color.r, color.g, color.b, color.a),
    )


def draw_fps(position: tuple[int, int]) -> None:
    """
    Draw the frames per second.

    Args:
        position (tuple[float, float]): The position to draw the text.
        font_size (int): The size of the font.
        color (Color): The color of the text.
    """
    rl.DrawFPS(
        position[0],
        position[1],
    )


def screen_to_world(
    position: tuple[float, float], camera: Camera2D
) -> tuple[float, float]:
    """
    Convert screen coordinates to world coordinates.

    Args:
        position (tuple[float, float]): The position to convert.
        camera (Camera2D): The camera to use for the conversion.

    Returns:
        tuple[float, float]: The converted position.
    """
    result = rl.GetScreenToWorld2D(
        (position[0], position[1]),
        camera._ref,  # type: ignore
    )
    return (result.x, result.y)


def clear(color: Color) -> None:
    """
    Clear the screen with a color.

    Args:
        color (Color): The color to clear the screen with.
    """
    rl.ClearBackground((color.r, color.g, color.b, color.a))


def start_frame() -> None:
    """
    Start a frame.
    """
    rl.BeginDrawing()


def capture_screen(path: PathLike[str]) -> None:
    """Flush queued draws and read the framebuffer before the window swap."""
    end_frame()
    width, height = rl.GetRenderWidth(), rl.GetRenderHeight()
    if width <= 0 or height <= 0:
        raise RuntimeError("Cannot capture an empty framebuffer")
    image = rl.ffi.new("Image *")
    image.width, image.height = width, height
    image.mipmaps = 1
    image.format = rl.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8
    image.data = rl.rlReadScreenPixels(width, height)
    if image.data == rl.ffi.NULL:
        raise RuntimeError("Cannot read the framebuffer")
    try:
        if not rl.ExportImage(image[0], str(path).encode("utf-8")):
            raise OSError(f"Could not export screenshot to {path}")
    finally:
        rl.UnloadImage(image[0])


def end_frame() -> None:
    """
    End a frame.
    """
    rl.rlDrawRenderBatchActive()


def get_delta_time() -> float:
    """
    Get the time between frames.

    Returns:
        float: The time between frames.
    """
    return rl.GetFrameTime()


def get_framerate() -> int:
    """
    Get the current framerate.

    Returns:
        float: The current framerate.
    """
    return rl.GetFPS()


def swap_buffers() -> None:
    """
    Swap the buffers.
    """
    rl.EndDrawing()


def set_texture_filter(texture: ArepyTexture, filter: TextureFilter):
    """
    Set the texture filter.

    Args:
        filter (TextureFilter): The texture filter to set.
    """
    texture_filter_map = {
        TextureFilter.NEAREST: rl.TEXTURE_FILTER_POINT,
        TextureFilter.BILINEAR: rl.TEXTURE_FILTER_BILINEAR,
        TextureFilter.TRILINEAR: rl.TEXTURE_FILTER_TRILINEAR,
    }
    rl.SetTextureFilter(texture._ref_texture, texture_filter_map[filter])  # type: ignore


def set_mouse_position(position: tuple[float, float]) -> None:
    """
    Set the mouse position.

    Args:
        position (tuple[float, float]): The position to set the mouse to.
    """
    rl.SetMousePosition(int(position[0]), int(position[1]))


def disable_mouse_cursor() -> None:
    """
    Disable the mouse cursor.
    """
    rl.HideCursor()


def enable_mouse_cursor() -> None:
    """
    Enable the mouse cursor.
    """
    rl.ShowCursor()


def is_mouse_cursor_hidden() -> bool:
    """
    Check if the mouse cursor is hidden.

    Returns:
        bool: True if the mouse cursor is hidden, False otherwise.
    """
    return rl.IsCursorHidden()


# Camera methods
def add_camera(camera: Camera2D) -> None:
    """
    Add a camera.

    Args:
        camera (Camera2D): The camera to add.
    """
    if camera._ref is None:
        camera._ref = rlCamera2D(  # type: ignore
            rlVector2(camera.target.x, camera.target.y),
            rlVector2(camera.offset.x, camera.offset.y),
            camera.rotation,
            camera.zoom,
        )


def begin_camera_mode(camera: Camera2D) -> None:
    """
    Set the current camera.

    Args:
        camera (Camera2D): The camera to set as the current camera.
    """
    rl.BeginMode2D(camera._ref)  # type: ignore


def end_camera_mode() -> None:
    """
    Set the current camera.

    Args:
        camera (Camera2D): The camera to set as the current camera.
    """
    rl.EndMode2D()


def update_camera(camera: Camera2D) -> None:
    """
    Update the camera.

    Args:
        camera (Camera2D): The camera to update.
    """
    camera._ref.target = rlVector2(camera.target.x, camera.target.y)  # type: ignore
    camera._ref.offset = rlVector2(camera.offset.x, camera.offset.y)  # type: ignore
    camera._ref.rotation = camera.rotation  # type: ignore
    camera._ref.zoom = camera.zoom  # type: ignore


def draw_rectangle_rounded(
    rect: Rect, roundness: float, segments: int, color: Color
) -> None:
    rl.DrawRectangleRounded(
        (rect.x, rect.y, rect.width, rect.height),
        roundness,
        segments,
        (color.r, color.g, color.b, color.a),
    )


def draw_rectangle_rounded_lines(
    rect: Rect, roundness: float, segments: int, color: Color
) -> None:
    rl.DrawRectangleRoundedLinesEx(
        (rect.x, rect.y, rect.width, rect.height),
        roundness,
        segments,
        1.0,
        (color.r, color.g, color.b, color.a),
    )


def draw_rectangle_lines_ex(rect: Rect, line_thickness: float, color: Color) -> None:
    rl.DrawRectangleLinesEx(
        (rect.x, rect.y, rect.width, rect.height),
        line_thickness,
        (color.r, color.g, color.b, color.a),
    )


def draw_line_ex(
    start: tuple[float, float],
    end: tuple[float, float],
    thickness: float,
    color: Color,
) -> None:
    rl.DrawLineEx(
        (start[0], start[1]),
        (end[0], end[1]),
        thickness,
        (color.r, color.g, color.b, color.a),
    )


def begin_scissor_mode(x: int, y: int, width: int, height: int) -> None:
    rl.BeginScissorMode(x, y, width, height)


def end_scissor_mode() -> None:
    rl.EndScissorMode()


def measure_text(text: str, font_size: int) -> int:
    return rl.MeasureText(text.encode("utf-8"), font_size)


def load_font_ex(
    path: PathLike[str],
    base_size: int,
    codepoints: Optional[list[int]],
    count: int,
) -> ArepyFont:
    data = read_media(path)
    if data is None:
        font = rl.LoadFontEx(str(path).encode("utf-8"), base_size, codepoints, count)
    else:
        font = rl.LoadFontFromMemory(
            Path(path).suffix.encode(), data, len(data), base_size, codepoints, count
        )
        if not rl.IsFontValid(font) or font.texture.id == rl.GetFontDefault().texture.id:
            raise ValueError(f"Cannot decode font: {path}")
    arepy_font = ArepyFont(base_size)
    arepy_font._ref_font = font
    return arepy_font


def get_font_default() -> ArepyFont:
    font = rl.GetFontDefault()
    arepy_font = ArepyFont(font.baseSize)
    arepy_font._ref_font = font
    return arepy_font


def unload_font(font: ArepyFont) -> None:
    rl.UnloadFont(font._ref_font)  # type: ignore


def measure_text_ex(
    font: ArepyFont, text: str, font_size: float, spacing: float
) -> tuple[float, float]:
    result = rl.MeasureTextEx(
        font._ref_font,  # type: ignore
        text.encode("utf-8"),
        font_size,
        spacing,
    )
    return (result.x, result.y)


def draw_text_ex(
    font: ArepyFont,
    text: str,
    position: tuple[float, float],
    font_size: float,
    spacing: float,
    color: Color,
) -> None:
    rl.DrawTextEx(
        font._ref_font,  # type: ignore
        text.encode("utf-8"),
        (position[0], position[1]),
        font_size,
        spacing,
        (color.r, color.g, color.b, color.a),
    )


# Additional shape drawing functions


def draw_circle_lines(center: tuple[float, float], radius: float, color: Color) -> None:
    """
    Draw circle outline.

    Args:
        center (tuple[float, float]): The center of the circle.
        radius (float): The radius of the circle.
        color (Color): The color of the circle.
    """
    rl.DrawCircleLines(
        int(center[0]),
        int(center[1]),
        radius,
        (color.r, color.g, color.b, color.a),
    )


def draw_ellipse(
    center: tuple[float, float],
    radius_h: float,
    radius_v: float,
    color: Color,
) -> None:
    """
    Draw a filled ellipse.

    Args:
        center (tuple[float, float]): The center of the ellipse.
        radius_h (float): The horizontal radius.
        radius_v (float): The vertical radius.
        color (Color): The color of the ellipse.
    """
    rl.DrawEllipse(
        int(center[0]),
        int(center[1]),
        radius_h,
        radius_v,
        (color.r, color.g, color.b, color.a),
    )


def draw_ellipse_lines(
    center: tuple[float, float],
    radius_h: float,
    radius_v: float,
    color: Color,
) -> None:
    """
    Draw ellipse outline.

    Args:
        center (tuple[float, float]): The center of the ellipse.
        radius_h (float): The horizontal radius.
        radius_v (float): The vertical radius.
        color (Color): The color of the ellipse.
    """
    rl.DrawEllipseLines(
        int(center[0]),
        int(center[1]),
        radius_h,
        radius_v,
        (color.r, color.g, color.b, color.a),
    )


def draw_triangle(
    v1: tuple[float, float],
    v2: tuple[float, float],
    v3: tuple[float, float],
    color: Color,
) -> None:
    """
    Draw a filled triangle.

    Args:
        v1 (tuple[float, float]): First vertex.
        v2 (tuple[float, float]): Second vertex.
        v3 (tuple[float, float]): Third vertex.
        color (Color): The color of the triangle.
    """
    rl.DrawTriangle(
        (v1[0], v1[1]),
        (v2[0], v2[1]),
        (v3[0], v3[1]),
        (color.r, color.g, color.b, color.a),
    )


def draw_triangle_lines(
    v1: tuple[float, float],
    v2: tuple[float, float],
    v3: tuple[float, float],
    color: Color,
) -> None:
    """
    Draw triangle outline.

    Args:
        v1 (tuple[float, float]): First vertex.
        v2 (tuple[float, float]): Second vertex.
        v3 (tuple[float, float]): Third vertex.
        color (Color): The color of the triangle.
    """
    rl.DrawTriangleLines(
        (v1[0], v1[1]),
        (v2[0], v2[1]),
        (v3[0], v3[1]),
        (color.r, color.g, color.b, color.a),
    )


def draw_poly(
    center: tuple[float, float],
    sides: int,
    radius: float,
    rotation: float,
    color: Color,
) -> None:
    """
    Draw a regular polygon (filled).

    Args:
        center (tuple[float, float]): The center of the polygon.
        sides (int): Number of sides.
        radius (float): The radius of the polygon.
        rotation (float): Rotation angle in degrees.
        color (Color): The color of the polygon.
    """
    rl.DrawPoly(
        (center[0], center[1]),
        sides,
        radius,
        rotation,
        (color.r, color.g, color.b, color.a),
    )


def draw_poly_lines(
    center: tuple[float, float],
    sides: int,
    radius: float,
    rotation: float,
    color: Color,
) -> None:
    """
    Draw a regular polygon outline.

    Args:
        center (tuple[float, float]): The center of the polygon.
        sides (int): Number of sides.
        radius (float): The radius of the polygon.
        rotation (float): Rotation angle in degrees.
        color (Color): The color of the polygon.
    """
    rl.DrawPolyLinesEx(
        (center[0], center[1]),
        sides,
        radius,
        rotation,
        1.0,
        (color.r, color.g, color.b, color.a),
    )


def draw_poly_lines_ex(
    center: tuple[float, float],
    sides: int,
    radius: float,
    rotation: float,
    line_thickness: float,
    color: Color,
) -> None:
    """
    Draw a regular polygon outline with extended parameters.

    Args:
        center (tuple[float, float]): The center of the polygon.
        sides (int): Number of sides.
        radius (float): The radius of the polygon.
        rotation (float): Rotation angle in degrees.
        line_thickness (float): The thickness of the lines.
        color (Color): The color of the polygon.
    """
    rl.DrawPolyLinesEx(
        (center[0], center[1]),
        sides,
        radius,
        rotation,
        line_thickness,
        (color.r, color.g, color.b, color.a),
    )


def draw_ring(
    center: tuple[float, float],
    inner_radius: float,
    outer_radius: float,
    start_angle: float,
    end_angle: float,
    segments: int,
    color: Color,
) -> None:
    """
    Draw a filled ring (donut shape).

    Args:
        center (tuple[float, float]): The center of the ring.
        inner_radius (float): Inner radius of the ring.
        outer_radius (float): Outer radius of the ring.
        start_angle (float): Start angle in degrees.
        end_angle (float): End angle in degrees.
        segments (int): Number of segments.
        color (Color): The color of the ring.
    """
    rl.DrawRing(
        (center[0], center[1]),
        inner_radius,
        outer_radius,
        start_angle,
        end_angle,
        segments,
        (color.r, color.g, color.b, color.a),
    )


def draw_ring_lines(
    center: tuple[float, float],
    inner_radius: float,
    outer_radius: float,
    start_angle: float,
    end_angle: float,
    segments: int,
    color: Color,
) -> None:
    """
    Draw ring outline.

    Args:
        center (tuple[float, float]): The center of the ring.
        inner_radius (float): Inner radius of the ring.
        outer_radius (float): Outer radius of the ring.
        start_angle (float): Start angle in degrees.
        end_angle (float): End angle in degrees.
        segments (int): Number of segments.
        color (Color): The color of the ring.
    """
    rl.DrawRingLines(
        (center[0], center[1]),
        inner_radius,
        outer_radius,
        start_angle,
        end_angle,
        segments,
        (color.r, color.g, color.b, color.a),
    )


def draw_line_bezier(
    start: tuple[float, float],
    end: tuple[float, float],
    thickness: float,
    color: Color,
) -> None:
    """
    Draw a cubic bezier line.

    Args:
        start (tuple[float, float]): Start position.
        end (tuple[float, float]): End position.
        thickness (float): Line thickness.
        color (Color): The color of the line.
    """
    rl.DrawLineBezier(
        (start[0], start[1]),
        (end[0], end[1]),
        thickness,
        (color.r, color.g, color.b, color.a),
    )


def draw_rectangle_gradient_v(
    rect: Rect,
    top_color: Color,
    bottom_color: Color,
) -> None:
    """
    Draw a rectangle with vertical gradient.

    Args:
        rect (Rect): The rectangle to draw.
        top_color (Color): Color at the top.
        bottom_color (Color): Color at the bottom.
    """
    rl.DrawRectangleGradientV(
        int(rect.x),
        int(rect.y),
        int(rect.width),
        int(rect.height),
        (top_color.r, top_color.g, top_color.b, top_color.a),
        (bottom_color.r, bottom_color.g, bottom_color.b, bottom_color.a),
    )


def draw_rectangle_gradient_h(
    rect: Rect,
    left_color: Color,
    right_color: Color,
) -> None:
    """
    Draw a rectangle with horizontal gradient.

    Args:
        rect (Rect): The rectangle to draw.
        left_color (Color): Color at the left.
        right_color (Color): Color at the right.
    """
    rl.DrawRectangleGradientH(
        int(rect.x),
        int(rect.y),
        int(rect.width),
        int(rect.height),
        (left_color.r, left_color.g, left_color.b, left_color.a),
        (right_color.r, right_color.g, right_color.b, right_color.a),
    )


def draw_rectangle_gradient_ex(
    rect: Rect,
    top_left: Color,
    bottom_left: Color,
    top_right: Color,
    bottom_right: Color,
) -> None:
    """
    Draw a rectangle with 4-corner gradient.

    Args:
        rect (Rect): The rectangle to draw.
        top_left (Color): Color at the top-left corner.
        bottom_left (Color): Color at the bottom-left corner.
        top_right (Color): Color at the top-right corner.
        bottom_right (Color): Color at the bottom-right corner.
    """
    rl.DrawRectangleGradientEx(
        (rect.x, rect.y, rect.width, rect.height),
        (top_left.r, top_left.g, top_left.b, top_left.a),
        (bottom_left.r, bottom_left.g, bottom_left.b, bottom_left.a),
        (top_right.r, top_right.g, top_right.b, top_right.a),
        (bottom_right.r, bottom_right.g, bottom_right.b, bottom_right.a),
    )


def draw_pixel(
    position: tuple[float, float],
    color: Color,
) -> None:
    """
    Draw a single pixel.

    Args:
        position (tuple[float, float]): Position of the pixel.
        color (Color): The color of the pixel.
    """
    rl.DrawPixel(
        int(position[0]),
        int(position[1]),
        (color.r, color.g, color.b, color.a),
    )


# Stencil mask functions


def init_stencil() -> bool:
    """
    Initialize stencil buffer functions.
    Must be called after the OpenGL context is created.

    Returns:
        bool: True if initialization was successful.
    """
    return _stencil.init_stencil()


def is_stencil_available() -> bool:
    """
    Check if stencil buffer is initialized and available.

    Returns:
        bool: True if stencil is available.
    """
    return _stencil.is_stencil_available()


def begin_stencil_mask() -> None:
    """
    Begin defining a stencil mask.
    Draw shapes after this call to define the mask area.
    The shapes drawn will not be visible - only the mask is written.
    """
    _stencil.begin_stencil_mask()


def end_stencil_mask() -> None:
    """
    End defining the stencil mask.
    After this call, subsequent draws will only appear where the mask was drawn.
    """
    _stencil.end_stencil_mask()


def end_stencil_mask_inverse() -> None:
    """
    End defining the stencil mask with inverse mode.
    After this call, subsequent draws will only appear where the mask was NOT drawn.
    """
    _stencil.end_stencil_mask_inverse()


def end_stencil_mode() -> None:
    """
    Disable stencil testing and return to normal rendering.
    Call this after you're done drawing masked content.
    """
    _stencil.end_stencil_mode()


# Streaming texture functions (PBO-based for video/dynamic content)


def init_streaming() -> bool:
    """
    Initialize PBO streaming functions.
    Must be called after the OpenGL context is created.

    Returns:
        bool: True if initialization was successful.
    """
    return _streaming.init_streaming()


def is_streaming_available() -> bool:
    """
    Check if PBO streaming is initialized and available.

    Returns:
        bool: True if streaming is available.
    """
    return _streaming.is_streaming_available()


def create_streaming_texture(
    width: int, height: int, channels: int = 4
) -> Optional[_streaming.StreamingTexture]:
    """
    Create a streaming texture with double-buffered PBOs for async updates.

    Args:
        width: Texture width in pixels.
        height: Texture height in pixels.
        channels: Number of color channels (3 for RGB, 4 for RGBA).

    Returns:
        StreamingTexture object or None if failed.
    """
    return _streaming.create_streaming_texture(width, height, channels)


def update_streaming_texture(
    streaming: _streaming.StreamingTexture, pixels: bytes | bytearray | memoryview
) -> bool:
    """
    Update a streaming texture with new pixel data using PBO double buffering.

    Args:
        streaming: The StreamingTexture to update.
        pixels: Raw pixel data (RGB or RGBA bytes).

    Returns:
        bool: True if update was successful.
    """
    return _streaming.update_streaming_texture(streaming, pixels)


def get_streaming_texture(streaming: _streaming.StreamingTexture) -> ArepyTexture:
    """
    Get the ArepyTexture for drawing.

    Args:
        streaming: The StreamingTexture.

    Returns:
        ArepyTexture that can be used with draw_texture().
    """
    return _streaming.get_texture(streaming)


def destroy_streaming_texture(streaming: _streaming.StreamingTexture) -> None:
    """
    Clean up streaming texture resources.

    Args:
        streaming: The StreamingTexture to destroy.
    """
    _streaming.destroy_streaming_texture(streaming)
