from dataclasses import dataclass, field
from typing import Optional

TEXTURE_TYPES = (
    "Diffuse",
    "NormalMap",
    "MaterialMap",
    "LightMap",
    "StockingMap",
)

# Format patterns to offer. Families have no "_" before the "*" for BC formats:
# Pillow names them "BC7" or "BC5S", and DXT1, DXT3 and DXT5 instead of BC1 to BC3.
FORMAT_OPTIONS = (
    "BC7_UNORM",
    "BC7_UNORM_SRGB",
    "BC6H_UF16",
    "BC5_UNORM",
    "BC4_UNORM",
    "BC3_UNORM",
    "BC3_UNORM_SRGB",
    "BC1_UNORM",
    "BC1_UNORM_SRGB",
    "DXT5",
    "DXT3",
    "DXT1",
    "BC7*",
    "BC6H*",
    "BC5*",
    "BC4*",
    "BC3*",
    "BC2*",
    "BC1*",
    "R8G8B8A8_UNORM",
    "R8G8B8A8_UNORM_SRGB",
    "B8G8R8A8_UNORM",
    "B8G8R8A8_UNORM_SRGB",
    "R8G8B8A8_*",
    "B8G8R8A8_*",
    "R8_*",
    "R8G8_*",
    "R16G16B16A16_*",
    "R10G10B10A2_*",
)

# (minimum, maximum) field names of TextureSpec
SPEC_BOUNDS = (
    ("min_width", "max_width"),
    ("min_height", "max_height"),
    ("min_mips", "max_mips"),
)
SPEC_INT_FIELDS = tuple(name for bounds in SPEC_BOUNDS for name in bounds)


@dataclass
class TextureSpec:
    """
    A reusable description of one kind of texture, stored per game.
    An empty or None filter matches any texture. Bounds are inclusive.
    """

    id: int
    texture_type: str
    formats: list[str] = field(default_factory=list)
    extension: str = ""
    min_width: Optional[int] = None
    max_width: Optional[int] = None
    min_height: Optional[int] = None
    max_height: Optional[int] = None
    min_mips: Optional[int] = None
    max_mips: Optional[int] = None

    def __post_init__(self):
        if self.formats is None or self.formats == "":
            self.formats = []
        if self.extension is None:
            self.extension = ""
        for name in SPEC_INT_FIELDS:
            if getattr(self, name) == "":
                setattr(self, name, None)


def is_valid_texture_type(texture_type: str) -> bool:
    # The type becomes part of the exported file name.
    return texture_type.replace("_", "").isalnum()


def next_free_id(items: list) -> int:
    """
    An unused id for a new spec of a game, or a new rule of a preset.
    """
    return max((item.id for item in items), default=0) + 1


def unique_name(base: str, items: list) -> str:
    """
    The base name, numbered from 2 if one of the items already has it.
    """
    names = {item.name for item in items}
    name, number = base, 2
    while name in names:
        name, number = f"{base} {number}", number + 1

    return name


def validate_spec(spec: TextureSpec, others: list[TextureSpec]) -> None:
    """
    Check a spec against the other specs of its game, which must not include itself.
    """
    if type(spec.id) is not int or spec.id < 1:
        raise ValueError("Spec id must be a whole number >= 1")
    if any(other.id == spec.id for other in others):
        raise ValueError(f"Spec id {spec.id} is already used")

    validate_filters(spec)


def validate_filters(spec: TextureSpec) -> None:
    if not isinstance(spec.texture_type, str) or not spec.texture_type:
        raise ValueError("Texture type is required")
    if not is_valid_texture_type(spec.texture_type):
        raise ValueError("Texture type may only contain letters, digits and _")

    if not isinstance(spec.formats, list) or not all(
        isinstance(pattern, str) for pattern in spec.formats
    ):
        raise ValueError("Formats must be a list of patterns")
    if not isinstance(spec.extension, str):
        raise ValueError("Extension must be text")

    _validate_bounds(spec)


def _validate_bounds(spec: TextureSpec) -> None:
    for name in SPEC_INT_FIELDS:
        value = getattr(spec, name)
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError(f"{_label(name)} must be a whole number >= 0")

    for low_name, high_name in SPEC_BOUNDS:
        low, high = getattr(spec, low_name), getattr(spec, high_name)
        if low is not None and high is not None and low > high:
            raise ValueError(f"{_label(low_name)} must not exceed {_label(high_name)}")


def _label(field_name: str) -> str:
    return field_name.replace("_", " ").capitalize()


def describe_spec(spec: TextureSpec) -> str:
    return f"{spec.texture_type}: {summarize_filters(spec)}"


def summarize_filters(spec: TextureSpec) -> str:
    """
    One line naming the spec's filters, without its type.
    """
    parts = [
        "/".join(spec.formats),
        spec.extension,
        *_summarize_size(spec),
        _summarize_bound("mips", spec.min_mips, spec.max_mips),
    ]

    return ", ".join(filter(None, parts)) or "any"


def _summarize_size(spec: TextureSpec) -> list[str]:
    width, height = spec.min_width, spec.min_height
    exact = width == spec.max_width and height == spec.max_height
    if exact and width is not None and height is not None:
        return [f"{width}x{height}"]

    return [
        _summarize_bound("w", spec.min_width, spec.max_width),
        _summarize_bound("h", spec.min_height, spec.max_height),
    ]


def _summarize_bound(label: str, low: Optional[int], high: Optional[int]) -> str:
    if low is None and high is None:
        return ""
    if low == high:
        return f"{label}={low}"
    if low is None:
        return f"{label}<={high}"
    if high is None:
        return f"{label}>={low}"

    return f"{label} {low}-{high}"
