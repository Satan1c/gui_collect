import logging
import re
import struct
from pathlib import Path
from typing import Callable, Optional, Union

from .structs import VertexAttribute, VertexBuffer

logger = logging.getLogger(__name__)


# Major thanks to DarkStarSword
# https://github.com/DarkStarSword/3d-fixes/blob/cef49cbe6b324dc7a2041c1928f9b41678b3c61e/blender_3dmigoto.py#L113

u8_pattern = re.compile(r"""(?:[RGBAD]8)+_UINT""")
u16_pattern = re.compile(r"""(?:[RGBAD]16)+_UINT""")
u32_pattern = re.compile(r"""(?:[RGBAD]32)+_UINT""")

s8_pattern = re.compile(r"""(?:[RGBAD]8)+_SINT""")
s16_pattern = re.compile(r"""(?:[RGBAD]16)+_SINT""")
s32_pattern = re.compile(r"""(?:[RGBAD]32)+_SINT""")

f16_pattern = re.compile(r"""(?:[RGBAD]16)+_FLOAT""")
f32_pattern = re.compile(r"""(?:[RGBAD]32)+_FLOAT""")

unorm8_pattern = re.compile(r"""(?:[RGBAD]8)+_UNORM""")
unorm16_pattern = re.compile(r"""(?:[RGBAD]16)+_UNORM""")

snorm8_pattern = re.compile(r"""(?:[RGBAD]8)+_SNORM""")
snorm16_pattern = re.compile(r"""(?:[RGBAD]16)+_SNORM""")


# Both cover one 40 byte record: a shapekey delta is a vertex index and 9 floats,
# a position vertex starts with the 9 floats the delta applies to.
SHAPEKEY_DELTA = struct.Struct("<L9f")
SHAPEKEY_TARGET = struct.Struct("<9f")
SHAPEKEY_STRIDE = 40


def get_byte_width(dxgi_format: str) -> int:
    matches = re.findall(r"([0-9]+)", dxgi_format.split("_", maxsplit=1)[0])
    return sum([int(x) for x in matches]) // 8


def get_decoder(
    dxgi_format: str,
) -> Callable[[Union[bytes, bytearray], int], VertexAttribute]:
    matches = re.findall(r"([0-9]+)", dxgi_format.split("_", maxsplit=1)[0])
    component_count = len(matches)

    FORMAT = lambda x: "<{}".format(x * component_count)

    # Build the struct once, instead of building it each time the lambda is called

    if f16_pattern.match(dxgi_format):
        unpack_from = struct.Struct(FORMAT("e")).unpack_from
        return lambda buffer, offset: unpack_from(buffer, offset)
    if f32_pattern.match(dxgi_format):
        unpack_from = struct.Struct(FORMAT("f")).unpack_from
        return lambda buffer, offset: unpack_from(buffer, offset)

    if u8_pattern.match(dxgi_format):
        unpack_from = struct.Struct(FORMAT("B")).unpack_from
        return lambda buffer, offset: unpack_from(buffer, offset)
    if u16_pattern.match(dxgi_format):
        unpack_from = struct.Struct(FORMAT("H")).unpack_from
        return lambda buffer, offset: unpack_from(buffer, offset)
    if u32_pattern.match(dxgi_format):
        unpack_from = struct.Struct(FORMAT("L")).unpack_from
        return lambda buffer, offset: unpack_from(buffer, offset)

    if s8_pattern.match(dxgi_format):
        unpack_from = struct.Struct(FORMAT("b")).unpack_from
        return lambda buffer, offset: unpack_from(buffer, offset)
    if s16_pattern.match(dxgi_format):
        unpack_from = struct.Struct(FORMAT("h")).unpack_from
        return lambda buffer, offset: unpack_from(buffer, offset)
    if s32_pattern.match(dxgi_format):
        unpack_from = struct.Struct(FORMAT("l")).unpack_from
        return lambda buffer, offset: unpack_from(buffer, offset)

    if unorm8_pattern.match(dxgi_format):
        unpack_from = struct.Struct(FORMAT("B")).unpack_from
        return lambda buffer, offset: [x / 255.0 for x in unpack_from(buffer, offset)]
    if unorm16_pattern.match(dxgi_format):
        unpack_from = struct.Struct(FORMAT("H")).unpack_from
        return lambda buffer, offset: [x / 65535.0 for x in unpack_from(buffer, offset)]

    if snorm8_pattern.match(dxgi_format):
        unpack_from = struct.Struct(FORMAT("b")).unpack_from
        return lambda buffer, offset: [x / 127.0 for x in unpack_from(buffer, offset)]
    if snorm16_pattern.match(dxgi_format):
        unpack_from = struct.Struct(FORMAT("h")).unpack_from
        return lambda buffer, offset: [x / 32767.0 for x in unpack_from(buffer, offset)]

    raise Exception("Unrecognized dxgi format: {}".format(dxgi_format))


