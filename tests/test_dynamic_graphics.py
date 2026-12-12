from unittest.mock import Mock

import numpy as np
import pytest

from arepy import (
    ArepyShader,
    ArepyTexture,
    Light2D,
    LightBatch2D,
    Material2D,
    PixelBuffer,
    Rect,
)
from arepy import ShaderUniformType as U


def test_pixel_upload_is_bounded_and_unpacks_strided_rows():
    renderer = Mock()
    renderer.create_pixel_texture.side_effect = [
        ArepyTexture(1, (7, 5)),
        ArepyTexture(2, (256, 1)),
    ]
    source = np.arange(35, dtype=np.uint8).reshape(5, 7)
    buffer = PixelBuffer(renderer, 7, 5, indexed=True, pixels=source)
    buffer.set_palette([[1, 2, 3]])
    palette = renderer.create_pixel_texture.call_args.args[0]
    assert palette[0, 0].tolist() == [1, 2, 3, 255]
    assert not palette[0, 1:].any()
    assert buffer.upload((2, 1, 3, 2)) == 6
    texture, x, y, data = renderer.update_pixel_texture.call_args.args
    assert texture is buffer.texture and (x, y) == (2, 1) and data.flags.c_contiguous
    np.testing.assert_array_equal(data, source[1:3, 2:5])
    for rect in ((6, 4, 2, 1), (-1, 0, 1, 1), (0, 0, 1, 0)):
        with pytest.raises(ValueError):
            buffer.upload(rect)
    renderer.compile_shader.return_value = ArepyShader(1)
    buffer.draw(Rect(0, 0, 14, 10))
    buffer.close()
    buffer.close()
    assert renderer.unload_texture.call_count == 2
    renderer.unload_shader.assert_called_once()
    with pytest.raises(RuntimeError):
        buffer.upload()


def test_shared_shader_restores_values_and_rebinds_textures():
    renderer = Mock()
    shader = ArepyShader(1)
    a, b = Material2D(shader), Material2D(shader)
    a.set("time", U.FLOAT, 1.0)
    a.set("image", U.SAMPLER2D, ArepyTexture(1, (1, 1)))
    b.set("time", U.FLOAT, 2.0)
    for material in [a, a, b, a]:
        with material.bind(renderer):
            pass
    calls = renderer.set_shader_value.call_args_list
    assert [c.args[3] for c in calls if c.args[2] == "time"] == [1.0, 2.0, 1.0]
    assert sum(c.args[2] == "image" for c in calls) == 3
    with pytest.raises(RuntimeError), a.bind(renderer):
        raise RuntimeError
    assert renderer.end_shader_mode.call_count == 5


def test_lights_cull_and_batch_with_bounded_capacity():
    lights = [
        Light2D(-10, 1, 2),
        Light2D(0, 0, 1, intensity=0),
        Light2D(1, 1, 2),
        Light2D(11, 5, 2),
        Light2D(4, 4, 3),
    ]
    batch = LightBatch2D(2)
    renderer = Mock()
    material = Material2D(ArepyShader(1))
    for _ in range(2):
        batch.apply(material, lights, Rect(0, 0, 10, 10))
        with material.bind(renderer):
            pass
    assert (batch.count, batch.dropped) == (2, 1)
    renderer.set_shader_array.assert_called_once()
    values = renderer.set_shader_array.call_args.args[-1]
    assert values.shape == (4, 4)
    assert values[::2, 0].tolist() == [1, 11]
    lights[2].x = 5
    batch.apply(material, lights, Rect(0, 0, 10, 10))
    with material.bind(renderer):
        pass
    assert renderer.set_shader_array.call_count == 2
    assert values[0, 0] == 1
    batch.apply(material, [], Rect(0, 0, 10, 10))
    with material.bind(renderer):
        pass
    assert renderer.set_shader_value.call_args.args[-1] == 0
    with pytest.raises(ValueError):
        material.set_array("bad", U.VEC4, [[1.0, 2.0]])
