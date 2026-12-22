import struct
from pathlib import Path
from typing import Optional

from PIL import Image

# Pillow rejects these sRGB DXGI codes, though their blocks decode like the UNORM twins.
SRGB_TWINS = {
    72: 71,  # BC1
    75: 74,  # BC2
    78: 77,  # BC3
}
FOURCC_OFFSET = 84
DXGI_FORMAT_OFFSET = 128

HEADER_BYTES = 128
DX10_HEADER_BYTES = 148
HEADER_SIZE_FIELD = 124
PIXEL_FLAGS_OFFSET = 80
BIT_COUNT_OFFSET = 88
BYTES_PER_PIXEL = 4
DDPF_ALPHAPIXELS = 0x1
DDPF_FOURCC = 0x4
DDPF_PALETTEINDEXED8 = 0x20
DDPF_RGB = 0x40
DDPF_LUMINANCE = 0x20000

ALPHA_MASK = 0xFF000000

# Raw modes of the 32-bit layouts, by (red, green, blue) mask and by DXGI code.
MASK_RAW_MODES = {
    (0xFF, 0xFF00, 0xFF0000): "RGBX",
    (0xFF0000, 0xFF00, 0xFF): "BGRX",
}
DXGI_RAW_MODES = {
    28: "RGBX",  # R8G8B8A8
    29: "RGBX",
    87: "BGRX",  # B8G8R8A8
    91: "BGRX",
    88: "BGRX",  # B8G8R8X8
    93: "BGRX",
}

# BCn decoder numbers for BC1 and BC4; every other BCn block is 16 bytes.
EIGHT_BYTE_BCN = (1, 4)
BLOCK_EDGE_PIXELS = 4
BLOCK_ITEM_BYTES = 8

# Sampled decode runs only when it decodes at most 1/MIN_BLOCK_SAVING of the blocks.
MIN_BLOCK_SAVING = 2


def read_image_bytes(path: Path) -> bytes:
    """Read a texture for Pillow; an sRGB DDS it rejects is relabelled in memory."""
    data = path.read_bytes()
    if data[:4] != b"DDS " or data[FOURCC_OFFSET : FOURCC_OFFSET + 4] != b"DX10":
        return data

    code = data[DXGI_FORMAT_OFFSET : DXGI_FORMAT_OFFSET + 4]
    twin = SRGB_TWINS.get(int.from_bytes(code, "little"))
    if twin is None:
        return data

    patched = bytearray(data)
    patched[DXGI_FORMAT_OFFSET : DXGI_FORMAT_OFFSET + 4] = struct.pack("<I", twin)
    return bytes(patched)


def read_uncompressed_rgb(data: bytes) -> Optional[Image.Image]:
    """
    Return level 0 of a 32-bit DDS with 8-bit channels as RGB, without Pillow's Python decoder.
    None means another layout or a truncated surface, which is left to Pillow.
    """
    layout = _uncompressed_layout(data)
    if layout is None:
        return None

    size, offset, raw_mode = layout
    end = offset + size[0] * size[1] * BYTES_PER_PIXEL
    if end == offset or len(data) < end:
        return None

    return Image.frombytes("RGB", size, memoryview(data)[offset:end], "raw", raw_mode)


def _uncompressed_layout(data: bytes) -> Optional[tuple[tuple[int, int], int, str]]:
    """Return (size, data offset, raw mode); row pitch is ignored, as Pillow ignores it."""
    if len(data) < HEADER_BYTES or data[:4] != b"DDS ":
        return None

    header_size, _, height, width = struct.unpack_from("<4I", data, 4)
    if header_size != HEADER_SIZE_FIELD:
        return None

    pixel_flags = struct.unpack_from("<I", data, PIXEL_FLAGS_OFFSET)[0]
    if pixel_flags & DDPF_RGB:
        offset, raw_mode = HEADER_BYTES, _mask_raw_mode(data, pixel_flags)
    elif pixel_flags & (DDPF_LUMINANCE | DDPF_PALETTEINDEXED8):
        return None
    elif pixel_flags & DDPF_FOURCC:
        offset, raw_mode = DX10_HEADER_BYTES, _dxgi_raw_mode(data)
    else:
        return None

    return None if raw_mode is None else ((width, height), offset, raw_mode)


def _mask_raw_mode(data: bytes, pixel_flags: int) -> Optional[str]:
    bit_count, red, green, blue, alpha = struct.unpack_from("<5I", data, BIT_COUNT_OFFSET)

    if bit_count != 32:
        return None
    if pixel_flags & DDPF_ALPHAPIXELS and alpha != ALPHA_MASK:
        return None

    return MASK_RAW_MODES.get((red, green, blue))


