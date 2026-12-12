from unittest.mock import Mock

import pytest

from arepy.engine.audio import ArepyMusic, ArepySound
from arepy.engine.integrations.raylib.audio import audio_device


def test_desktop_device_can_report_an_unavailable_output(monkeypatch):
    backend = Mock()
    backend.IsAudioDeviceReady.side_effect = [False, True]
    monkeypatch.setattr(audio_device, "rl", backend)
    assert not audio_device.is_device_ready()
    assert audio_device.is_device_ready()


@pytest.mark.parametrize("balance, expected", [(-4, -1), (-0.5, -0.5), (0, 0), (3, 1)])
def test_desktop_stereo_balance_preserves_signed_pan(monkeypatch, balance, expected):
    backend = Mock()
    monkeypatch.setattr(audio_device, "rl", backend)
    sample, stream = object(), object()
    audio_device.set_sound_pan(ArepySound(sample), balance)
    audio_device.set_music_pan(ArepyMusic(stream), balance)
    backend.SetSoundPan.assert_called_once_with(sample, expected)
    backend.SetMusicPan.assert_called_once_with(stream, expected)
