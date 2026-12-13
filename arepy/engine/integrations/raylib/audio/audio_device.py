from os import PathLike
from pathlib import Path

import raylib as rl

from arepy.engine.audio import ArepyMusic, ArepySound
from arepy.runtime_assets import read_media


def init_device() -> None:
    rl.InitAudioDevice()


def is_device_ready() -> bool:
    """Return whether the desktop backend has an audio output."""
    return bool(rl.IsAudioDeviceReady())


def load_sound(path: PathLike[str]) -> ArepySound:
    data = read_media(path)
    if data is None:
        return ArepySound(rl.LoadSound(str(path).encode("utf-8")))
    wave = rl.LoadWaveFromMemory(Path(path).suffix.encode(), data, len(data))
    if not rl.IsWaveValid(wave):
        raise ValueError(f"Cannot decode sound: {path}")
    try:
        sound = rl.LoadSoundFromWave(wave)
        if not rl.IsSoundValid(sound):
            raise RuntimeError(f"Cannot create sound: {path}")
        return ArepySound(sound)
    finally:
        rl.UnloadWave(wave)


def play_sound(sound: ArepySound) -> None:
    rl.PlaySound(sound._ref)  # type: ignore


def is_sound_playing(sound: ArepySound) -> bool:
    return rl.IsSoundPlaying(sound._ref)  # type: ignore


def stop_sound(sound: ArepySound) -> None:
    rl.StopSound(sound._ref)  # type: ignore


def resume_sound(sound: ArepySound) -> None:
    rl.ResumeSound(sound._ref)  # type: ignore


def set_sound_pitch(sound: ArepySound, pitch: float) -> None:
    rl.SetSoundPitch(sound._ref, pitch)  # type: ignore


def set_sound_volume(sound: ArepySound, volume: float) -> None:
    rl.SetSoundVolume(sound._ref, volume)  # type: ignore


def set_sound_pan(sound: ArepySound, pan: float) -> None:
    """Position a voice on the stereo field. Zero is the centre."""
    rl.SetSoundPan(sound._ref, max(-1.0, min(1.0, pan)))


def unload_sound(sound: ArepySound) -> None:
    rl.UnloadSound(sound._ref)  # type: ignore


def load_music(path: PathLike[str]) -> ArepyMusic:
    data = read_media(path)
    if data is None:
        return ArepyMusic(rl.LoadMusicStream(str(path).encode("utf-8")))
    music = load_music_from_memory(Path(path).suffix, data)
    if music is None:
        raise ValueError(f"Cannot decode music: {path}")
    return music


def load_music_from_memory(file_type: str, data: bytes) -> ArepyMusic | None:
    """Load music from memory buffer.
    
    Args:
        file_type: File extension (e.g., ".wav", ".ogg", ".mp3")
        data: Audio data as bytes
    
    Returns:
        ArepyMusic if successful, None otherwise
    """
    from raylib import ffi
    
    # Create buffer from bytes
    data_buffer = ffi.from_buffer(data)
    
    # LoadMusicStreamFromMemory(const char *fileType, const unsigned char *data, int dataSize)
    music = rl.LoadMusicStreamFromMemory(
        file_type.encode("utf-8"), data_buffer, len(data)
    )
    
    # Check if loaded successfully
    if music.frameCount == 0:
        return None
    
    # Streaming decoders borrow the encoded data until UnloadMusicStream.
    stream = ArepyMusic(music)
    stream._encoded_data = data
    return stream


def play_music(music: ArepyMusic) -> None:
    rl.PlayMusicStream(music._ref)  # type: ignore


def is_music_playing(music: ArepyMusic) -> bool:
    return rl.IsMusicStreamPlaying(music._ref)  # type: ignore


def stop_music(music: ArepyMusic) -> None:
    rl.StopMusicStream(music._ref)  # type: ignore


def pause_music(music: ArepyMusic) -> None:
    rl.PauseMusicStream(music._ref)  # type: ignore


def resume_music(music: ArepyMusic) -> None:
    rl.ResumeMusicStream(music._ref)  # type: ignore


def set_music_volume(music: ArepyMusic, volume: float) -> None:
    rl.SetMusicVolume(music._ref, volume)  # type: ignore


def set_music_pan(music: ArepyMusic, pan: float) -> None:
    """Balance a stereo stream without restarting playback."""
    rl.SetMusicPan(music._ref, max(-1.0, min(1.0, pan)))


def set_music_pitch(music: ArepyMusic, pitch: float) -> None:
    rl.SetMusicPitch(music._ref, pitch)  # type: ignore


def unload_music(music: ArepyMusic) -> None:
    rl.UnloadMusicStream(music._ref)  # type: ignore
    music._encoded_data = None


def update_music_stream(music: ArepyMusic) -> None:
    """Update music stream buffers. Must be called every frame."""
    rl.UpdateMusicStream(music._ref)  # type: ignore


def get_music_time_length(music: ArepyMusic) -> float:
    """Get music time length in seconds."""
    return rl.GetMusicTimeLength(music._ref)  # type: ignore


def get_music_time_played(music: ArepyMusic) -> float:
    """Get current music time played in seconds."""
    return rl.GetMusicTimePlayed(music._ref)  # type: ignore


def seek_music_stream(music: ArepyMusic, position: float) -> None:
    """Seek music to a position in seconds."""
    rl.SeekMusicStream(music._ref, position)  # type: ignore


def close_device() -> None:
    rl.CloseAudioDevice()
