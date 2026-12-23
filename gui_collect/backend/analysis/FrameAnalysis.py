import json
import logging
import re
import shutil
import time
import traceback
import struct
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Iterable, Optional, Sequence, TypedDict

from gui_collect.backend.config.Config import Config
from gui_collect.backend.utils.buffer_utils.buffer_decoder import (
    collect_binary_buffer_data,
    get_byte_width,
)
from gui_collect.backend.utils.buffer_utils.buffer_encoder import (
    interleave_binary_buffers,
    merge_buffers,
    merge_buffers_binary,
)
from gui_collect.backend.utils.buffer_utils.buffer_reader import (
    get_buffer_elements,
)
from gui_collect.backend.utils.buffer_utils.exceptions import InvalidTextBufferException
from gui_collect.backend.utils.buffer_utils.structs import (
    BLEND_1VGX_FMT,
    BLEND_2VGX_FMT,
    BLEND_4VGX_FMT,
    POSITION_EXTRA_TANGENT_FMT,
    POSITION_FMT,
    SKDELTAS_FMT,
    BufferElement,
    VertexBuffer,
)
from gui_collect.common import open_folder
from .JsonBuilder import JsonBuilder, JsonComponent
from .LogAnalysis import LogAnalysis
from .wine_symlinks import create_wine_symlinks
from .component_export import (
    write_component_buffers,
    write_component_sk_buffer,
    write_component_textures,
)
from .structs import CollectionOptions, Component, ComponentTextures, ShapekeyOffset

logger = logging.getLogger(__name__)


HALF_FLOAT_ATTRIBUTE = re.compile(r"(?:[RGBA]16)+_FLOAT")
HALF_EXPONENT_MASK = 0x7C00
HALF_MANTISSA_MASK = 0x03FF

# High bytes whose exponent bits are not all set: such a half float is neither NaN nor infinite.
FINITE_HALF_HIGH_BYTES = bytes(
    high for high in range(256) if (high << 8) & HALF_EXPONENT_MASK != HALF_EXPONENT_MASK
)

# Formats whose bytes can be copied because decoding and re-encoding gives them back.
# Half floats holding a NaN are the exception: Python older than 3.14 changes NaN payloads.
RAW_ATTRIBUTE = re.compile(
    r"(?:(?:[RGBA]8)+|(?:[RGBA]16)+|(?:[RGBA]32)+)_(?:UINT|SINT)"
    r"|(?:(?:[RGBA]8)+|(?:[RGBA]16)+)_(?:UNORM|SNORM)"
    r"|(?:[RGBA]32)+_FLOAT"
    r"|" + HALF_FLOAT_ATTRIBUTE.pattern
)


@dataclass(frozen=True)
class BufferInput:
    path: Path
    stride: int
    elements: list[BufferElement]

    @cached_property
    def byte_size(self) -> int:
        return self.path.stat().st_size

    @property
    def vertex_count(self) -> int:
        return self.byte_size // self.stride

    def can_copy_rows(self, vertex_count: int) -> bool:
        return (
            vertex_count > 0
            and self.byte_size == vertex_count * self.stride
            and sum(get_byte_width(element.Format) for element in self.elements) == self.stride
            and all(RAW_ATTRIBUTE.fullmatch(element.Format) for element in self.elements)
            and all(get_byte_width(element.Format) == element.ByteWidth for element in self.elements)
        )


class ShapekeyArguments(TypedDict, total=False):
    shapekey_buffer_path: Path
    shapekey_cb_paths: list[Path]


