import logging
import subprocess
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Optional

from gui_collect.common.file_explorer import _SYSTEM

from ...analysis.structs import Texture

if TYPE_CHECKING:
    from PIL import Image

logger = logging.getLogger(__name__)

PreviewData = tuple[bytes, int, int]


def read_preview(texture: Texture, max_width: int, temp_dir: Path) -> Optional[PreviewData]:
    path = texture.path
    # Resolve labels here so a texdiag fallback never runs in a widget callback.
    try:
        texture.load_format()
        return _pillow_preview(path, max_width)
    except Exception:
        logger.debug("Pillow preview unavailable for %s", path, exc_info=True)

    if _SYSTEM == "Windows":
        return _directx_preview(texture, max_width, temp_dir)
    return None


def _pillow_preview(path: Path, max_width: int) -> PreviewData:
    from PIL import Image

    from .dds_decode import (
        decode_sampled_blocks,
        read_image_bytes,
        read_uncompressed_rgb,
    )

    data = read_image_bytes(path)
    rgb = read_uncompressed_rgb(data)
    if rgb is not None:
        return _encode_preview(rgb, get_max_fit(*rgb.size, max_width))

    with Image.open(BytesIO(data)) as image:
        size = get_max_fit(*image.size, max_width)

        rgb = decode_sampled_blocks(data, image, size)
        if rgb is None:
            rgb = image.convert("RGB")
        return _encode_preview(rgb, size)


def _encode_preview(rgb: "Image.Image", size: tuple[int, int]) -> PreviewData:
    from PIL import Image

    if rgb.size != size:
        rgb = rgb.resize(size, Image.Resampling.NEAREST)

    # PPM loads into Tk about twice as fast as PNG, and the preview has no alpha.
    output = BytesIO()
    rgb.save(output, format="PPM")
    return output.getvalue(), *size


def _directx_preview(
    texture: Texture, max_width: int, temp_dir: Path
) -> Optional[PreviewData]:
    path = texture.path
    try:
        metadata = texture.source.load_metadata()
        if "width" in metadata and "height" in metadata:
            width, height = int(metadata["width"]), int(metadata["height"])
        else:
            width, height = texture.dimensions
        width, height = get_max_fit(width, height, max_width)

        with TemporaryDirectory(dir=temp_dir) as directory:
            output = Path(directory)
            subprocess.run(
                _texconv_args(path, output, max_width, width, height),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=30,
            )
            return (output / f"{path.stem}.{max_width}.png").read_bytes(), width, height
    except (OSError, ValueError, KeyError, ZeroDivisionError, subprocess.SubprocessError):
        logger.debug("DirectXTex preview unavailable for %s", path, exc_info=True)
        return None


def _texconv_args(
    texture_filepath: Path, temp_dir: Path, max_width: int, width: int, height: int
) -> list[str]:
    return [
        str(Path("modules", "texconv.exe").absolute()),
        str(texture_filepath.absolute()),
        "-y",
        "-sx",
        f".{max_width}",  # Text string to attach to the end of the resulting texture's name
        "-sepalpha",  # useful if we're resizing in this step
        "-swizzle",
        "rgb1",  # Set alpha channel to 1
        "-m",
        "1",  # No mip maps
        "-if",
        "POINT",  # Image filter used for resizing
        "-w",
        str(width),
        "-h",
        str(height),
        "-ft",
        "png",
        "-o",
        str(temp_dir.absolute()),
    ]


def get_max_fit(width: int, height: int, max_side: int) -> tuple[int, int]:
    if min(width, height, max_side) <= 0:
        raise ValueError("Preview dimensions must be positive")

    ratio = max_side / max(width, height)
    return max(1, int(width * ratio)), max(1, int(height * ratio))
