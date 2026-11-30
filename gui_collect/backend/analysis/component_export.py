import logging
import shutil
from pathlib import Path
from typing import Iterator, Optional

from gui_collect.backend.utils.buffer_utils.buffer_encoder import construct_ib_binary
from gui_collect.backend.utils.buffer_utils.buffer_reader import read_ib_header

from .structs import Component, ComponentTextures, ShapekeyOffset

logger = logging.getLogger(__name__)

def write_component_buffers(
    export_name: str,
    path: Path,
    component: Component,
    vb_merged: str,
    vb_binary: Optional[bytes] = None,
    sk_offsets: Optional[list[ShapekeyOffset]] = None,
) -> None:
    component_prefix = export_name + component.name
    if vb_binary is not None:
        _write_component_binary_buffers(
            component_prefix, path, component, vb_merged, vb_binary, sk_offsets
        )
        return

    # All parts share the same vertex data. Write it once and copy it for each part.
    main_vb0_file_path = None

    vb_hash = component.position_hash or component.draw_hash
    for prefix, ib_path in _index_parts(component_prefix, component):
        vb0_file_path = path / f"{prefix}-vb0={vb_hash}.txt"
        if not main_vb0_file_path:
            vb0_file_path.write_text(vb_merged)
            main_vb0_file_path = vb0_file_path
        else:
            shutil.copyfile(main_vb0_file_path, vb0_file_path)

        ib_file_path = path / f"{prefix}-ib={component.ib_hash}.txt"
        shutil.copyfile(ib_path, ib_file_path)


def _index_parts(
    component_prefix: str, component: Component
) -> Iterator[tuple[str, Path]]:
    for i, ib_path in enumerate(component.ib_paths):
        yield component_prefix + component.object_classification[i], ib_path


def _write_component_binary_buffers(
    component_prefix: str,
    path: Path,
    component: Component,
    vb_header: str,
    vb_binary: bytes,
    sk_offsets: Optional[list[ShapekeyOffset]],
) -> None:
    (path / f"{component_prefix}-vb.buf").write_bytes(vb_binary)

    # Match each index header to its part buffer in classification order.
    ib_headers: list[str] = []
    for prefix, ib_path in _index_parts(component_prefix, component):
        ib_header, header_data, index_data_start_pos = read_ib_header(ib_path)
        ib_headers.append(ib_header)

        ib_output = path / f"{prefix}-ib.buf"
        _write_part_index_buffer(ib_output, ib_path, header_data, index_data_start_pos)

    (path / f"{component_prefix}.fmt").write_text(
        "".join(ib_headers) + _sk_header(sk_offsets) + vb_header
    )


def _write_part_index_buffer(
    output: Path, ib_path: Path, header_data: dict[str, str], index_data_start_pos: int
) -> None:
    dumped_ib = ib_path.with_suffix(".buf")
    if dumped_ib.exists():
        shutil.copyfile(dumped_ib, output)
        return

    logger.warning(
        "No dumped index buffer for %s. Reconstructing it from %s.",
        output.name,
        ib_path.name,
    )
    dxgi_format = header_data.get("format", "")
    data = construct_ib_binary(ib_path, index_data_start_pos, dxgi_format)
    width = 4 if "32" in dxgi_format else 2

    # A text dump can contain only the drawn range. Keep its first index valid.
    with output.open("wb") as buffer:
        if len(data) // width == int(header_data.get("index count", -1)):
            buffer.seek(int(header_data.get("first index", 0)) * width)
        buffer.write(data)


def _sk_header(sk_offsets: Optional[list[ShapekeyOffset]]) -> str:
    if not sk_offsets:
        return ""
    offset_str = ",".join(str(o["offset"]) for o in sk_offsets)
    count_str = ",".join(str(o["count"]) for o in sk_offsets)
    return f"sk offsets: {offset_str}\nsk counts: {count_str}\n"


def write_component_sk_buffer(
    export_name: str,
    path: Path,
    component: Component,
    shapekey_path: Path,
    sk_data: Optional[str],
    sk_offsets: list[ShapekeyOffset],
    binary_export: bool = False,
) -> None:
    prefix = export_name + component.name
    buf_suffix = "-SKDeltas.buf" if binary_export else "SKDeltas.buf"
    buf_file_name = prefix + buf_suffix
    txt_file_name = "{}SKDeltas.txt".format(prefix)

    buf_file_path = path / buf_file_name
    shutil.copyfile(shapekey_path, buf_file_path)
    # In binary mode the sk header goes into the component's .fmt instead
    if binary_export:
        return

    txt_file_path = path / txt_file_name
    if sk_data is None:
        logger.warning("No SK data to export for %s", component.name)
        return

    # Keep the shapekey offsets and counts with the other dump header entries.
    if sk_offsets:
        lines = sk_data.splitlines(keepends=True)
        for i, line in enumerate(lines):
            if line.strip().startswith("topology:"):
                lines.insert(i + 1, _sk_header(sk_offsets))
                break
        sk_data = "".join(lines)

    txt_file_path.write_text(sk_data)


def write_component_textures(
    export_name: str, path: Path, component: Component, textures: ComponentTextures
) -> None:
    object_classification = component.object_classification
    for i, selections in enumerate(textures.values()):
        base_texture_file_name = "{}{}{}".format(
            export_name, component.name, object_classification[i]
        )
        for texture, texture_type in selections:
            texture_file_name = base_texture_file_name + texture_type + texture.path.suffix
            shutil.copyfile(texture.path, path / texture_file_name)