class FrameAnalysis:
    def __init__(self, frame_analysis_path: Path) -> None:
        logger.info("Starting Frame Analysis: <PATH>%s</PATH>\n", frame_analysis_path)
        self.path = frame_analysis_path
        create_wine_symlinks(self.path)
        self.log_analysis = LogAnalysis(self.path)
        self.cfg = Config.get_instance().data

    def extract(
        self,
        input_component_hashes: Iterable[str],
        input_component_names: Iterable[str],
        input_components_options: Iterable[CollectionOptions],
        game: str = "zzz",
        reverse_shapekeys: bool = False,
    ) -> Optional[list[Component]]:
        if self.log_analysis.log_data is None:
            logger.error("Log Analysis Failed!")
            return None

        components: list[Component] = []
        for name, target_hash, options in zip(
            input_component_names, input_component_hashes, input_components_options
        ):
            c = Component(name=name, options=options)

            logger.info(
                "Extracting model data of [%s]%s",
                target_hash,
                f" - {name}" if name else "",
            )
            try:
                self.log_analysis.extract(
                    c, target_hash, game=game, reverse_shapekeys=reverse_shapekeys
                )
                c.print()
            except (BufferError, ZeroDivisionError):
                logger.error("Log Analysis Failed!")
                return None
            except Exception as X:
                logger.error("Log Analysis Failed: %s", X)
                logger.error("%s", traceback.format_exc())
                return None

            components.append(c)

        if missing_count := self.log_analysis.missing_texture_count:
            logger.warning("Skipped missing texture files or broken links: %d", missing_count)

        for c in components:
            if game != "gi" or (game == "gi" and (len(c.object_indices) > 4 or c.name)):
                # fmt: off
                c.object_classification = [
                    "A", "B", "C", "D", "E", "F", "G", "H", "I",
                    "J", "K", "L", "M", "N", "O", "P", "Q", "R",
                    "S", "T", "U", "V", "W", "X", "Y", "Z",
                    "A1", "B1", "C1", "D1", "E1", "F1", "G1", "H1", "I1",
                    "J1", "K1", "L1", "M1", "N1", "O1", "P1", "Q1", "R1",
                    "S1", "T1", "U1", "V1", "W1", "X1", "Y1", "Z1",
                ]
            # fmt: on
            else:
                c.object_classification = ["Head", "Body", "Dress", "Extra"]

        return components

    def _position_input(
        self,
        buffer_paths: list[Path],
        buffer_stride: Optional[int] = None,
    ) -> Optional[BufferInput]:
        if len(buffer_paths) == 0:
            return None

        if buffer_stride is None:
            buffer_elements = POSITION_FMT
        else:
            buffer_elements = {40: POSITION_FMT, 56: POSITION_EXTRA_TANGENT_FMT}[
                buffer_stride
            ]

        if txt_buffer_paths := [p for p in buffer_paths if p.suffix != ".buf"]:
            try:
                buffer_stride, buffer_elements = get_buffer_elements(txt_buffer_paths)
            except InvalidTextBufferException:
                logger.info(
                    f"<WARNING>WARNING: SKIPPING Invalid POSITION text buffer!</WARNING>"
                )
                for p in buffer_paths:
                    logger.info(
                        f"<WARNING>{p.name}</WARNING>", extra={"TIMESTAMP": False}
                    )

        if buffer_stride is None:
            raise InvalidTextBufferException("Position buffer stride is unavailable")

        return BufferInput(buffer_paths[0].with_suffix(".buf"), buffer_stride, buffer_elements)

    def _blend_input(
        self, path: Optional[Path], expected_vertex_count: int
    ) -> Optional[BufferInput]:
        if path is None:
            return None

        buffer_path = path.with_suffix(".buf")
        size = buffer_path.stat().st_size
        formats = [(32, BLEND_4VGX_FMT), (16, BLEND_2VGX_FMT), (4, BLEND_1VGX_FMT)]
        stride, elements = next(
            (layout for layout in formats if size // layout[0] == expected_vertex_count),
            formats[-1],
        )
        return BufferInput(buffer_path, stride, elements)

    def _texcoord_input(self, buffer_paths: list[Path]) -> Optional[BufferInput]:
        if not buffer_paths:
            return None

        try:
            stride, elements = get_buffer_elements(buffer_paths)
        except InvalidTextBufferException:
            logger.warning("WARNING: SKIPPING Invalid TEXCOORD text buffer!")
            for path in buffer_paths:
                logger.warning("%s", path.name, extra={"TIMESTAMP": False})
            return None

        return BufferInput(buffer_paths[0].with_suffix(".buf"), stride, elements)

    def get_sk_offsets(self, shapekey_buffer_path: Path) -> list[ShapekeyOffset]:
        record_format = "<I9f"
        record_size = struct.calcsize(record_format)
        offsets: list[ShapekeyOffset] = []
        start = 0
        count = 0
        previous_index = -1

        with shapekey_buffer_path.open("rb") as buffer:
            while len(chunk := buffer.read(record_size)) == record_size:
                vertex_index = struct.unpack_from("<I", chunk)[0]
                if vertex_index <= previous_index:
                    offsets.append({"offset": start, "count": count - start})
                    start = count

                previous_index = vertex_index
                count += 1

        if count:
            offsets.append({"offset": start, "count": count - start})
        return offsets

    def export(
        self,
        export_name: str,
        components: Sequence[Component],
        textures: Optional[Sequence[ComponentTextures]] = None,
        *,
        game: str,
    ) -> None:
        json_builder = JsonBuilder()

        game_config = self.cfg.game[game]
        game_options = game_config.game_options
        extract_path = Path(game_config.extract_path, export_name)
        if game_options.clean_extract_folder and extract_path.exists():
            shutil.rmtree(extract_path)
        extract_path.mkdir(parents=True, exist_ok=True)

        binary_export = self.cfg.export_binary_buffers
        if binary_export:
            logger.info(
                "Exporting index and vertex data as binary .buf files, "
                "with format headers merged into a single .fmt file"
            )

        st = time.time()

        for i, component in enumerate(components):
            options = component.options
            logger.info(f"Exporting [{component.ib_hash}] - {component.name}")
            logger.info(
                (
                    f"collect_model_data = {options['collect_model_data']}, "
                    f"collect_model_hashes = {options['collect_model_hashes']} "
                ),
                extra={"TIMESTAMP": False},
            )
            logger.info(
                (
                    f"collect_texture_data = {options['collect_texture_data']}, "
                    f"collect_texture_hashes = {options['collect_texture_hashes']}"
                ),
                extra={"TIMESTAMP": False},
            )

            include_metadata = (
                options["collect_model_hashes"] or options["collect_texture_hashes"]
            )
            component_textures = (
                textures[i]
                if textures and (include_metadata or options["collect_texture_data"])
                else None
            )

            metadata = None
            if include_metadata:
                metadata = json_builder.add_component(component, component_textures, game)

            vb_header, vb_binary, sk_offsets = None, None, []
            if options["collect_model_data"]:
                vb_header, vb_binary, sk_offsets = self._prepare_model_export(
                    export_name, extract_path, component, metadata, binary_export
                )

            if options["collect_texture_data"] and component_textures is not None:
                write_component_textures(
                    export_name, extract_path, component, component_textures
                )

            if vb_header:
                write_component_buffers(
                    export_name, extract_path, component, vb_header, vb_binary, sk_offsets
                )

        json_out = json.dumps(json_builder.build(), indent=4)
        (extract_path / "hash.json").write_text(json_out)

        logger.info("Export done: {:.3}s".format(time.time() - st))

        if game_options.delete_frame_analysis:
            shutil.rmtree(self.path)
            logger.info(
                "Deleted frame analysis <PATH>%s</PATH>", str(self.path.absolute())
            )

        if game_options.open_extract_folder:
            open_folder(extract_path)
            logger.info(
                "Opening <PATH>%s</PATH> with File Explorer", extract_path.absolute()
            )

    def _prepare_model_export(
        self,
        export_name: str,
        extract_path: Path,
        component: Component,
        metadata: Optional[JsonComponent],
        binary_export: bool,
    ) -> tuple[Optional[str], Optional[bytes], list[ShapekeyOffset]]:
        position_paths = (
            [component.position_path]
            if component.position_path
            else component.backup_position_paths
        )
        texcoord_paths = (
            [component.texcoord_path]
            if component.texcoord_path
            else component.backup_texcoord_paths
        )
        position_stride = None
        if component.position_path and component.blend_path:
            position_stride = _infer_position_stride(
                component.position_path, component.blend_path
            )

        position = self._position_input(position_paths or [], position_stride)
        blend = self._blend_input(
            component.blend_path, position.vertex_count if position else 0
        )
        texcoord = self._texcoord_input(texcoord_paths or [])

        if metadata is not None:
            if not position or not position.vertex_count:
                metadata.position_vb = ""
            if not blend or not blend.vertex_count:
                metadata.blend_vb = ""
            if not texcoord or not texcoord.vertex_count:
                metadata.texcoord_vb = ""

        shapekey_args: ShapekeyArguments = {}
        if component.shapekey_buffer_path and component.shapekey_cb_paths:
            shapekey_args = {
                "shapekey_buffer_path": component.shapekey_buffer_path,
                "shapekey_cb_paths": component.shapekey_cb_paths,
            }

        logger.info(
            "Constructing combined buffer for [%s] - %s",
            component.ib_hash,
            component.name,
        )
        vb_merged, vb_binary = _build_vertex_buffer(
            [source for source in (position, blend, texcoord) if source],
            position,
            shapekey_args,
            binary_export,
        )

        sk_offsets: list[ShapekeyOffset] = []
        if component.shapekey_buffer_path:
            sk_offsets = self.get_sk_offsets(component.shapekey_buffer_path)
            sk_buffer = None
            if not binary_export:
                sk_input = BufferInput(
                    component.shapekey_buffer_path.with_suffix(".buf"), 40, SKDELTAS_FMT
                )
                sk_data = _decode_vertex_buffer(sk_input)
                if sk_data:
                    sk_buffer = merge_buffers([sk_data], [SKDELTAS_FMT])
            write_component_sk_buffer(
                export_name,
                extract_path,
                component,
                component.shapekey_buffer_path,
                sk_buffer,
                sk_offsets,
                binary_export,
            )

        return vb_merged, vb_binary, sk_offsets


def _decode_vertex_buffer(
    source: BufferInput, shapekey_args: Optional[ShapekeyArguments] = None
) -> VertexBuffer:
    return collect_binary_buffer_data(
        source.path, [element.Format for element in source.elements],
        source.stride, **(shapekey_args or {}),
    )


def _build_vertex_buffer(
    inputs: list[BufferInput],
    position: Optional[BufferInput],
    shapekey_args: ShapekeyArguments,
    binary_export: bool,
) -> tuple[Optional[str], Optional[bytes]]:
    if not inputs:
        return None, None

    vertex_count = inputs[0].vertex_count
    if binary_export and not shapekey_args and all(
        source.can_copy_rows(vertex_count) for source in inputs
    ):
        raw_buffers = [
            (source.path.read_bytes(), source.stride, source.elements) for source in inputs
        ]
        if all(len(data) == vertex_count * stride for data, stride, _ in raw_buffers) and not any(
            _has_half_nan(*raw_buffer) for raw_buffer in raw_buffers
        ):
            return interleave_binary_buffers(raw_buffers, vertex_count)

    buffers: list[VertexBuffer] = []
    layouts: list[list[BufferElement]] = []
    for source in inputs:
        data = _decode_vertex_buffer(source, shapekey_args if source is position else None)
        if data and source.elements:
            buffers.append(data)
            layouts.append(source.elements)

    if not buffers:
        return None, None
    if binary_export:
        return merge_buffers_binary(buffers, layouts)
    return merge_buffers(buffers, layouts), None


def _has_half_nan(data: bytes, stride: int, elements: list[BufferElement]) -> bool:
    offset = 0
    for element in elements:
        if HALF_FLOAT_ATTRIBUTE.fullmatch(element.Format):
            for start in range(offset, offset + element.ByteWidth, 2):
                if _column_has_half_nan(data, stride, start):
                    return True

        offset += element.ByteWidth

    return False


def _column_has_half_nan(data: bytes, stride: int, start: int) -> bool:
    """Check the little-endian half float found at `start` in every row."""
    high_bytes = data[start + 1 :: stride]

    # Deleting bytes runs in C, so a column without NaN or infinity costs no Python loop.
    if not high_bytes.translate(None, delete=FINITE_HALF_HIGH_BYTES):
        return False

    values = (high << 8 | low for low, high in zip(data[start::stride], high_bytes))
    return any(
        value & HALF_EXPONENT_MASK == HALF_EXPONENT_MASK and value & HALF_MANTISSA_MASK
        for value in values
    )


def _infer_position_stride(position_path: Path, blend_path: Path) -> int:
    # HSR position and blend buffers share a vertex count, so the size ratio
    # uniquely identifies the corresponding pair of supported strides.
    position_size = position_path.with_suffix(".buf").stat().st_size
    blend_size = blend_path.with_suffix(".buf").stat().st_size
    position_blend_ratio = {
        1.25: (40, 32),
        2.5: (40, 16),
        10: (40, 4),
        1.75: (56, 32),
        3.5: (56, 16),
        14: (56, 4),
    }
    try:
        position_stride, blend_stride = position_blend_ratio[position_size / blend_size]
    except KeyError:
        logger.error("Position size: %s", position_size)
        logger.error("Blend size: %s", blend_size)
        raise Exception(
            "Unexpected position and blend buffer sizes given known strides"
        )

    logger.debug(
        f"Inferred position stride={position_stride} and blend stride={blend_stride}"
    )
    logger.debug(f"Vertex Count = {position_size // position_stride}")
    return position_stride