def _dxgi_raw_mode(data: bytes) -> Optional[str]:
    fourcc = data[FOURCC_OFFSET : FOURCC_OFFSET + 4]
    if fourcc != b"DX10" or len(data) < DX10_HEADER_BYTES:
        return None

    return DXGI_RAW_MODES.get(struct.unpack_from("<I", data, DXGI_FORMAT_OFFSET)[0])


def decode_sampled_blocks(
    data: bytes, image: Image.Image, size: tuple[int, int]
) -> Optional[Image.Image]:
    """
    Return the RGB pixels of a NEAREST downscale, decoding only the blocks it samples.
    None means a full decode is needed or costs about the same.
    """
    if not image.tile or image.tile[0][0] != "bcn":
        return None

    _, _, offset, args = image.tile[0]
    block_size = 8 if args[0] in EIGHT_BYTE_BCN else 16
    blocks_wide = (image.width + BLOCK_EDGE_PIXELS - 1) // BLOCK_EDGE_PIXELS
    blocks_high = (image.height + BLOCK_EDGE_PIXELS - 1) // BLOCK_EDGE_PIXELS

    # A truncated surface must fail in the full decode, even if no sampled block is cut.
    surface_size = blocks_wide * blocks_high * block_size
    if len(data) < offset + surface_size:
        return None

    columns = _sampled_indices(image.width, size[0])
    rows = _sampled_indices(image.height, size[1])
    block_columns = sorted({x // BLOCK_EDGE_PIXELS for x in columns})
    block_rows = sorted({y // BLOCK_EDGE_PIXELS for y in rows})
    if len(block_columns) * len(block_rows) * MIN_BLOCK_SAVING > blocks_wide * blocks_high:
        return None

    surface = memoryview(data)[offset : offset + surface_size]
    atlas = _build_block_atlas(
        surface, blocks_wide, block_columns, block_rows, block_size, image.mode, args
    )

    return _pick_pixels(
        atlas.convert("RGB"),
        _atlas_positions(columns, block_columns),
        _atlas_positions(rows, block_rows),
    )


def _build_block_atlas(
    surface: memoryview,
    blocks_wide: int,
    block_columns: list[int],
    block_rows: list[int],
    block_size: int,
    mode: str,
    args: tuple,
) -> Image.Image:
    """Decode the blocks at the crossings of block_rows and block_columns into one image."""
    # A block is one or two 8-byte items.
    items = block_size // BLOCK_ITEM_BYTES
    blocks = _take_grid(
        surface.cast("Q"),
        blocks_wide * items,
        block_rows,
        [column * items + item for column in block_columns for item in range(items)],
    )

    atlas_size = (len(block_columns) * BLOCK_EDGE_PIXELS, len(block_rows) * BLOCK_EDGE_PIXELS)
    return Image.frombytes(mode, atlas_size, blocks, "bcn", args)


def _sampled_indices(source: int, target: int) -> list[int]:
    # Ask Pillow which source pixels NEAREST picks, so that rounding cannot differ.
    ramp = Image.new("I", (source, 1))
    ramp.putdata(range(source))
    sampled = ramp.resize((target, 1), Image.Resampling.NEAREST)
    return [sampled.getpixel((i, 0)) for i in range(target)]


def _atlas_positions(indices: list[int], blocks: list[int]) -> list[int]:
    slots = {block: slot for slot, block in enumerate(blocks)}
    return [
        slots[i // BLOCK_EDGE_PIXELS] * BLOCK_EDGE_PIXELS + i % BLOCK_EDGE_PIXELS
        for i in indices
    ]


def _pick_pixels(atlas: Image.Image, columns: list[int], rows: list[int]) -> Image.Image:
    # RGBX keeps one pixel per 32-bit item.
    pixels = memoryview(atlas.tobytes("raw", "RGBX")).cast("I")
    picked = _take_grid(pixels, atlas.width, rows, columns)

    return Image.frombytes("RGB", (len(columns), len(rows)), picked, "raw", "RGBX")


def _take_grid(
    source: memoryview, stride: int, rows: list[int], columns: list[int]
) -> bytes:
    """Gather the items at the crossings of rows and columns from a row-major grid."""
    # Copy whole rows and then whole columns as slices: a loop per item would hold the GIL.
    picked_rows = memoryview(
        b"".join(source[row * stride : (row + 1) * stride] for row in rows)
    ).cast(source.format)

    output = bytearray(len(rows) * len(columns) * source.itemsize)
    target = memoryview(output).cast(source.format)
    for x, column in enumerate(columns):
        target[x :: len(columns)] = picked_rows[column::stride]

    return bytes(output)
