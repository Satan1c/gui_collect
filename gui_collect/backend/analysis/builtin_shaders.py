from typing import NamedTuple


POSE_DUMP_OPTIONS = "dump_vb txt buf"
COMPUTE_DUMP_OPTIONS = "dump_rt dump_tex dump_cb buf txt"


class BuiltinShader(NamedTuple):
    section: str
    shader_hash: str
    dump_options: str


# Every game gets all of them: their names do not reliably tell which games run each one.
_POSE_SHADERS = (
    ("Pose", "653c63ba4a73ca8b"),  # GI and HI3
    ("Pose1", "e8425f64cfb887cd"),  # ZZZ and HSR
    ("Pose2", "a0b21a8e787c5a98"),  # ZZZ and HSR
    ("Pose3", "9684c4091fc9e35a"),  # ZZZ and HSR
    ("Pose4", "10905ed856e6b621"),  # HI3
    ("Pose5", "4123d77c48627b98"),  # HI3
)

_COMPUTE_SHADERS = {
    "zzz": (("Shapekey.CS_SK_ZZZ", "743108cc03f39cbf"),),
    "hsr": (
        (".HSR.CS.GodKnows", "f72bbc44b525a73a"),
        (".HSR.CS.Shapekey", "893b6d8f0a84ca0d"),
        (".HSR.CS.SingleSK4VGs", "fee307b98a965c16"),
        (".HSR.CS.MultiNoSK4VGs", "1c932707d4d8df41"),
        (".HSR.CS.MultiYesSK4VGs", "d50694eedd2a8595"),
        (".HSR.CS.Multi1VGs", "4d9c23fd387846c7"),
        (".HSR.CS.Multi2VGs", "c9f2b46571d22858"),
    ),
}


def builtin_shaders(game: str) -> list[BuiltinShader]:
    """
    Skinning and shape key shaders to dump when a hash cannot be traced to its own.
    """
    compute_shaders = _COMPUTE_SHADERS.get(game, ())

    return [
        *(BuiltinShader(*entry, POSE_DUMP_OPTIONS) for entry in _POSE_SHADERS),
        *(BuiltinShader(*entry, COMPUTE_DUMP_OPTIONS) for entry in compute_shaders),
    ]
