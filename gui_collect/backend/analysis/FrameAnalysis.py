import json
import logging
import shutil
import time
import traceback
import struct
from pathlib import Path
from typing import Iterable, Optional, Sequence, TypedDict

from gui_collect.backend.config.Config import Config
from gui_collect.backend.utils.buffer_utils.buffer_decoder import (
    collect_binary_buffer_data,
)
from gui_collect.backend.utils.buffer_utils.buffer_encoder import (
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
from .component_export import (
    write_component_buffers,
    write_component_sk_buffer,
    write_component_textures,
)
from .structs import CollectionOptions, Component, ComponentTextures, ShapekeyOffset

logger = logging.getLogger(__name__)


BufferReadResult = tuple[Optional[VertexBuffer], Optional[list[BufferElement]]]


class ShapekeyArguments(TypedDict, total=False):
    shapekey_buffer_path: Path
    shapekey_cb_paths: list[Path]


class FrameAnalysis:
    def __init__(self, frame_analysis_path: Path) -> None:
        logger.info("Starting Frame Analysis: <PATH>%s</PATH>\n", frame_analysis_path)
        self.path = frame_analysis_path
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

    def get_position_data(
        self,
        buffer_paths: list[Path],
        buffer_stride: Optional[int] = None,
        shapekey_args: Optional[ShapekeyArguments] = None,
    ) -> BufferReadResult:
        if len(buffer_paths) == 0:
            return None, None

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

        buffer_path = buffer_paths[0].with_suffix(".buf")
        buffer_formats = [element.Format for element in buffer_elements]
        buffer = collect_binary_buffer_data(
            buffer_path, buffer_formats, buffer_stride, **(shapekey_args or {})
        )

        return buffer, buffer_elements

    def get_blend_data(
        self, buffer_paths: list[Path], expected_vertex_count: int
    ) -> BufferReadResult:
        if len(buffer_paths) == 0:
            return None, None
        logger.debug(
            f"Attempting blend data extraction expecting vertex count = {expected_vertex_count}"
        )
        for buffer_stride, buffer_elements in [
            (32, BLEND_4VGX_FMT),
            (16, BLEND_2VGX_FMT),
            (4, BLEND_1VGX_FMT),
        ]:
            buffer_path = buffer_paths[0].with_suffix(".buf")
            buffer_formats = [element.Format for element in buffer_elements]
            buffer = collect_binary_buffer_data(
                buffer_path, buffer_formats, buffer_stride
            )

            logger.debug(
                f"\tGot {len(buffer)} vertex count with buffer stride = {buffer_stride}"
            )
            if len(buffer) == expected_vertex_count:
                break

        return buffer, buffer_elements

    def get_texcoord_data(self, buffer_paths: list[Path]) -> BufferReadResult:
        if len(buffer_paths) == 0:
            return None, None

        try:
            buffer_stride, buffer_elements = get_buffer_elements(buffer_paths)
        except InvalidTextBufferException:
            logger.warning(f"WARNING: SKIPPING Invalid TEXCOORD text buffer!")
            for p in buffer_paths:
                logger.warning(f"%s", p.name, extra={"TIMESTAMP": False})
            return None, None
        else:
            buffer_path = buffer_paths[0].with_suffix(".buf")
            buffer_formats = [element.Format for element in buffer_elements]
            buffer = collect_binary_buffer_data(
                buffer_path, buffer_formats, buffer_stride
            )

            return buffer, buffer_elements

    def get_sk_data(self, buffer_paths: list[Path]) -> BufferReadResult:
        if len(buffer_paths) == 0:
            return None, None

        buffer_stride = 40
        buffer_elements = SKDELTAS_FMT

        buffer_path = buffer_paths[0].with_suffix(".buf")
        buffer_formats = [element.Format for element in buffer_elements]
        buffer = collect_binary_buffer_data(
            buffer_path, buffer_formats, buffer_stride
        )

        return buffer, buffer_elements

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
        blend_paths = [component.blend_path] if component.blend_path else []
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

        position_data, position_elements = self.get_position_data(
            position_paths or [],
            position_stride,
            {
                "shapekey_buffer_path": component.shapekey_buffer_path,
                "shapekey_cb_paths": component.shapekey_cb_paths,
            }
            if component.shapekey_buffer_path and component.shapekey_cb_paths
            else {},
        )
        blend_data, blend_elements = self.get_blend_data(
            blend_paths, len(position_data or [])
        )
        texcoord_data, texcoord_elements = self.get_texcoord_data(texcoord_paths or [])

        if metadata is not None:
            if not position_data:
                metadata.position_vb = ""
            if not blend_data:
                metadata.blend_vb = ""
            if not texcoord_data:
                metadata.texcoord_vb = ""

        buffers: list[VertexBuffer] = []
        elements: list[list[BufferElement]] = []
        for data, layout in (
            (position_data, position_elements),
            (blend_data, blend_elements),
            (texcoord_data, texcoord_elements),
        ):
            if data and layout:
                buffers.append(data)
                elements.append(layout)

        logger.info(
            "Constructing combined buffer for [%s] - %s",
            component.ib_hash,
            component.name,
        )
        vb_merged, vb_binary = None, None
        if buffers:
            if binary_export:
                vb_merged, vb_binary = merge_buffers_binary(buffers, elements)
            else:
                vb_merged = merge_buffers(buffers, elements)

        sk_offsets: list[ShapekeyOffset] = []
        if component.shapekey_buffer_path:
            sk_data, sk_elements = self.get_sk_data([component.shapekey_buffer_path])
            sk_offsets = self.get_sk_offsets(component.shapekey_buffer_path)
            sk_buffer = (
                merge_buffers([sk_data], [sk_elements])
                if sk_data and sk_elements and not binary_export
                else None
            )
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
