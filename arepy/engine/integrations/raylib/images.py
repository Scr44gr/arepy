"""Image decoding shared by window icons and textures."""

from os import PathLike
from pathlib import Path

import raylib as rl

from arepy.runtime_assets import read_media


def load_image(path: str | PathLike[str]):
    data = read_media(path)
    if data is None:
        if not Path(path).is_file():
            raise FileNotFoundError(f"Image file not found: {path}")
        return rl.LoadImage(str(path).encode("utf-8"))
    image = rl.LoadImageFromMemory(Path(path).suffix.encode(), data, len(data))
    if not rl.IsImageValid(image):
        raise ValueError(f"Cannot decode image: {path}")
    return image