def get_encoder(dxgi_format: str):
    matches = re.findall(r"([0-9]+)", dxgi_format.split("_", maxsplit=1)[0])
    component_count = len(matches)

    FORMAT = lambda x: "<{}".format(x * component_count)

    if f16_pattern.match(dxgi_format):
        pack = struct.Struct(FORMAT("e")).pack
        return lambda values: pack(*values)
    if f32_pattern.match(dxgi_format):
        pack = struct.Struct(FORMAT("f")).pack
        return lambda values: pack(*values)

    if u8_pattern.match(dxgi_format):
        pack = struct.Struct(FORMAT("B")).pack
        return lambda values: pack(*values)
    if u16_pattern.match(dxgi_format):
        pack = struct.Struct(FORMAT("H")).pack
        return lambda values: pack(*values)
    if u32_pattern.match(dxgi_format):
        pack = struct.Struct(FORMAT("L")).pack
        return lambda values: pack(*values)

    if s8_pattern.match(dxgi_format):
        pack = struct.Struct(FORMAT("b")).pack
        return lambda values: pack(*values)
    if s16_pattern.match(dxgi_format):
        pack = struct.Struct(FORMAT("h")).pack
        return lambda values: pack(*values)
    if s32_pattern.match(dxgi_format):
        pack = struct.Struct(FORMAT("l")).pack
        return lambda values: pack(*values)

    if unorm8_pattern.match(dxgi_format):
        pack = struct.Struct(FORMAT("B")).pack
        return lambda values: pack(*[round(x * 255.0) for x in values])
    if unorm16_pattern.match(dxgi_format):
        pack = struct.Struct(FORMAT("H")).pack
        return lambda values: pack(*[round(x * 65535.0) for x in values])

    if snorm8_pattern.match(dxgi_format):
        pack = struct.Struct(FORMAT("b")).pack
        return lambda values: pack(*[round(x * 127.0) for x in values])
    if snorm16_pattern.match(dxgi_format):
        pack = struct.Struct(FORMAT("h")).pack
        return lambda values: pack(*[round(x * 32767.0) for x in values])

    raise Exception("Unrecognized dxgi format: {}".format(dxgi_format))


def collect_binary_buffer_data(
    buffer_path: Path,
    buffer_formats: list[str],
    buffer_stride: int,
    *,
    shapekey_buffer_path: Optional[Path] = None,
    shapekey_cb_paths: Optional[list[Path]] = None,
) -> VertexBuffer:
    buffer: Union[bytes, bytearray] = buffer_path.read_bytes()

    # May only be used for hsr/zzz extractions
    if shapekey_buffer_path and shapekey_cb_paths:
        buffer = reverse_applied_shapekeys(
            bytearray(buffer), shapekey_buffer_path.read_bytes(), shapekey_cb_paths
        )

    byte_offset = 0
    decoder_offset = []
    for format in buffer_formats:
        decoder_offset.append((get_decoder(format), byte_offset))
        byte_offset += get_byte_width(format)

    vertex_count = len(buffer) // buffer_stride
    # assert(byte_offset == buffer_stride)

    buffer_data = [
        [
            decoder(buffer, vertex_index * buffer_stride + offset)
            for decoder, offset in decoder_offset
        ]
        for vertex_index in range(vertex_count)
    ]

    return buffer_data


# Hardcoded specifically for hsr/zzz extraction and shapekey reversal
# s = (Position, Normal, Tangent) Shapekey
def reverse_applied_shapekeys(
    position_buffer, shapekey_buffer, shapekey_cb_paths: list[Path]
):
    logger.info("Reversing Applied Shapkeys")

    prev_offset = 0
    prev_count = 0
    for cb_filepath in shapekey_cb_paths:
        offset, vertex_count, multiplier, garbage = struct.unpack_from(
            "<LLff", cb_filepath.read_bytes(), offset=0
        )

        if prev_offset + prev_count != offset:
            logger.warning("        Warning: missing shapekey metadata")
        logger.info(
            f"        <PATH>{cb_filepath.name}</PATH> [Offset: {offset:4}, Vertex Count: {vertex_count:4}, Multiplier: {multiplier}]"
        )

        prev_offset = offset
        prev_count = vertex_count

        deltas = _shapekey_deltas(shapekey_buffer, offset, vertex_count)
        _subtract_shapekey(position_buffer, deltas, multiplier)

    return position_buffer


def _shapekey_deltas(shapekey_buffer, offset: int, vertex_count: int) -> memoryview:
    start = offset * SHAPEKEY_STRIDE
    size = vertex_count * SHAPEKEY_STRIDE
    deltas = memoryview(shapekey_buffer)[start:start + size]

    # A slice past the end is silently shorter, which would skip deltas.
    if len(deltas) != size:
        raise struct.error(f"Shapekey buffer is too short for {vertex_count} deltas at {offset}")

    return deltas


# A zero multiplier is not skipped: it still turns -0.0 into 0.0 and inf deltas into NaN.
def _subtract_shapekey(position_buffer: bytearray, deltas: memoryview, multiplier: float) -> None:
    # The 9 floats are written out: a zip and a list per delta doubles the loop time.
    for idx, d0, d1, d2, d3, d4, d5, d6, d7, d8 in SHAPEKEY_DELTA.iter_unpack(deltas):
        position = idx * SHAPEKEY_STRIDE
        b0, b1, b2, b3, b4, b5, b6, b7, b8 = SHAPEKEY_TARGET.unpack_from(position_buffer, position)

        SHAPEKEY_TARGET.pack_into(
            position_buffer,
            position,
            b0 - (d0 * multiplier), b1 - (d1 * multiplier), b2 - (d2 * multiplier),
            b3 - (d3 * multiplier), b4 - (d4 * multiplier), b5 - (d5 * multiplier),
            b6 - (d6 * multiplier), b7 - (d7 * multiplier), b8 - (d8 * multiplier),
        )
