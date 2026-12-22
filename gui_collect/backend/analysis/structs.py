import struct
import logging
import subprocess

from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import BinaryIO, Optional, TypedDict, Union

from gui_collect.backend.utils.texture_utils.texdiag_helper import (
    get_texdiag_info,
    process_PIL,
)


logger = logging.getLogger(__name__)


@dataclass
class TextureSource:
    path: Path
    _metadata: Optional[dict[str, str]] = field(default=None, init=False, repr=False)

    @cached_property
    def size(self) -> int:
        try:
            return self.path.stat().st_size
        except OSError:
            return 0

    @cached_property
    def dimensions(self) -> tuple[int, int]:
        try:
            width, height = read_width_height(self.path)
            if width > 0 and height > 0:
                return width, height
        except (ValueError, OSError, struct.error):
            pass

        try:
            metadata = process_PIL(str(self.path))
            return int(metadata["width"]), int(metadata["height"])
        except (ImportError, OSError, SyntaxError, ValueError, NotImplementedError):
            return 1, 1

    @cached_property
    def mip_count(self) -> Optional[int]:
        try:
            return read_dds_mip_count(self.path)
        except (ValueError, OSError, struct.error):
            return None

    @property
    def pixel_format(self) -> str:
        return (self._metadata or {}).get("format", "???")

    def load_metadata(self) -> dict[str, str]:
        if self._metadata is None:
            try:
                self._metadata = get_texdiag_info(str(self.path))
            except (
                ImportError, OSError, SyntaxError, ValueError, NotImplementedError,
                KeyError, ZeroDivisionError, subprocess.SubprocessError,
            ):
                logger.debug("Could not read texture metadata for %s", self.path, exc_info=True)
                self._metadata = {}

        return self._metadata


class Texture:
    def __init__(
        self,
        filepath: Path,
        *,
        texture_slot: Union[str, int],
        texture_hash: str,
        texture_format: Optional[str] = None,
        contamination: str,
        extension: str,
        bleed: bool,
        source: Optional[TextureSource] = None,
        dhash: Optional[str] = None,
    ) -> None:
        self.source = source if source is not None else TextureSource(filepath)
        self.path = filepath
        self.slot = int(texture_slot)
        self.hash = texture_hash
        self.dhash = dhash
        self.contamination = contamination
        self.extension = extension
        self.bleed = bleed
        self._logged_format = texture_format

    @property
    def pixel_format(self) -> str:
        return self._logged_format or self.source.pixel_format

    def load_format(self) -> None:
        if not self._logged_format:
            self.source.load_metadata()

    @property
    def dimensions(self) -> tuple[int, int]:
        return self.source.dimensions

    def is_contaminated(self) -> bool:
        return bool(self.contamination)

    def is_power_of_two(self) -> bool:
        return all(is_power_of_two(side) for side in self.dimensions)

    def get_size(self) -> int:
        return self.source.size


def is_power_of_two(n):
    return (n != 0) and (n & (n - 1) == 0)


def read_width_height(image_path: Path) -> tuple[int, int]:
    with image_path.open("rb") as image:
        signature = image.read(4)
        if signature == b"DDS ":
            height, width, _ = _read_dds_header(image)
            return width, height

        if signature.startswith(b"\xff\xd8"):
            image.seek(2)
            while image.read(1) == b"\xff":
                marker = image.read(1)
                while marker == b"\xff":
                    marker = image.read(1)

                if not marker or marker in (b"\xd9", b"\xda"):
                    break
                length, = struct.unpack(">H", image.read(2))
                if length < 2:
                    break
                if marker[0] in (0xC0, 0xC1, 0xC2, 0xC3):
                    _, height, width = struct.unpack(">BHH", image.read(5))
                    return width, height
                image.seek(length - 2, 1)

    raise ValueError("Image has no supported dimension header")


def read_dds_mip_count(image_path: Path) -> Optional[int]:
    with image_path.open("rb") as image:
        if image.read(4) != b"DDS ":
            return None

        _, _, mip_count = _read_dds_header(image)
        return max(1, mip_count)


