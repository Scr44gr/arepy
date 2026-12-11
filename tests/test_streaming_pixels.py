from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np


def test_streaming_accepts_contiguous_views_and_rejects_strides(monkeypatch):
    from arepy.engine.integrations.raylib.renderer import streaming as api

    stream = api.StreamingTexture(1, 2, 2, 4, [2, 3])
    dest = api.ffi.new("unsigned char[]", 16)
    flush = Mock()
    monkeypatch.setattr(api, "_initialized", True)
    monkeypatch.setattr(api, "rl", SimpleNamespace(rlDrawRenderBatchActive=flush))
    functions = {
        name: Mock()
        for name in (
            "glBindBuffer",
            "glBufferData",
            "glUnmapBuffer",
            "glBindTexture",
            "glTexSubImage2D",
        )
    }
    functions["glMapBuffer"] = Mock(return_value=dest)
    monkeypatch.setattr(api, "_gl_funcs", functions)
    pixels = np.arange(16, dtype=np.uint8).reshape((2, 2, 4))
    assert not api.update_streaming_texture(stream, memoryview(pixels[:, ::-1]))
    assert not api.update_streaming_texture(stream, b"")
    flush.assert_not_called()
    for data in (
        pixels.tobytes(),
        bytearray(pixels),
        memoryview(pixels.view(np.uint32)),
    ):
        assert api.update_streaming_texture(stream, data)
        assert api.ffi.buffer(dest)[:] == pixels.tobytes()
    assert flush.call_count == 3
