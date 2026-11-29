import logging
import struct
import subprocess
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional

from gui_collect.common.file_explorer import _SYSTEM

from ...analysis.structs import Texture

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

    with Image.open(path) as image:
        width, height = get_max_fit(*image.size, max_width)
        packed = (
            _read_packed_dds_rgba(path, image.width, image.height)
            if image.format == "DDS"
            else None
        )
        if packed is not None:
            image_data = Image.frombytes("RGBA", image.size, packed)
            rgb = image_data.convert("RGB")
        else:
            rgb = image.convert("RGB")
        if rgb.size != (width, height):
            rgb = rgb.resize((width, height), Image.Resampling.NEAREST)

        output = BytesIO()
        rgb.save(output, format="PNG")
        return output.getvalue(), width, height


def _read_packed_dds_rgba(path: Path, width: int, height: int) -> Optional[bytes]:
    # The raw path only accepts a single tightly packed legacy RGBA surface.
    # Other masks, row pitches, mip levels, and DDS variants use Pillow's decoder.
    with path.open("rb") as source:
        header = source.read(128)
        if len(header) != 128 or header[:4] != b"DDS ":
            return None

        fields = struct.unpack("<31I", header[4:])
        header_size, flags, stored_height, stored_width, pitch, depth, mipmaps = fields[:7]
        pixel_format = fields[18:26]
        if (
            header_size != 124
            or not flags & 8
            or (stored_width, stored_height, pitch) != (width, height, width * 4)
            or depth > 1
            or mipmaps > 1
            or fields[27] != 0
            or pixel_format != (32, 65, 0, 32, 0xFF, 0xFF00, 0xFF0000, 0xFF000000)
        ):
            return None

        size = width * height * 4
        pixels = source.read(size + 1)
        return pixels if len(pixels) == size else None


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