def _read_dds_header(image: BinaryIO) -> tuple[int, int, int]:
    """
    Read height, width and mip count. The stream must be positioned after the signature.
    """
    size, flags, height, width, _, _, mip_count = struct.unpack("<7I", image.read(28))
    if size != 124 or flags & 7 != 7:
        raise ValueError("Invalid DDS header")

    return height, width, mip_count


@dataclass
class ID_Data:
    vs_hash: str = ""
    ps_hash: str = ""
    textures: list[Texture] = field(default_factory=lambda: [])


CollectionOptions = dict[str, bool]
ComponentTextures = dict[int, list[tuple[Texture, str]]]


class ShapekeyOffset(TypedDict):
    offset: int
    count: int


@dataclass
class Component:
    name: str = ""
    options: CollectionOptions = field(default_factory=dict)

    position_path: Optional[Path] = None
    blend_path: Optional[Path] = None
    texcoord_path: Optional[Path] = None

    shapekey_buffer_path: Optional[Path] = None
    shapekey_buffer_hash: str = ""
    shapekey_cb_paths: list[Path] = field(default_factory=lambda: [])
    cs_hash: str = ""
    uav_hash: str = ""

    ids: list[str] = field(default_factory=lambda: [])
    ib_paths: list[Path] = field(default_factory=lambda: [])
    object_indices: list[int] = field(default_factory=lambda: [])
    object_indices_counts: list[int] = field(default_factory=lambda: [])
    object_classification: list[str] = field(default_factory=lambda: [])

    backup_position_paths: Optional[list[Path]] = None
    backup_texcoord_paths: Optional[list[Path]] = None
    backup_draw_vb2_paths: Optional[list[Path]] = None

    tex_index_id: dict[int, str] = field(default_factory=lambda: {})
    draw_data: dict[int, dict[str, ID_Data]] = field(default_factory=lambda: {})

    root_cs_hash: str = ""
    pose_cs_hash: str = ""
    root_vs_hash: str = ""
    draw_hash: str = ""
    position_hash: str = ""
    pre_draw_hash: str = ""
    blend_hash: str = ""
    texcoord_hash: str = ""
    ib_hash: str = ""

    draw_vb2_hash: str = ""

    def print(self, tabs=0):
        s = [
            # '{}Relevant IDs: {}'        .format('\t'*tabs, self.ids),
            "Index Buffer Paths:",
            *[
                "     {:8} - <PATH>{}</PATH>".format(first_index, ib_path.name)
                for ib_path, first_index in zip(self.ib_paths, self.object_indices)
            ],
            "Draw VB0 Path: <PATH>{}</PATH>".format(
                self.backup_position_paths[0].with_suffix(".buf").name
                if self.backup_position_paths
                else ""
            ),
            "Drwa VB1 Path: <PATH>{}</PATH>".format(
                self.backup_texcoord_paths[0].with_suffix(".buf").name
                if self.backup_texcoord_paths
                else ""
            ),
            "Draw VB2 Path: <PATH>{}</PATH>".format(
                self.backup_draw_vb2_paths[0].with_suffix(".buf").name
                if self.backup_draw_vb2_paths
                else ""
            ),
            "",
            "Position Path: <PATH>{}</PATH>".format(
                self.position_path.with_suffix(".buf").name
                if self.position_path
                else ""
            ),
            "Texcoord Path: <PATH>{}</PATH>".format(
                self.texcoord_path.with_suffix(".buf").name
                if self.texcoord_path
                else ""
            ),
            "   Blend Path: <PATH>{}</PATH>".format(
                self.blend_path.with_suffix(".buf").name if self.blend_path else ""
            ),
        ]

        if self.shapekey_buffer_path:
            s.append(
                "Shapekey Path: <PATH>{}</PATH>".format(self.shapekey_buffer_path.name)
            )

        for line in s:
            logger.info(line, extra={"TIMESTAMP": False})
